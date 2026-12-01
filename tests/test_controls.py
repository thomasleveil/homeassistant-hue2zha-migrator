"""Which run buttons are enabled in which state (single source: runner.controls), and why not; and the
progress view (outer loop: device N/M and queue; inner loop: one entry per step)."""

from __future__ import annotations

import pytest

from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import build_plan, transition
from custom_components.hue2zha.runner import controls, new_run, progress

from .hue_factory import HueHome

NAMES = ("start", "migrate", "stop", "rules")


def _plan() -> dict:
    h = HueHome()
    h.light("Lamp A", "Room")
    h.light("Lamp B", "Room")
    h.button("Button", "Room")
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    plan["backup_id"] = "b1"
    return plan


TABLE = {
    "idle": ({"start"}, {"migrate": "not_started", "stop": "not_waiting", "rules": "no_review"}),
    "ready": ({"migrate"}, {"start": "run_active", "stop": "not_waiting", "rules": "no_review"}),
    "running": (set(), {"start": "run_active", "migrate": "running", "stop": "not_waiting", "rules": "no_review"}),
    "timeout": ({"migrate"}, {"start": "run_active", "stop": "not_waiting", "rules": "no_review"}),
    "failed": (set(), {"start": "run_active", "migrate": "failed_device", "stop": "not_waiting"}),
    "review": ({"rules"}, {"start": "run_active", "migrate": "review", "stop": "not_waiting"}),
    "done": (set(), {"start": "nothing_to_migrate", "migrate": "not_started", "stop": "not_waiting"}),
}


@pytest.mark.parametrize("status", list(TABLE))
def test_state_to_buttons_table(status: str) -> None:
    plan = _plan()
    if status == "done":
        for i in plan["order"]:
            plan["items"][i]["state"] = "restored"
    if status == "failed":
        transition(plan["items"][plan["order"][0]], "failed", error="boom")
    c = controls(plan, new_run() | {"status": status})
    enabled, reasons = TABLE[status]
    assert {k for k in NAMES if c[k]["enabled"]} == enabled
    for name, reason in reasons.items():
        assert c[name]["enabled"] is False and c[name]["reason"] == reason, name


def test_stop_only_while_waiting_for_the_join() -> None:
    c = controls(_plan(), new_run() | {"status": "running", "phase": "wait_join", "wait": {"timeout": 300}})
    assert c["stop"]["enabled"] is True


def test_migrate_says_when_it_deletes_from_the_bridge() -> None:
    plan = _plan()
    first = plan["items"][plan["order"][0]]
    assert controls(plan, new_run() | {"status": "ready", "dry_run": False})["migrate"]["confirm_remove"] is True
    assert controls(plan, new_run() | {"status": "ready", "dry_run": True})["migrate"]["confirm_remove"] is False
    for st in ("backup_done", "removing_from_hue", "waiting_pairing"):
        transition(first, st)
    c = controls(plan, new_run() | {"status": "timeout", "dry_run": False})["migrate"]
    assert c["confirm_remove"] is False and c["resume"] is True  # already deleted: wait again


def test_item_controls_only_for_the_current_device() -> None:
    plan = _plan()
    first, second, _ = plan["order"]
    c = controls(plan, new_run() | {"status": "ready"})
    assert c["items"][first]["skip"]["enabled"] is True and second not in c["items"]
    c = controls(plan, new_run() | {"status": "running"})
    assert c["items"][first]["skip"]["reason"] == "running"
    transition(plan["items"][first], "failed", error="x")
    c = controls(plan, new_run() | {"status": "failed"})
    assert c["items"][first]["retry"]["enabled"] and c["items"][first]["skip"]["enabled"]


def test_progress_outer_loop_counts_and_queue() -> None:
    plan = _plan()
    a, b, c = plan["order"]
    for st in ("backup_done", "removing_from_hue", "waiting_pairing", "joined_zha", "configured", "restored"):
        transition(plan["items"][a], st)
    p = progress(plan, new_run() | {"status": "ready", "current": b})
    assert (p["item"], p["index"], p["total"]) == (b, 2, 3)
    assert p["done"] == [a] and p["next"] == [c]
    assert [s["status"] for s in p["steps"]] == ["todo"] * len(p["steps"])


def test_progress_steps_and_human_points() -> None:
    plan = _plan()
    a = plan["order"][0]
    p = progress(plan, new_run() | {"status": "ready", "current": a})
    codes = [s["code"] for s in p["steps"]]
    assert codes == ["check_backup", "remove_from_hue", "permit_join", "wait_join", "restore", "settings",
                     "rules", "verify"]
    human = {s["code"]: s["human"] for s in p["steps"]}
    assert human["remove_from_hue"] is None and human["rules"] is None  # deletion: bridge API; rules: safe defaults (t478u)
    step = progress(plan, new_run() | {"status": "ready", "current": a, "step_by_step": True})
    assert {s["code"]: s["human"] for s in step["steps"]}["rules"] == "review"  # step by step: reviewed
    assert next(s for s in p["steps"] if s["code"] == "remove_from_hue")["auto"] == "api"
    assert human["wait_join"] is None  # a light: deleting it resets it, no gesture
    button = plan["order"][2]
    human = {s["code"]: s["human"] for s in progress(plan, new_run(), button)["steps"]}
    assert human["wait_join"] == "gesture"

    item = plan["items"][a]
    for st in ("backup_done", "removing_from_hue", "waiting_pairing", "joined_zha"):
        transition(item, st)
    p = progress(plan, new_run() | {"status": "running", "current": a, "phase": "settings"})
    assert [s["status"] for s in p["steps"]] == ["done", "done", "done", "done", "done", "active", "todo", "todo"]
