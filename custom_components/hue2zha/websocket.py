"""WebSocket API used by the panel. Every command requires an admin user."""

from __future__ import annotations

import logging
import time
import traceback
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .errors import Hue2ZhaError
from .plan import PlanError

_LOGGER = logging.getLogger(__name__)


def _mgr(hass: HomeAssistant):
    return hass.data[DOMAIN]


def _command(schema: dict, handler):
    """Wrap an async handler(hass, msg) -> result into an admin websocket command."""

    @websocket_api.require_admin
    @websocket_api.websocket_command(schema)
    @websocket_api.async_response
    async def _ws(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        oplog = _mgr(hass).oplog
        data = {k: v for k, v in msg.items() if k not in ("id", "type")}
        if isinstance(data.get("content"), str):  # an imported file: its size in the log, not its body
            data["content"] = f"<{len(data['content'])} chars>"
        quiet = msg["type"] in QUIET
        start = time.monotonic()

        def record(**fields: Any) -> None:
            if not quiet or not fields.get("ok", True):
                oplog.log("ws", command=msg["type"], input=data or None,
                          duration_ms=round((time.monotonic() - start) * 1000, 1), **fields)

        try:
            result = await handler(hass, msg)
        except (Hue2ZhaError, PlanError) as err:
            _LOGGER.warning("%s refused (%s): %s", msg["type"], err.code, err)
            record(ok=False, level="warning", error_code=err.code, error=str(err))
            connection.send_error(msg["id"], err.code, str(err))
            return
        except Exception as err:
            _LOGGER.exception("Unexpected error in %s", msg["type"])
            record(ok=False, level="error", error_code="unexpected", error=f"{type(err).__name__}: {err}",
                   traceback=traceback.format_exc())
            connection.send_error(msg["id"], "unexpected", f"{type(err).__name__}: {err}")
            return
        record(ok=True, output=_summary(result))
        connection.send_result(msg["id"], result)

    return _ws


def _summary(result: Any) -> Any:
    """What a command produced, without repeating the whole state on every line."""
    if isinstance(result, dict) and "state" in result and "result" in result:
        return result["result"]
    if isinstance(result, dict) and "plan" in result:
        plan = result.get("plan") or {}
        return {"devices": len(plan.get("order") or []), "to_migrate": len(result.get("to_migrate") or result.get("execution_order") or []),
                "run_status": (result.get("run") or {}).get("status"), "backup_id": plan.get("backup_id")}
    return result


async def _client_log(hass, msg):
    _mgr(hass).oplog.log("client", level=msg["level"], message=msg["message"], context=msg.get("context"))


async def _reset(hass, msg):
    _mgr(hass).reset_plan(confirm=msg["confirm"])
    return await _mgr(hass).async_state()


async def _state(hass, msg):
    return await _mgr(hass).async_state()


async def _backup(hass, msg):
    return await _mgr(hass).async_backup()


async def _generate(hass, msg):
    await _mgr(hass).async_generate(msg.get("backup_id"))
    return await _mgr(hass).async_state()


def _edit(op: str):
    async def handler(hass, msg):
        kw = {k: v for k, v in msg.items() if k not in ("id", "type")}
        _mgr(hass).edit(op, **kw)
        return await _mgr(hass).async_state()

    return handler


def _run(op: str):
    async def handler(hass, msg):
        kw = {k: v for k, v in msg.items() if k not in ("id", "type")}
        await _mgr(hass).async_run(op, **kw)
        return await _mgr(hass).async_state()

    return handler


async def _rules_list(hass, msg):
    return {"rules": await _mgr(hass).async_rules()}


async def _batch_helpers(hass, msg):
    return {"helpers": await _mgr(hass).async_batch_helpers()}


async def _rules_create(hass, msg):
    result = await _mgr(hass).async_create_rules(msg["ids"], msg.get("modes"))
    return {"result": result, "state": await _mgr(hass).async_state()}


async def _backup_import(hass, msg):
    return await _mgr(hass).async_import_backup(msg["content"], msg.get("filename"))


async def _audit(hass, msg):
    return await _mgr(hass).async_audit(msg["backup_id"])


async def _audit_apply(hass, msg):
    result = await _mgr(hass).async_audit_apply(msg["backup_id"], msg["ids"], msg.get("modes"))
    return {"result": result, "audit": await _mgr(hass).async_audit(msg["backup_id"])}


async def _settings(hass, msg):
    result = await _mgr(hass).async_reapply_settings(msg.get("item_id"))
    return {"result": result, "state": await _mgr(hass).async_state()}


QUIET = {f"{DOMAIN}/state", f"{DOMAIN}/client/log"}  # polled often / logged by their handler: only failures
ITEM = {vol.Required("item_id"): str}
MODES = ["adopt", "update", "replace"]  # an automation already on the remote: never a second one
ROOM = {vol.Required("room"): vol.Any(str, None)}  # None: devices outside any Hue room
COMMANDS = [
    ({vol.Required("type"): f"{DOMAIN}/state"}, _state),
    ({vol.Required("type"): f"{DOMAIN}/client/log", vol.Required("level"): vol.In(["info", "warning", "error"]),
      vol.Required("message"): vol.All(str, vol.Length(max=4000)), vol.Optional("context"): dict}, _client_log),
    ({vol.Required("type"): f"{DOMAIN}/backup/create"}, _backup),
    ({vol.Required("type"): f"{DOMAIN}/plan/generate", vol.Optional("backup_id"): str}, _generate),
    ({vol.Required("type"): f"{DOMAIN}/backup/import", vol.Required("content"): vol.All(str, vol.Length(max=20_000_000)),
      vol.Optional("filename"): str}, _backup_import),
    ({vol.Required("type"): f"{DOMAIN}/audit/run", vol.Required("backup_id"): str}, _audit),
    ({vol.Required("type"): f"{DOMAIN}/audit/apply", vol.Required("backup_id"): str, vol.Required("ids"): [str],
      vol.Optional("modes"): {str: vol.In(MODES)}}, _audit_apply),
    ({vol.Required("type"): f"{DOMAIN}/plan/move", **ITEM, vol.Required("delta"): int}, _edit("move")),
    ({vol.Required("type"): f"{DOMAIN}/plan/reorder", vol.Required("order"): [str]}, _edit("reorder")),
    ({vol.Required("type"): f"{DOMAIN}/plan/flags", **ITEM, vol.Optional("excluded"): bool,
      vol.Optional("keep_last"): bool}, _edit("flags")),
    ({vol.Required("type"): f"{DOMAIN}/plan/room", **ROOM, vol.Required("included"): bool}, _edit("room")),
    ({vol.Required("type"): f"{DOMAIN}/plan/only_room", **ROOM}, _edit("only_room")),
    ({vol.Required("type"): f"{DOMAIN}/plan/ack", vol.Required("low_battery"): bool}, _edit("ack")),
    ({vol.Required("type"): f"{DOMAIN}/plan/backup", vol.Required("backup_id"): str}, _edit("backup")),
    ({vol.Required("type"): f"{DOMAIN}/run/start", vol.Optional("dry_run", default=True): bool,
      vol.Optional("confirm"): str}, _run("start")),
    ({vol.Required("type"): f"{DOMAIN}/run/migrate", vol.Optional("confirm_remove", default=False): bool,
      vol.Optional("batch"): vol.In(["all", "one"]), vol.Optional("step_by_step", default=False): bool}, _run("migrate")),
    ({vol.Required("type"): f"{DOMAIN}/batch/helpers"}, _batch_helpers),
    ({vol.Required("type"): f"{DOMAIN}/run/batch_stop"}, _run("batch_stop")),
    ({vol.Required("type"): f"{DOMAIN}/run/stop"}, _run("stop")),
    ({vol.Required("type"): f"{DOMAIN}/run/gesture_done"}, _run("gesture_done")),
    ({vol.Required("type"): f"{DOMAIN}/run/rules_apply"}, _run("rules_apply")),
    ({vol.Required("type"): f"{DOMAIN}/run/rules_later"}, _run("rules_later")),
    ({vol.Required("type"): f"{DOMAIN}/rules/list"}, _rules_list),
    ({vol.Required("type"): f"{DOMAIN}/rules/create", vol.Required("ids"): [str],
      vol.Optional("modes"): {str: vol.In(MODES)}}, _rules_create),
    ({vol.Required("type"): f"{DOMAIN}/device/settings", vol.Optional("item_id"): str}, _settings),
    ({vol.Required("type"): f"{DOMAIN}/run/end_simulation"}, _run("end_simulation")),
    ({vol.Required("type"): f"{DOMAIN}/plan/reset", vol.Optional("confirm", default=False): bool}, _reset),
    ({vol.Required("type"): f"{DOMAIN}/run/skip", **ITEM, vol.Optional("confirm_deleted", default=False): bool},
     _run("skip")),
    ({vol.Required("type"): f"{DOMAIN}/run/retry", **ITEM}, _run("retry")),
]


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    @callback
    def forward(event: dict) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    connection.subscriptions[msg["id"]] = _mgr(hass).subscribe(forward)
    connection.send_result(msg["id"])


@callback
def async_register(hass: HomeAssistant) -> None:
    for schema, handler in COMMANDS:
        websocket_api.async_register_command(hass, _command(schema, handler))
    websocket_api.async_register_command(hass, ws_subscribe)
