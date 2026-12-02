"""Execution of a migration plan in two loops.

Outer loop: the devices in plan order. For each one the user decides: Migrate it, or Skip it.
Inner loop: the steps of one device, chained automatically:

    check_backup → remove_from_hue → permit_join → wait_join → restore → settings → rules → verify

The user is needed only for: the deletion from the Hue bridge (the "Migrate" click confirms it), the
physical gesture of battery devices (shown while the join is detected: nothing to click), and one
review of the automations generated from the Hue behaviors a device owns (create, or later).

Pure asyncio (no Home Assistant import). Every side effect goes through a Backend; the default one
(DryRunBackend) only describes what it would do.
"""

from __future__ import annotations

import asyncio
import inspect
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from .const import JOIN_TIMEOUT
from .devices import REGISTRY as DEVICES
from .domain import Batch, BatchRecap, LogEntry, Plan, PlanItem, RecapRules, Run
from .errors import Hue2ZhaError
from .issues import collect as collect_issues
from .oplog import device_ref
from .plan import (
    LOW_BATTERY_THRESHOLD,
    TERMINAL,
    execution_order,
    low_battery_items,
    requires_low_battery_ack,
    to_migrate,
    transition,
)

CONFIRM_REAL = "MIGRATE"
LOG_MAX = 500
SIM_JOIN_DELAY = 3.0  # simulated pairing: the spinner is shown for a few seconds
STEPS = ("check_backup", "remove_from_hue", "permit_join", "wait_join", "restore", "settings", "rules", "verify")
# plan state of the current device -> index of its next step
NEXT_STEP = {"pending": 0, "backup_done": 1, "removing_from_hue": 2, "waiting_pairing": 3, "joined_zha": 4,
             "configured": 6, "restored": len(STEPS)}
LEGACY = {"step_ready", "paused", "waiting_user"}  # statuses of versions <= 0.4


class RunError(Hue2ZhaError):
    """Run cannot start or continue. `reason` (when given) becomes the error code sent to the panel."""

    code = "run_error"

    def __init__(self, message: str, reason: str | None = None) -> None:
        super().__init__(message)
        if reason:
            self.code = reason


class Backend(Protocol):
    dry_run: bool

    async def backup_contains(self, item: PlanItem) -> bool: ...
    async def hue_device_present(self, item: PlanItem) -> bool: ...
    async def hue_device_reachable(self, item: PlanItem) -> bool: ...
    async def zigbee_channel(self) -> int | None: ...
    async def remove_from_hue(self, item: PlanItem) -> Any: ...
    async def permit_join(self, item: PlanItem) -> Any: ...
    async def wait_joined(self, item: PlanItem, timeout: float) -> bool: ...
    async def restore(self, item: PlanItem) -> Any: ...
    async def light_state(self, item: PlanItem) -> dict | None: ...
    async def restore_light(self, item: PlanItem) -> Any: ...
    async def apply_settings(self, item: PlanItem) -> Any: ...
    async def rules_for(self, item: PlanItem, plan: Plan) -> list[dict]: ...
    async def create_rules(self, proposals: list[dict], modes: dict[str, str] | None = None) -> Any: ...
    async def verify(self, item: PlanItem) -> Any: ...


class DryRunBackend:
    """Simulates every mutation; returns a description of what the real backend would do."""

    dry_run = True

    def __init__(self, backup_check: Callable[[dict], bool] | None = None, *, join_delay: float | None = None,
                 rules: Callable[[dict, dict], list[dict]] | None = None) -> None:
        self._backup_check = backup_check
        self._join_delay = join_delay
        self._rules = rules

    async def backup_contains(self, item: dict) -> bool:
        return self._backup_check(item) if self._backup_check else True

    async def hue_device_present(self, item: dict) -> bool:
        return True

    async def hue_device_reachable(self, item: dict) -> bool:
        return True

    async def zigbee_channel(self) -> int | None:
        return None  # not read in a simulation (the real run checks it before the deletion)

    async def remove_from_hue(self, item: dict) -> str:
        return f"delete clip/v2/resource/device/{item['hue_device_id']} on {item['bridge_title']}"

    async def permit_join(self, item: dict) -> str:
        return f"permit_join (zha) for {item['name']}"

    async def wait_joined(self, item: dict, timeout: float) -> bool:
        await asyncio.sleep(SIM_JOIN_DELAY if self._join_delay is None else self._join_delay)
        return True

    async def restore(self, item: dict) -> dict:
        step = next((s for s in item["steps"] if s["code"] == "restore"), None)
        return {"would_restore": step["params"] if step else None}

    async def light_state(self, item: dict) -> dict | None:
        return None  # nothing read in a simulation

    async def restore_light(self, item: dict) -> dict:
        return {"would_restore": item.get("pre_state"), "would_restore_note": "on/off, brightness, colour read before the DELETE"}

    async def apply_settings(self, item: dict) -> dict:
        from .settings import motion_sensitivity_option, powerup_writes

        settings = item.get("settings") or {}
        writes, notes = powerup_writes(settings.get("powerup"))
        out: dict[str, Any] = {"would_write": [f"{w['name']}={w['value']}" for w in writes], "notes": notes}
        option = motion_sensitivity_option(item.get("model_id"), settings.get("motion_sensitivity"))
        if option:
            out["would_select"] = f"motion_sensitivity={option}"
        return out

    async def rules_for(self, item: dict, plan: dict) -> list[dict]:
        return self._rules(item, plan) if self._rules else []

    async def create_rules(self, proposals: list[dict], modes: dict[str, str] | None = None) -> dict:
        return {"would_create": [p["id"] for p in proposals]}

    async def verify(self, item: dict) -> str:
        return f"check that {item['name']} is in ZHA with its name and area"


def new_run() -> Run:
    return {"status": "idle", "dry_run": True, "current": None, "log": [], "phase": None, "wait": None, "batch": None,
            "review": None, "last_batch": None}


def safe_modes(proposals: list[dict]) -> tuple[dict[str, str], dict[str, str]]:
    """Batch defaults for the generated automations, never destructive (t478u: no review outside step
    by step). New: created. Already there and the same (ours, or made by hand on this remote): adopted.
    Different, made by hand on the remote, or helpers missing: kept as is, nothing written, reported.
    Returns (modes for create_rules, outcome per proposal: created | adopted | conflict | different |
    helpers_missing)."""
    modes, outcome = {}, {}
    for p in proposals:
        if p.get("disabled"):
            continue
        a = p.get("audit") or {"status": "missing", "config_diff": [], "helpers": {"missing": []}}
        missing = (a.get("helpers") or {}).get("missing") or []
        status = a.get("status")
        if status == "identical" or (status == "conflict" and not a.get("config_diff") and not missing):
            modes[p["id"]], outcome[p["id"]] = "adopt", "adopted"
        elif status in ("conflict", "different"):
            modes[p["id"]], outcome[p["id"]] = "keep", status
        elif missing:
            modes[p["id"]], outcome[p["id"]] = "keep", "helpers_missing"
        else:
            outcome[p["id"]] = "created"
    return modes, outcome


# Run statuses: idle -> ready (the user decides for the current device) -> running (automatic steps,
# including the pairing wait) -> ready (next device) ... -> done. Stops: timeout (no join in time, or
# waiting stopped), failed (a step failed), review (generated automations to validate).
STARTED = {"ready", "running", "timeout", "failed", "review"}
SKIPPABLE = {"pending", "backup_done", "waiting_pairing", "failed"}


def _yes(**extra) -> dict:
    return {"enabled": True, "reason": None, **extra}


def _no(reason: str, **extra) -> dict:
    return {"enabled": False, "reason": reason, **extra}


def _existing(p: dict) -> str | None:
    """The automation already in Home Assistant for this proposal (made by hand on the remote, or ours)."""
    autos = (p.get("audit") or {}).get("automations") or []
    return next((a.get("id") for a in autos if not a.get("same_id")), None) or next((a.get("id") for a in autos), None)


def current_item(plan: Plan) -> str | None:
    return next((i for i in execution_order(plan) if plan["items"][i]["state"] not in TERMINAL), None)


def controls(plan: Plan, run: Run) -> dict[str, Any]:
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
        # named devices and threshold: the panel says exactly what to tick, next to Start
        start = _no("low_battery_ack", items=low_battery_items(plan), threshold=LOW_BATTERY_THRESHOLD)
    elif cur is None:
        start = _no("nothing_to_migrate")
    else:
        start = _yes()
    state = plan["items"][cur]["state"] if cur else None
    in_batch = bool(cur) and cur in ((run.get("batch") or {}).get("ids") or ())  # the batch dialog confirmed it
    gone = bool(cur) and bool(plan["items"][cur].get("removed_from_hue"))  # nothing left to delete: nothing to confirm
    flags = {"confirm_remove": (bool(cur) and not run.get("dry_run", True) and state in ("pending", "backup_done")
                                and not in_batch and not gone),
             "resume": state not in (None, "pending")}
    if status in ("ready", "timeout") and cur:
        migrate = _yes(**flags)
    else:
        migrate = _no({"running": "running", "failed": "failed_device", "review": "review"}.get(status, "not_started"),
                      **flags)
    stop = _yes() if status == "running" and run.get("wait") else _no("not_waiting")
    gesture = _yes() if status == "running" and (run.get("wait") or {}).get("needs_gesture") else _no("no_gesture")
    rules = _yes() if status == "review" else _no("no_review")
    batch = run.get("batch")
    batch_stop = (_no("no_batch") if not batch else _no("batch_stopping") if batch.get("stop")
                  else _yes() if status in ("running", "review") else _no("not_running"))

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
        elif _left_in_no_network(item, run):
            skip = _yes(deleted=True)  # to confirm: skipping leaves it off Hue and out of ZHA
        else:
            skip = _yes()
        items[item_id] = {"retry": retry, "skip": skip}
    return {"start": start, "migrate": migrate, "stop": stop, "gesture_done": gesture, "rules": rules, "batch_stop": batch_stop,
            "items": items}


def _left_in_no_network(item: PlanItem, run: Run) -> bool:
    """Real run, device deleted from the Hue bridge (or found absent) and never seen in ZHA."""
    return not run.get("dry_run", True) and bool(item.get("removed_from_hue")) and not item.get("join_proof")


def progress(plan: Plan, run: Run, item_id: str | None = None) -> dict[str, Any]:
    """Outer loop (device N/M, done / next) and inner loop (one entry per step, with its status:
    todo | active | done | failed | timeout | skipped, and the human point it needs, if any)."""
    order = execution_order(plan)
    item_id = item_id or run.get("current") or current_item(plan)
    item = plan["items"].get(item_id) if item_id else None
    done = [i for i in order if plan["items"][i]["state"] in TERMINAL]
    nxt = [i for i in order if plan["items"][i]["state"] not in TERMINAL and i != item_id]
    steps = []
    if item:
        state = item["state"]
        n = NEXT_STEP.get(state, 0)
        failed_at = STEPS.index(item["failed_step"]) if state == "failed" and item.get("failed_step") in STEPS else None
        if failed_at is not None:
            n = failed_at
        active = None
        if item_id == run.get("current"):
            if run["status"] == "running":
                phase = run.get("phase")
                active = max(n, STEPS.index(phase)) if phase in STEPS else n
            elif run["status"] == "review":
                active = STEPS.index("rules")
        rules = item.get("rules") or {}
        for i, code in enumerate(STEPS):
            if failed_at is not None and i == failed_at:
                status = "failed"
            elif active is not None and i < active or i < n:
                status = "done"
            elif active is not None and i == active:
                status = "active"
            elif code == "wait_join" and run["status"] == "timeout" and item_id == run.get("current") and n == i:
                status = "timeout"
            else:
                status = "todo"
            if code == "rules" and status == "done" and rules.get("status") in (None, "none"):
                status = "skipped"
            # remove_from_hue is a DELETE through the bridge API (confirmed by the Migrate click): automatic
            # the review is a human point only step by step (t478u); the gesture always (ZHA detects the join)
            review = "review" if run.get("step_by_step") or run["status"] == "review" else None
            human = {"rules": review, "wait_join": "gesture" if item.get("needs_user_action") else None}.get(code)
            entry = {"code": code, "status": status, "human": human, "auto": "api" if code == "remove_from_hue" else None}
            if code == "wait_join" and status == "done":
                entry["proof"] = item.get("join_proof") or "detected"
            steps.append(entry)
    return {"item": item_id, "index": order.index(item_id) + 1 if item_id in order else None, "total": len(order),
            "done": done, "next": nxt, "steps": steps}


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Runner:
    def __init__(self, plan: Plan, run: Run,
                 backend_factory: Callable[[bool], Backend] | Callable[[bool], Awaitable[Backend]], *,
                 save: Callable[[], None], notify: Callable[[dict], None],
                 join_timeout: float = JOIN_TIMEOUT, oplog: Any = None) -> None:
        self.plan = plan
        self._oplog = oplog
        self.run = run
        if run.get("status") == "running" or run.get("status") in LEGACY:  # never continue without the user
            run["status"] = "ready"
            run["paused_reason"] = "restart"
        # A Runner is built on a stored run only when Home Assistant starts: the batch confirmed before the
        # restart is over, whatever the status it stopped in. The next deletion is confirmed again.
        run["batch"] = None
        run.pop("mode", None)
        run.pop("pausing", None)
        for key in ("phase", "wait", "review"):
            run.setdefault(key, None)
        if run["status"] != "review":
            run["phase"], run["wait"] = None, None
        self._factory = backend_factory
        self._save = save
        self._notify = notify
        self.join_timeout = join_timeout
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._gesture = asyncio.Event()
        self._lock = asyncio.Lock()

    # --- helpers ----------------------------------------------------------------------------------
    async def _backend(self) -> Backend:
        """The backend for this run's mode. The factory may be async (the manager reads the backup in the
        executor), or a plain function (tests)."""
        backend = self._factory(self.run["dry_run"])
        return await backend if inspect.isawaitable(backend) else backend

    def _log(self, event: str, item: PlanItem | None = None, detail: Any = None) -> None:
        entry: LogEntry = {"at": _now(), "event": event}
        if item:
            entry |= {"item": item["id"], "name": item["name"], "state": item["state"]}
        if detail is not None:
            entry["detail"] = detail
        self.run["log"] = (self.run["log"] + [entry])[-LOG_MAX:]
        if self._oplog is not None:
            failed = bool(item and item["state"] == "failed")
            level = "error" if failed else "warning" if event == "join_timeout" else "info"
            self._oplog.log("run", level=level, event=event, run_id=self.run.get("run_id"),
                            dry_run=self.run.get("dry_run"), phase=self.run.get("phase"),
                            device=device_ref(item), detail=detail)

    def _emit(self, item: PlanItem | None = None) -> None:
        self.run["current"] = current_item(self.plan)
        self._save()
        self._notify({"run": {k: v for k, v in self.run.items() if k != "log"},
                      "item": item, "last_log": self.run["log"][-1] if self.run["log"] else None})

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

    def _set(self, item: PlanItem, state: str, **kw: Any) -> None:
        transition(item, state, **kw)
        self._log("transition", item, kw.get("note") or kw.get("error"))

    def _did(self, backend: Backend, item: PlanItem, result: Any) -> None:
        if backend.dry_run and result is not None:
            self._log("would", item, result if isinstance(result, str) else f"{self.run.get('phase')} {result}")

    # --- public API -------------------------------------------------------------------------------
    async def start(self, *, dry_run: bool = True, confirm: str | None = None) -> None:
        if self.run["status"] == "running":
            raise RunError("already running", "running")
        if not self.plan.get("backup_id"):
            raise RunError("a backup is required before starting", "no_backup")
        if requires_low_battery_ack(self.plan) and not self.plan["acks"].get("low_battery"):
            raise RunError("low_battery devices must be acknowledged first", "low_battery_ack")
        if not dry_run and confirm != CONFIRM_REAL:
            raise RunError(f"real mode needs confirm={CONFIRM_REAL!r}", "confirm_required")
        if self.run["status"] in STARTED:
            raise RunError("start not allowed now (run_active): finish, or skip first", "run_active")
        if current_item(self.plan) is None:
            raise RunError("nothing to migrate", "nothing_to_migrate")
        self.run.update(dry_run=dry_run, run_id=uuid.uuid4().hex[:12], paused_reason=None, status="ready")
        self._log("start", detail={"dry_run": dry_run})
        self._emit()

    async def migrate(self, *, confirm_remove: bool = False, batch: str | None = None, step_by_step: bool = False) -> None:
        """Migrate the current device (or continue it: wait again after a timeout, after a restart).

        batch "all": every device left in the queue, confirmed once (confirm_remove covers the deletion of
        each of them from the bridge), then chained without asking again; only the physical gestures and
        the reviews of automations stop it; "stop_batch" ends it after the current device. "one": a batch
        of one. None: keep the current batch (wait again, resume). step_by_step: a pause before each
        device and at each review of automations; otherwise they apply with safe defaults."""
        self._require("migrate")
        flags = controls(self.plan, self.run)["migrate"]
        if flags["confirm_remove"] and not confirm_remove:
            raise RunError("deleting the device from the Hue bridge needs confirm_remove=true", "confirm_remove_required")
        cur = current_item(self.plan)
        item = self.plan["items"][cur]
        if batch in ("all", "one"):
            ids = to_migrate(self.plan) if batch == "all" else [cur]
            ids = ids[ids.index(cur):] if cur in ids else [cur]
            self.run["batch"] = {"ids": ids, "total": len(ids), "stop": False, "mode": batch, "step": bool(step_by_step)}
            self.run["step_by_step"] = bool(step_by_step)
            self.run["last_batch"] = None
            self._log("batch_start", item, {"mode": batch, "total": len(ids), "step_by_step": bool(step_by_step)})
        self._log("device_start", item, {"resume": flags["resume"]})
        self._spawn(self._chain(item))

    def stop(self) -> None:
        """Stop waiting for the join (the device stays deleted from the bridge: wait again, or skip)."""
        self._require("stop")
        self._stop.set()

    def stop_batch(self) -> None:
        """Stop the batch after the current device (never in the middle of a device)."""
        self._require("batch_stop")
        self.run["batch"]["stop"] = True
        self._log("batch_stop_requested")
        self._emit()

    def _end_batch(self) -> None:
        b = self.run.get("batch")
        if not b:
            return
        done = sum(1 for i in b["ids"] if self.plan["items"][i]["state"] in TERMINAL)
        self.run["batch"] = None
        self.run["last_batch"] = self._recap(b, done)
        self._log("batch_end", detail={"stopped": bool(b["stop"]), "done": done})

    def _recap(self, b: Batch, done: int) -> BatchRecap:
        """End of batch: what was created, adopted, and left as is (to review later)."""
        out: RecapRules = {"created": [], "adopted": [], "left": []}
        for i in b["ids"]:
            item = self.plan["items"][i]
            for r in (item.get("rules") or {}).get("auto_results") or []:
                row = {"device": item["name"], "id": r["id"], "alias": r.get("alias"), "existing": r.get("existing")}
                if r["outcome"] == "created":
                    out["created"].append(row)
                elif r["outcome"] == "adopted":
                    out["adopted"].append(row)
                else:
                    out["left"].append(row | {"reason": r["outcome"]})
        issues = [{"device": self.plan["items"][i]["name"], "id": i, "issues": self.plan["items"][i]["issues"]}
                  for i in b["ids"] if self.plan["items"][i].get("issues")]
        return {"total": b["total"], "done": done, "stopped": bool(b["stop"]), "step_by_step": bool(b.get("step")),
                "rules": out, "issues": issues}

    async def _continue_batch(self) -> None:
        """Next device of the batch, without asking again, while the previous one ended normally."""
        while self.run["status"] == "ready" and self.run.get("batch"):
            b, cur = self.run["batch"], current_item(self.plan)
            if b["stop"] or cur not in b["ids"]:
                self._end_batch()
                self._emit()
                return
            if b.get("step"):  # step by step: the user starts each device ("Migrate this device")
                self._emit()
                return
            item = self.plan["items"][cur]
            self._stop = asyncio.Event()
            self.run.update(status="running", paused_reason=None)
            self._log("batch_next", item)
            self._emit(item)
            await self._chain(item)
        if self.run["status"] == "done":
            self._end_batch()
            self._emit()

    def gesture_done(self) -> None:
        """The user says the gesture is done. Simulation: stands for the join. Real: opens the pairing again;
        only ZHA seeing the device ends the step (no green without proof)."""
        self._require("gesture_done")
        self._gesture.set()

    def halt(self) -> None:
        """Home Assistant is stopping: stop now, whatever the state (no check)."""
        self._stop.set()
        if self._task and not self._task.done():
            self._task.cancel()

    async def wait(self) -> None:
        if self._task:
            try:
                await asyncio.shield(self._task)
            except asyncio.CancelledError:
                pass

    def skip(self, item_id: str, *, confirm_deleted: bool = False) -> None:
        """Give up on a device. Once it is deleted from the bridge and not in ZHA, skipping leaves it in
        neither network: that needs confirm_deleted, and the device is kept as an orphan (shown as such,
        and put back in the queue by including it again)."""
        self._require("skip", item_id)
        item = self.plan["items"][item_id]
        orphan = _left_in_no_network(item, self.run)
        if orphan and not confirm_deleted:
            raise RunError("this device is already deleted from the Hue bridge and not in ZHA: skipping it leaves "
                           "it in neither network (confirm_deleted=true)", "confirm_skip_deleted")
        if orphan:
            item["orphan"] = True
        item.pop("error_code", None)
        self._set(item, "skipped", note="skipped by user: deleted from Hue, not in ZHA" if orphan else "skipped by user")
        self._next_device()
        self._emit(item)

    def retry(self, item_id: str) -> None:
        self._require("retry", item_id)
        item = self.plan["items"][item_id]
        item.pop("failed_step", None)
        item.pop("error_code", None)
        self._set(item, "pending", note="retry")
        if self.run["status"] in ("failed", "timeout"):
            self.run["status"] = "ready"
        self._emit(item)

    async def apply_rules(self) -> None:
        self._require("rules")
        item = self.plan["items"][current_item(self.plan)]
        proposals = self.run["review"] or []
        self._spawn(self._finish(item, proposals, create=True))

    async def skip_rules(self) -> None:
        self._require("rules")
        item = self.plan["items"][current_item(self.plan)]
        self._spawn(self._finish(item, self.run["review"] or [], create=False))

    # --- engine -----------------------------------------------------------------------------------
    def _spawn(self, coro) -> None:
        if self._task and not self._task.done():
            coro.close()
            raise RunError("already running", "running")
        self._stop = asyncio.Event()
        self.run.update(status="running", paused_reason=None)
        self._emit()
        self._task = asyncio.get_running_loop().create_task(self._guard(coro))

    async def _guard(self, coro) -> None:
        async with self._lock:
            item = self.plan["items"].get(self.run.get("current") or "")
            try:
                await coro
                await self._continue_batch()
            except asyncio.CancelledError:  # a restart ends the batch: it is confirmed again
                self.run.update(status="ready", phase=None, wait=None, paused_reason="restart", batch=None)
                self._save()
                raise
            except Exception as err:  # noqa: BLE001 - any backend error fails the device, not HA
                item = self.plan["items"].get(self.run.get("current") or "") or item
                if item is not None and item["state"] != "failed":
                    item["failed_step"] = self.run.get("phase") or STEPS[NEXT_STEP.get(item["state"], 0)]
                    item["error_code"] = getattr(err, "code", None)
                    self._set(item, "failed", error=f"{type(err).__name__}: {err}")
                self.run.update(status="failed", phase=None, wait=None)
                self._emit(item)

    def _phase(self, code: str, item: PlanItem) -> None:
        self.run["phase"] = code
        self._emit(item)

    async def _chain(self, item: PlanItem) -> None:
        backend = await self._backend()
        permitted = False
        while True:
            state = item["state"]
            if state == "pending":
                self._phase("check_backup", item)
                if not await backend.backup_contains(item):
                    raise RunError("device not found in the backup")
                self._set(item, "backup_done")
            elif state == "backup_done":
                self._phase("remove_from_hue", item)
                if "pre_state" not in item:  # a reset bulb comes back on: its state, put back after the join
                    item["pre_state"] = await backend.light_state(item)
                await self._check_green_power_channel(item, backend)
                if await backend.hue_device_present(item):
                    # The bridge resets a lamp by telling it to leave the network: one it cannot reach would be
                    # deleted and stay bound to Hue. Devices reset by hand (button) do not depend on it.
                    if ((item.get("pairing") or {}).get("method") == "hue_delete_resets"
                            and not await backend.hue_device_reachable(item)):
                        raise RunError("the Hue bridge cannot reach this device (switched off at the wall?): deleting it "
                                       "would not reset it. Nothing was deleted: power it on, then retry", "hue_unreachable")
                    # Nothing is deleted before ZHA has accepted to open the pairing: a failure here leaves the
                    # device on the bridge.
                    self._did(backend, item, await backend.permit_join(item))
                    permitted = True
                    self._did(backend, item, await backend.remove_from_hue(item))
                    item["removed_from_hue"] = True
                    self._set(item, "removing_from_hue")
                else:
                    item["removed_from_hue"] = True
                    self._set(item, "removing_from_hue", note="already absent from the bridge")
            elif state == "removing_from_hue":
                self._phase("permit_join", item)
                seen = bool(item.get("join_proof"))  # a retry after the join: already in ZHA, the network stays closed
                if not permitted and not seen:
                    self._did(backend, item, await backend.permit_join(item))
                    permitted = True
                self._set(item, "waiting_pairing")
                if item.get("needs_user_action") and not seen:
                    self._log("user_action_required", item, item["pairing"])
            elif state == "waiting_pairing":
                if not permitted and not item.get("join_proof"):  # wait again / after a restart: the window is short
                    self._phase("permit_join", item)
                    self._did(backend, item, await backend.permit_join(item))
                    permitted = True
                if not await self._wait_join(item, backend):
                    return
                self._set(item, "joined_zha")
            elif state == "joined_zha":
                self._phase("restore", item)
                result = await backend.restore(item)
                item["restore_result"] = result
                self._did(backend, item, result)
                done = item.get("light_restore")
                if not (isinstance(done, dict) and "error" not in done):  # once: a retry never puts an old state back
                    result = await backend.restore_light(item)  # t480u: on/off, brightness, colour from before the DELETE
                    item["light_restore"] = result
                    self._did(backend, item, result)
                self._phase("settings", item)
                try:
                    result = await backend.apply_settings(item)
                except Exception as err:  # noqa: BLE001 - the device is migrated: reported, written again later
                    result = {"error": f"{type(err).__name__}: {err}"}
                    self._log("settings_failed", item, result["error"])
                item["settings_result"] = result
                self._did(backend, item, result)
                self._set(item, "configured")
            elif state == "configured":
                self._phase("rules", item)
                proposals = await backend.rules_for(item, self.plan)
                if proposals and not self.run.get("step_by_step"):
                    await self._auto_rules(item, proposals)
                    return
                if proposals:
                    self.run.update(status="review", phase=None, review=proposals)
                    self._log("rules_review", item, [p["id"] for p in proposals])
                    self._emit(item)
                    return
                await self._finish(item, [], create=False)
                return
            else:
                return
            self._emit(item)

    async def _check_green_power_channel(self, item: PlanItem, backend: Backend) -> None:
        """A Green Power switch (Hue Tap) joins only a network on one of its channels, and deleting it from the
        bridge does not reset it: the ZHA channel is checked before anything is deleted (real run only)."""
        if (item.get("pairing") or {}).get("method") != "green_power_channel" or backend.dry_run:
            return
        switch = DEVICES.green_power_switch(item.get("model_id"))
        allowed = ", ".join(str(c) for c in sorted(switch.channels)) if switch else "?"
        channel = await backend.zigbee_channel()
        if channel is None:
            raise RunError(f"the ZHA channel cannot be read: this Green Power switch joins only a network on channel "
                           f"{allowed}. Nothing was deleted", "zgp_channel_unknown")
        if switch is None or channel not in switch.channels:
            raise RunError(f"ZHA runs on channel {channel}: this Green Power switch joins only channel {allowed}. "
                           "Nothing was deleted: it stays on the Hue bridge", "zgp_channel_wrong")

    async def _finish(self, item: PlanItem, proposals: list[dict], *, create: bool) -> None:
        backend = await self._backend()
        if proposals:
            self._phase("rules", item)
            if create:
                result = await backend.create_rules(proposals)
                self._did(backend, item, result)
                result = result if isinstance(result, dict) else {}
                conflicts = result.get("conflicts") or []
                ids = [p["id"] for p in proposals]
                # another automation already fires on this remote: nothing written, the user chooses
                # (adopt / update / replace) in "Automations of the migrated devices"
                item["rules"] = {"status": "conflict" if conflicts else "created", "ids": ids, "conflicts": conflicts}
                if result.get("not_loaded"):  # written, then rejected by Home Assistant at the reload
                    item["rules"]["not_loaded"] = list(result["not_loaded"])
                self._log("rules_conflict" if conflicts else "rules_created", item, conflicts or ids)
            else:
                item["rules"] = {"status": "later", "ids": [p["id"] for p in proposals]}
                self._log("rules_later", item, [p["id"] for p in proposals])
        else:
            item.setdefault("rules", {"status": "none", "ids": []})
        self.run["review"] = None
        self._phase("verify", item)
        result = await backend.verify(item)
        item["verify_result"] = result
        self._did(backend, item, result)
        item["issues"] = collect_issues(item)  # what the restore left undone: shown on the device and in the recap
        if item["issues"]:
            self._log("device_issues", item, [i["code"] for i in item["issues"]])
        self._set(item, "restored")
        self._log("device_done", item)
        self._next_device()
        self._emit(item)

    async def _auto_rules(self, item: PlanItem, proposals: list[dict]) -> None:
        """No review (t478u): safe defaults, nothing replaced nor disabled; then the device ends as usual."""
        backend = await self._backend()
        modes, outcome = safe_modes(proposals)
        result = await backend.create_rules(proposals, modes)
        self._did(backend, item, result)
        result = result if isinstance(result, dict) else {}
        for pid in result.get("conflicts") or []:  # the backend saw a conflict the audit had not: kept
            if outcome.get(pid) == "created":
                outcome[pid] = "conflict"
        not_loaded = [pid for pid in result.get("not_loaded") or [] if outcome.get(pid) == "created"]
        for pid in not_loaded:  # written, then rejected by Home Assistant at the reload: not "created"
            outcome[pid] = "not_loaded"
        reported = result.get("adopted") or {}
        adopted = {p["id"]: reported.get(p["id"]) or _existing(p) for p in proposals if outcome.get(p["id"]) == "adopted"}
        if not backend.dry_run:  # a simulation adopts nothing
            self.plan.setdefault("adopted", {}).update({k: v for k, v in adopted.items() if v})
        results = [{"id": p["id"], "alias": p.get("alias") or (p.get("config") or {}).get("alias"), "outcome": outcome[p["id"]],
                    "existing": _existing(p) if outcome[p["id"]] != "created" else None}
                   for p in proposals if p["id"] in outcome]
        left = [r["id"] for r in results if r["outcome"] not in ("created", "adopted", "not_loaded")]
        item["rules"] = {"status": "conflict" if left else "created", "auto": True, "ids": [p["id"] for p in proposals],
                         "conflicts": left, "auto_results": results} | ({"not_loaded": not_loaded} if not_loaded else {})
        self._log("rules_auto", item, {"modes": modes, "outcome": outcome})
        await self._finish(item, [], create=False)

    def _next_device(self) -> None:
        self.run.update(phase=None, wait=None, review=None)
        if current_item(self.plan) is None:
            self.run["status"] = "done"
            self._log("done")
        else:
            self.run["status"] = "ready"

    async def _simulated_gesture(self) -> bool:
        try:
            await asyncio.wait_for(self._gesture.wait(), self.join_timeout)
        except TimeoutError:
            return False
        return True

    async def _wait_join(self, item: PlanItem, backend: Backend) -> bool:
        self.run["phase"] = "wait_join"
        started = datetime.now(UTC)
        needs = bool(item.get("needs_user_action"))
        self._gesture = asyncio.Event()
        self.run["wait"] = {"started_at": started.isoformat(), "timeout": self.join_timeout,
                            "deadline": (started + timedelta(seconds=self.join_timeout)).isoformat(),
                            "needs_gesture": needs, "gesture_reported": False}
        self._emit(item)
        if backend.dry_run:
            self._log("would", item, f"wait until {item['name']} joins ZHA (detected automatically)")
        if backend.dry_run and needs:  # simulated gesture: the user's "done" click stands for the join
            waiter = asyncio.ensure_future(self._simulated_gesture())
        else:
            waiter = asyncio.ensure_future(backend.wait_joined(item, self.join_timeout))
        stopper = asyncio.ensure_future(self._stop.wait())
        gesture: asyncio.Future | None = None
        try:
            while True:
                watch = {waiter, stopper}
                if needs and not backend.dry_run:
                    gesture = asyncio.ensure_future(self._gesture.wait())
                    watch.add(gesture)
                done, _ = await asyncio.wait(watch, return_when=asyncio.FIRST_COMPLETED)
                if gesture is not None and gesture in done and not ({waiter, stopper} & done):
                    self._gesture.clear()  # real: still waiting for the proof; pairing opened again
                    self.run["wait"]["gesture_reported"] = True
                    self._log("gesture_reported", item)
                    await backend.permit_join(item)
                    self._emit(item)
                    continue
                break
        finally:
            for t in (waiter, stopper, gesture):
                if t is not None and not t.done():
                    t.cancel()
        if waiter in done and waiter.result():
            self.run["wait"] = None
            item["join_proof"] = "simulated" if backend.dry_run else "detected"
            self._log("joined", item)
            return True
        stopped = stopper in done and waiter not in done
        item.pop("join_proof", None)  # not there (any more): waiting again opens the pairing
        self.run.update(status="timeout", phase=None, wait={**self.run["wait"], "stopped": stopped})
        self._log("wait_stopped" if stopped else "join_timeout", item, {"timeout": self.join_timeout})
        self._emit(item)
        return False
