"""Execution engine: auto / step modes, pause/resume, confirmations, idempotence (pure, mocked backend)."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import build_plan, set_flags
from custom_components.hue2zha.runner import DryRunBackend, RunError, Runner, new_run

from .hue_factory import HueHome


class MockBackend:
    """Stands for the real backend (dry_run False); records every mutation instead of doing it."""

    dry_run = False

    def __init__(self, joined_after: int = 0, present: bool = True, fail_on: str | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.joined_after = joined_after
        self.present = present
        self.fail_on = fail_on
        self.polls = 0

    async def backup_contains(self, item):
        return True

    async def hue_device_present(self, item):
        return self.present

    async def remove_from_hue(self, item):
        if self.fail_on == item["name"]:
            raise RuntimeError("bridge said no")
        self.calls.append(("delete", item["name"]))

    async def permit_join(self, item):
        self.calls.append(("permit", item["name"]))

    async def zha_joined(self, item):
        self.polls += 1
        return self.polls > self.joined_after

    async def restore(self, item):
        self.calls.append(("restore", item["name"]))
        return {"renamed": []}


def _plan(low_battery: bool = False) -> dict:
    h = HueHome()
    h.light("Lamp A", "Room")
    h.light("Lamp B", "Room")
    h.dimmer("Dimmer", "Room", battery=2 if low_battery else 80)
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    plan["backup_id"] = "b1"
    return plan


def _runner(plan, backend, **kw) -> tuple[Runner, list[dict]]:
    events: list[dict] = []
    saves: list[int] = []
    runner = Runner(plan, new_run(), lambda dry_run: backend if not dry_run else DryRunBackend(),
                    save=lambda: saves.append(1), notify=events.append, join_timeout=0.05, poll=0.01, **kw)
    runner.saves = saves
    return runner, events


def _states(plan) -> list[str]:
    return [plan["items"][i]["state"] for i in plan["order"]]


async def test_auto_dry_run_simulates_everything_without_mutation() -> None:
    plan = _plan()
    backend = MockBackend()
    runner, events = _runner(plan, backend)
    await runner.start("auto")
    await runner.wait()

    assert runner.run["status"] == "done" and runner.run["dry_run"] is True
    assert _states(plan) == ["restored"] * 3
    assert backend.calls == []
    would = [e["detail"] for e in runner.run["log"] if e["event"] == "would"]
    assert sum(d.startswith("delete clip/v2/resource/device/") for d in would) == 3
    assert sum(d.startswith("permit_join") for d in would) == 3
    assert events[-1]["run"]["status"] == "done" and len(runner.saves) >= 15


async def test_start_requires_backup_ack_and_explicit_confirmation() -> None:
    plan = _plan(low_battery=True)
    plan["backup_id"] = None
    runner, _ = _runner(plan, MockBackend())
    with pytest.raises(RunError, match="backup"):
        await runner.start("auto")
    plan["backup_id"] = "b1"
    with pytest.raises(RunError, match="low_battery"):
        await runner.start("auto")
    plan["acks"]["low_battery"] = True
    with pytest.raises(RunError, match="confirm"):
        await runner.start("auto", dry_run=False)
    with pytest.raises(RunError, match="mode"):
        await runner.start("turbo")
    await runner.start("step", dry_run=False, confirm="MIGRATE")
    assert runner.run["dry_run"] is False and runner.run["status"] == "step_ready"


async def test_step_mode_one_transition_per_click() -> None:
    plan = _plan()
    backend = MockBackend()
    runner, _ = _runner(plan, backend)
    await runner.start("step", dry_run=False, confirm="MIGRATE")
    first = plan["order"][0]
    seen = []
    for _ in range(5):
        await runner.next()
        seen.append(plan["items"][first]["state"])
    assert seen == ["backup_done", "removing_from_hue", "waiting_pairing", "joined_zha", "restored"]
    assert backend.calls == [("delete", "Lamp A"), ("permit", "Lamp A"), ("restore", "Lamp A")]
    assert runner.run["status"] == "step_ready" and runner.run["current"] == plan["order"][1]


async def test_auto_real_waits_for_user_action_and_join_timeout() -> None:
    plan = _plan()
    backend = MockBackend()
    runner, _ = _runner(plan, backend)
    await runner.start("auto", dry_run=False, confirm="MIGRATE")
    await runner.wait()
    # Lamps (deleted from the bridge = reset) went through; the dimmer needs a physical reset.
    assert _states(plan) == ["restored", "restored", "waiting_pairing"]
    assert runner.run["status"] == "waiting_user"
    assert runner.run["log"][-1]["event"] == "user_action_required"

    backend.joined_after = 10**6  # never joins
    await runner.resume()
    await runner.wait()
    assert runner.run["status"] == "waiting_user" and runner.run["log"][-1]["event"] == "join_timeout"

    backend.joined_after = 0
    backend.polls = 0
    await runner.resume()
    await runner.wait()
    assert runner.run["status"] == "done" and _states(plan) == ["restored"] * 3


async def test_failure_stops_run_and_retry() -> None:
    plan = _plan()
    backend = MockBackend(fail_on="Lamp B")
    runner, _ = _runner(plan, backend)
    await runner.start("auto", dry_run=False, confirm="MIGRATE")
    await runner.wait()
    b = plan["order"][1]
    assert runner.run["status"] == "failed"
    assert plan["items"][b]["state"] == "failed" and "bridge said no" in plan["items"][b]["error"]

    backend.fail_on = None
    runner.retry(b)
    assert plan["items"][b]["state"] == "pending" and runner.run["status"] == "paused"
    await runner.resume()
    await runner.wait()
    # the dimmer needs a physical reset: skip it once it is the current device
    assert runner.run["status"] == "waiting_user"
    runner.skip(plan["order"][2])
    assert _states(plan) == ["restored", "restored", "skipped"]


async def test_pause_and_resume() -> None:
    plan = _plan()
    runner, _ = _runner(plan, MockBackend())
    await runner.start("auto")
    runner.pause()
    await runner.wait()
    assert runner.run["status"] == "paused"
    assert _states(plan).count("restored") < 3
    await runner.resume()
    await runner.wait()
    assert runner.run["status"] == "done"


async def test_idempotent_already_removed_and_restart_never_resumes_alone() -> None:
    plan = _plan()
    set_flags(plan, plan["order"][2], excluded=True)
    backend = MockBackend(present=False)
    runner, _ = _runner(plan, backend)
    await runner.start("auto", dry_run=False, confirm="MIGRATE")
    await runner.wait()
    assert ("delete", "Lamp A") not in backend.calls  # already gone from the bridge: no second delete
    assert runner.run["status"] == "done"

    run = new_run() | {"status": "running", "mode": "auto"}
    restored = Runner(plan, run, lambda dry_run: backend, save=lambda: None, notify=lambda e: None)
    assert restored.run["status"] == "paused"
    await asyncio.sleep(0)
