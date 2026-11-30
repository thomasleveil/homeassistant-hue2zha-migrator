"""Execution of a migration plan, device by device, in auto or step mode.

Pure asyncio (no Home Assistant import). Every side effect goes through a Backend; the
default one (DryRunBackend) only describes what it would do. The real backend is only
used when the run is started with dry_run=False and confirm="MIGRATE".
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from .errors import Hue2ZhaError
from .oplog import device_ref
from .plan import TERMINAL, execution_order, requires_low_battery_ack, transition

CONFIRM_REAL = "MIGRATE"
MODES = ("auto", "step")
LOG_MAX = 500


class RunError(Hue2ZhaError):
    """Run cannot start or continue. `reason` (when given) becomes the error code sent to the panel."""

    code = "run_error"

    def __init__(self, message: str, reason: str | None = None) -> None:
        super().__init__(message)
        if reason:
            self.code = reason


class Backend(Protocol):
    dry_run: bool

    async def backup_contains(self, item: dict) -> bool: ...
    async def hue_device_present(self, item: dict) -> bool: ...
    async def remove_from_hue(self, item: dict) -> Any: ...
    async def permit_join(self, item: dict) -> Any: ...
    async def zha_joined(self, item: dict) -> bool: ...
    async def restore(self, item: dict) -> Any: ...


class DryRunBackend:
    """Simulates every mutation; returns a description of what the real backend would do."""

    dry_run = True

    def __init__(self, backup_check: Callable[[dict], bool] | None = None) -> None:
        self._backup_check = backup_check

    async def backup_contains(self, item: dict) -> bool:
        return self._backup_check(item) if self._backup_check else True

    async def hue_device_present(self, item: dict) -> bool:
        return True

    async def remove_from_hue(self, item: dict) -> str:
        return f"delete clip/v2/resource/device/{item['hue_device_id']} on {item['bridge_title']}"

    async def permit_join(self, item: dict) -> str:
        return f"permit_join (zha) waiting for {item['mac']}"

    async def zha_joined(self, item: dict) -> bool:
        return True

    async def restore(self, item: dict) -> dict:
        step = next((s for s in item["steps"] if s["code"] == "restore"), None)
        return {"would_restore": step["params"] if step else None}


def new_run() -> dict:
    return {"status": "idle", "mode": None, "dry_run": True, "current": None, "log": []}


# Run statuses: idle -> running (auto) | step_ready (step mode, waiting for "Next step") ->
# paused (auto, by the user or by a Home Assistant restart) / waiting_user / failed -> done.
SKIPPABLE = {"pending", "backup_done", "waiting_pairing", "failed"}
STARTED = {"running", "step_ready", "paused", "waiting_user", "failed"}


def _yes() -> dict:
    return {"enabled": True, "reason": None}


def _no(reason: str) -> dict:
    return {"enabled": False, "reason": reason}


def current_item(plan: dict) -> str | None:
    return next((i for i in execution_order(plan) if plan["items"][i]["state"] not in TERMINAL), None)


def controls(plan: dict, run: dict) -> dict:
    """Which run actions are allowed now, with the reason code of each refused one.

    Single source for the panel (enabled buttons, tooltips) and for the runner (refusals).
    """
    status = run["status"]
    cur = current_item(plan)
    if status in STARTED:
        start = _no("run_active")
    elif not plan.get("backup_id"):
        start = _no("no_backup")
    elif requires_low_battery_ack(plan) and not plan["acks"].get("low_battery"):
        start = _no("low_battery_ack")
    elif cur is None:
        start = _no("nothing_to_migrate")
    else:
        start = _yes()
    by_status = {"idle": "not_started", "done": "not_started", "running": "running",
                 "waiting_user": "waiting_user", "failed": "failed_device"}
    nxt = _yes() if status in ("step_ready", "paused") else _no(by_status.get(status, "not_started"))
    if status == "running":
        pause = _no("pausing") if run.get("pausing") else _yes()
    else:
        pause = _no("step_mode" if status == "step_ready" else "not_running")
    resume_reasons = {"idle": "not_paused", "done": "not_paused", "running": "running",
                      "step_ready": "step_mode", "failed": "failed_device"}
    resume = _yes() if status in ("paused", "waiting_user") else _no(resume_reasons.get(status, "not_paused"))

    items: dict[str, dict] = {}
    for item_id in [i for i in plan["order"] if plan["items"][i]["state"] == "failed"] + ([cur] if cur else []):
        item = plan["items"][item_id]
        failed = item["state"] == "failed"
        retry = _no("not_failed") if not failed else _no("running") if status == "running" else _yes()
        if status == "running":
            skip = _no("running")
        elif status not in STARTED:
            skip = _no("not_started")
        elif item_id != cur:
            skip = _no("not_current")
        elif item["state"] not in SKIPPABLE:
            skip = _no("mid_step")
        else:
            skip = _yes()
        items[item_id] = {"retry": retry, "skip": skip}
    return {"start": start, "next": nxt, "pause": pause, "resume": resume, "items": items}


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Runner:
    def __init__(self, plan: dict, run: dict, backend_factory: Callable[[bool], Backend], *,
                 save: Callable[[], None], notify: Callable[[dict], None],
                 join_timeout: float = 300, poll: float = 2.0, oplog: Any = None) -> None:
        self.plan = plan
        self._oplog = oplog
        self.run = run
        if run.get("status") == "running":  # after a restart, never continue without the user
            run["status"] = "step_ready" if run.get("mode") == "step" else "paused"
            run["paused_reason"] = "restart"
        run.pop("pausing", None)
        self._factory = backend_factory
        self._save = save
        self._notify = notify
        self.join_timeout = join_timeout
        self.poll = poll
        self._task: asyncio.Task | None = None
        self._pause = False
        self._lock = asyncio.Lock()

    # --- helpers ----------------------------------------------------------------------------------
    @property
    def backend(self) -> Backend:
        return self._factory(self.run["dry_run"])

    def _log(self, event: str, item: dict | None = None, detail: Any = None) -> None:
        entry = {"at": _now(), "event": event}
        if item:
            entry |= {"item": item["id"], "name": item["name"], "state": item["state"]}
        if detail is not None:
            entry["detail"] = detail
        self.run["log"] = (self.run["log"] + [entry])[-LOG_MAX:]
        if self._oplog is not None:
            failed = event in ("blocked_by_failure", "join_timeout") or (item and item["state"] == "failed")
            self._oplog.log("run", level="error" if failed else "info", event=event, run_id=self.run.get("run_id"),
                            dry_run=self.run.get("dry_run"), mode=self.run.get("mode"),
                            device=device_ref(item), detail=detail)

    def _emit(self, item: dict | None = None) -> None:
        self.run["current"] = self._current_id()
        self._save()
        self._notify({"run": {k: v for k, v in self.run.items() if k != "log"},
                      "item": item, "last_log": self.run["log"][-1] if self.run["log"] else None})

    def _current_id(self) -> str | None:
        return next((i for i in execution_order(self.plan) if self.plan["items"][i]["state"] not in TERMINAL),
                    None)

    def _require(self, action: str, item_id: str | None = None) -> None:
        c = controls(self.plan, self.run)
        if item_id is not None:
            if item_id not in self.plan["items"]:
                raise RunError(f"unknown item {item_id}")
            rule = c["items"].get(item_id, {}).get(action) or _no("not_current")
        else:
            rule = c[action]
        if not rule["enabled"]:
            raise RunError(f"{action} not allowed now ({rule['reason']})", rule["reason"])

    def _ready_status(self) -> str:
        return "step_ready" if self.run["mode"] == "step" else "paused"

    def _set(self, item: dict, state: str, **kw) -> None:
        transition(item, state, **kw)
        self._log("transition", item, kw.get("note") or kw.get("error"))

    # --- public API -------------------------------------------------------------------------------
    async def start(self, mode: str, *, dry_run: bool = True, confirm: str | None = None) -> None:
        if mode not in MODES:
            raise RunError(f"unknown mode {mode!r}", "unknown_mode")
        if self.run["status"] == "running":
            raise RunError("already running", "running")
        if not self.plan.get("backup_id"):
            raise RunError("a backup is required before starting", "no_backup")
        if requires_low_battery_ack(self.plan) and not self.plan["acks"].get("low_battery"):
            raise RunError("low_battery devices must be acknowledged first", "low_battery_ack")
        if not dry_run and confirm != CONFIRM_REAL:
            raise RunError(f"real mode needs confirm={CONFIRM_REAL!r}", "confirm_required")
        if self.run["status"] in STARTED:
            raise RunError("start not allowed now (run_active): finish, resume or skip first", "run_active")
        if current_item(self.plan) is None:
            raise RunError("nothing to migrate", "nothing_to_migrate")
        self.run.update(mode=mode, dry_run=dry_run, run_id=uuid.uuid4().hex[:12], paused_reason=None)
        self._log("start", detail={"mode": mode, "dry_run": dry_run})
        if mode == "auto":
            self._spawn()
        else:
            self.run["status"] = "step_ready"
            self._emit()

    async def next(self) -> None:
        """Step mode (or after a stop): perform exactly one transition."""
        self._require("next")
        before = self.run["status"]
        self.run["status"] = "running"
        await self._advance(wait=False)
        if self.run["status"] == "running":
            self.run["status"] = (before if before == "paused" else self._ready_status()) if self._current_id() \
                else "done"
        self._emit()

    def pause(self) -> None:
        self._require("pause")
        self._pause = True
        self.run["pausing"] = True
        self._emit()

    def halt(self) -> None:
        """Home Assistant is stopping: stop after the current step, whatever the state (no check)."""
        self._pause = True

    async def resume(self) -> None:
        self._require("resume")
        self.run["paused_reason"] = None
        if self.run["mode"] == "auto":
            self._spawn()
        else:
            self.run["status"] = "step_ready"
            await self.next()

    async def wait(self) -> None:
        if self._task:
            await asyncio.shield(self._task)

    def skip(self, item_id: str) -> None:
        self._require("skip", item_id)
        item = self.plan["items"][item_id]
        self._set(item, "skipped", note="skipped by user")
        self._after_user_fix()
        self._emit(item)

    def retry(self, item_id: str) -> None:
        self._require("retry", item_id)
        item = self.plan["items"][item_id]
        self._set(item, "pending", note="retry")
        self._after_user_fix()
        self._emit(item)

    def _after_user_fix(self) -> None:
        """After retry/skip the run waits for the user again: Resume (auto) or Next step (step mode)."""
        if self.run["status"] in ("failed", "waiting_user"):
            self.run["status"] = self._ready_status() if self._current_id() else "done"
            self.run["paused_reason"] = None

    # --- engine -----------------------------------------------------------------------------------
    def _spawn(self) -> None:
        if self._task and not self._task.done():
            raise RunError("already running")
        self._pause = False
        self.run["status"] = "running"
        self._emit()
        self._task = asyncio.get_running_loop().create_task(self._loop())

    async def _loop(self) -> None:
        while self.run["status"] == "running":
            if self._pause:
                self.run["status"] = "paused"
                self.run["paused_reason"] = "user"
                self._log("paused")
                break
            if not await self._advance(wait=True):
                break
            await asyncio.sleep(0)
        if self.run["status"] == "running":
            self.run["status"] = "done"
        self._pause = False
        self.run.pop("pausing", None)
        self._emit()

    async def _advance(self, *, wait: bool) -> bool:
        """One transition of the current item. Returns False when the run must stop."""
        async with self._lock:
            item_id = self._current_id()
            if item_id is None:
                self.run["status"] = "done"
                self._log("done")
                return False
            item = self.plan["items"][item_id]
            backend = self.backend
            try:
                return await self._step(item, backend, wait)
            except Exception as err:  # noqa: BLE001 - any backend error fails the device, not HA
                self._set(item, "failed", error=f"{type(err).__name__}: {err}")
                self.run["status"] = "failed"
                self._emit(item)
                return False

    async def _step(self, item: dict, backend: Backend, wait: bool) -> bool:
        state = item["state"]
        if state == "failed":
            self.run["status"] = "failed"
            self._log("blocked_by_failure", item)
            return False
        if state == "pending":
            if not await backend.backup_contains(item):
                raise RunError("device not found in the backup")
            self._set(item, "backup_done")
        elif state == "backup_done":
            if await backend.hue_device_present(item):
                self._did(backend, item, await backend.remove_from_hue(item))
                self._set(item, "removing_from_hue")
            else:
                self._set(item, "removing_from_hue", note="already absent from the bridge")
        elif state == "removing_from_hue":
            self._did(backend, item, await backend.permit_join(item))
            self._set(item, "waiting_pairing")
            if item.get("needs_user_action") and not backend.dry_run:
                self.run["status"] = "waiting_user"
                self._log("user_action_required", item, item["pairing"])
                self._emit(item)
                return False
        elif state == "waiting_pairing":
            if not await self._wait_join(item, backend, wait):
                self.run["status"] = "waiting_user"
                self._log("join_timeout", item, {"mac": item["mac"]})
                self._emit(item)
                return False
            self._set(item, "joined_zha")
        elif state == "joined_zha":
            result = await backend.restore(item)
            item["restore_result"] = result
            self._did(backend, item, result)
            self._set(item, "restored")
        self._emit(item)
        return True

    def _did(self, backend: Backend, item: dict, result: Any) -> None:
        if backend.dry_run and result is not None:
            self._log("would", item, result if isinstance(result, str) else f"restore {result}")

    async def _wait_join(self, item: dict, backend: Backend, wait: bool) -> bool:
        if await backend.zha_joined(item):
            return True
        if not wait:
            return False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.join_timeout
        while loop.time() < deadline and not self._pause:
            await asyncio.sleep(self.poll)
            if await backend.zha_joined(item):
                return True
        return False
