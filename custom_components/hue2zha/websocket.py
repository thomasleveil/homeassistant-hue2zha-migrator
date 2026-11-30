"""WebSocket API used by the panel. Every command requires an admin user."""

from __future__ import annotations

import logging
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
        try:
            result = await handler(hass, msg)
        except (Hue2ZhaError, PlanError) as err:
            _LOGGER.warning("%s refused (%s): %s", msg["type"], err.code, err)
            connection.send_error(msg["id"], err.code, str(err))
            return
        except Exception as err:
            _LOGGER.exception("Unexpected error in %s", msg["type"])
            connection.send_error(msg["id"], "unexpected", f"{type(err).__name__}: {err}")
            return
        connection.send_result(msg["id"], result)

    return _ws


async def _state(hass, msg):
    return await _mgr(hass).async_state()


async def _backup(hass, msg):
    return await _mgr(hass).async_backup()


async def _generate(hass, msg):
    await _mgr(hass).async_generate()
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


ITEM = {vol.Required("item_id"): str}
ROOM = {vol.Required("room"): vol.Any(str, None)}  # None: devices outside any Hue room
COMMANDS = [
    ({vol.Required("type"): f"{DOMAIN}/state"}, _state),
    ({vol.Required("type"): f"{DOMAIN}/backup/create"}, _backup),
    ({vol.Required("type"): f"{DOMAIN}/plan/generate"}, _generate),
    ({vol.Required("type"): f"{DOMAIN}/plan/move", **ITEM, vol.Required("delta"): int}, _edit("move")),
    ({vol.Required("type"): f"{DOMAIN}/plan/reorder", vol.Required("order"): [str]}, _edit("reorder")),
    ({vol.Required("type"): f"{DOMAIN}/plan/flags", **ITEM, vol.Optional("excluded"): bool,
      vol.Optional("keep_last"): bool}, _edit("flags")),
    ({vol.Required("type"): f"{DOMAIN}/plan/room", **ROOM, vol.Required("included"): bool}, _edit("room")),
    ({vol.Required("type"): f"{DOMAIN}/plan/only_room", **ROOM}, _edit("only_room")),
    ({vol.Required("type"): f"{DOMAIN}/plan/ack", vol.Required("low_battery"): bool}, _edit("ack")),
    ({vol.Required("type"): f"{DOMAIN}/plan/backup", vol.Required("backup_id"): str}, _edit("backup")),
    ({vol.Required("type"): f"{DOMAIN}/run/start", vol.Required("mode"): vol.In(["auto", "step"]),
      vol.Optional("dry_run", default=True): bool, vol.Optional("confirm"): str}, _run("start")),
    ({vol.Required("type"): f"{DOMAIN}/run/next"}, _run("next")),
    ({vol.Required("type"): f"{DOMAIN}/run/pause"}, _run("pause")),
    ({vol.Required("type"): f"{DOMAIN}/run/resume"}, _run("resume")),
    ({vol.Required("type"): f"{DOMAIN}/run/skip", **ITEM}, _run("skip")),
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
