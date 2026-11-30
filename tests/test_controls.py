"""Which run buttons are enabled in which state (single source: runner.controls), and why not."""

from __future__ import annotations

import pytest

from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import build_plan, transition
from custom_components.hue2zha.runner import DryRunBackend, RunError, Runner, controls, new_run

from .hue_factory import HueHome
from .test_runner import MockBackend


def _plan() -> dict:
    h = HueHome()
    h.light("Lamp A", "Room")
    h.light("Lamp B", "Room")
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    plan["backup_id"] = "b1"
    return plan


def _enabled(c: dict) -> set[str]:
    return {k for k in ("start", "next", "pause", "resume") if c[k]["enabled"]}


# status -> (enabled run buttons, reason of each disabled one)
TABLE = {
    "idle": ({"start"}, {"next": "not_started", "pause": "not_running", "resume": "not_paused"}),
    "running": ({"pause"}, {"start": "run_active", "next": "running", "resume": "running"}),
    "step_ready": ({"next"}, {"start": "run_active", "pause": "step_mode", "resume": "step_mode"}),
    "paused": ({"next", "resume"}, {"start": "run_active", "pause": "not_running"}),
    "waiting_user": ({"resume"}, {"start": "run_active", "next": "waiting_user", "pause": "not_running"}),
    "failed": (set(), {"start": "run_active", "next": "failed_device", "pause": "not_running",
                       "resume": "failed_device"}),
    "done": (set(), {"start": "nothing_to_migrate", "next": "not_started", "pause": "not_running",
                     "resume": "not_paused"}),
}


@pytest.mark.parametrize("status", list(TABLE))
def test_state_to_buttons_table(status: str) -> None:
    plan = _plan()
    if status == "done":
        for i in plan["order"]:
            plan["items"][i]["state"] = "restored"
    if status == "failed":
        transition(plan["items"][plan["order"][0]], "failed", error="boom")
    c = controls(plan, new_run() | {"status": status, "mode": "step" if status == "step_ready" else "auto"})
    enabled, reasons = TABLE[status]
    assert _enabled(c) == enabled
    for name, reason in reasons.items():
        assert c[name] == {"enabled": False, "reason": reason}, name


def test_start_preconditions_explained() -> None:
    plan = _plan()
    plan["backup_id"] = None
    assert controls(plan, new_run())["start"]["reason"] == "no_backup"
    plan["backup_id"] = "b1"
    for i in plan["order"]:
        plan["items"][i]["excluded"] = True
    assert controls(plan, new_run())["start"]["reason"] == "nothing_to_migrate"


def test_pause_disabled_once_requested() -> None:
    c = controls(_plan(), new_run() | {"status": "running", "mode": "auto", "pausing": True})
    assert c["pause"] == {"enabled": False, "reason": "pausing"}


def test_item_controls_only_for_the_current_device() -> None:
    plan = _plan()
    first, second = plan["order"]
    c = controls(plan, new_run() | {"status": "step_ready", "mode": "step"})
    assert c["items"][first]["skip"]["enabled"] is True
    assert c["items"][first]["retry"] == {"enabled": False, "reason": "not_failed"}
    assert second not in c["items"]

    transition(plan["items"][first], "backup_done")
    transition(plan["items"][first], "removing_from_hue")
    c = controls(plan, new_run() | {"status": "step_ready", "mode": "step"})
    assert c["items"][first]["skip"] == {"enabled": False, "reason": "mid_step"}

    transition(plan["items"][first], "failed", error="x")
    c = controls(plan, new_run() | {"status": "failed", "mode": "auto"})
    assert c["items"][first]["retry"]["enabled"] and c["items"][first]["skip"]["enabled"]
    c = controls(plan, new_run() | {"status": "running", "mode": "auto"})
    assert c["items"][first]["skip"]["reason"] == "running"
    assert controls(plan, new_run())["items"] == {first: {"retry": {"enabled": True, "reason": None},
                                                         "skip": {"enabled": False, "reason": "not_started"}}}


# --- the runner enforces the same rules ----------------------------------------------------------

def _runner(plan, backend=None) -> Runner:
    backend = backend or MockBackend()
    return Runner(plan, new_run(), lambda dry: backend if not dry else DryRunBackend(),
                  save=lambda: None, notify=lambda e: None, join_timeout=0.05, poll=0.01)


async def test_step_mode_is_step_ready_not_paused_and_refuses_resume_and_pause() -> None:
    r = _runner(_plan())
    with pytest.raises(RunError, match="not_paused"):
        await r.resume()
    with pytest.raises(RunError, match="not_running"):
        r.pause()
    await r.start("step")
    assert r.run["status"] == "step_ready" and r.run.get("paused_reason") is None
    with pytest.raises(RunError, match="step_mode"):
        await r.resume()
    await r.next()
    assert r.run["status"] == "step_ready"


async def test_auto_pause_marks_reason_and_restart_explains_itself() -> None:
    plan = _plan()
    r = _runner(plan)
    await r.start("auto")
    r.pause()
    assert r.run["pausing"] is True
    await r.wait()
    assert r.run["status"] == "paused" and r.run["paused_reason"] == "user" and not r.run.get("pausing")
    await r.next()  # one step while paused: stays paused
    assert r.run["status"] in ("paused", "done")

    auto = Runner(plan, new_run() | {"status": "running", "mode": "auto"}, lambda d: DryRunBackend(),
                  save=lambda: None, notify=lambda e: None)
    assert auto.run["status"] == "paused" and auto.run["paused_reason"] == "restart"
    step = Runner(plan, new_run() | {"status": "running", "mode": "step"}, lambda d: DryRunBackend(),
                  save=lambda: None, notify=lambda e: None)
    assert step.run["status"] == "step_ready" and step.run["paused_reason"] == "restart"


async def test_failed_device_retry_or_skip_then_resume() -> None:
    plan = _plan()
    backend = MockBackend(fail_on="Lamp A")
    r = _runner(plan, backend)
    await r.start("auto", dry_run=False, confirm="MIGRATE")
    await r.wait()
    first, second = plan["order"]
    assert r.run["status"] == "failed"
    with pytest.raises(RunError, match="failed_device"):
        await r.resume()
    with pytest.raises(RunError, match="not_current"):
        r.skip(second)
    r.skip(first)  # a failed device can be skipped (left as is, to check by hand)
    assert plan["items"][first]["state"] == "skipped" and r.run["status"] == "paused"
    await r.resume()
    await r.wait()
    assert r.run["status"] == "done" and plan["items"][second]["state"] == "restored"
