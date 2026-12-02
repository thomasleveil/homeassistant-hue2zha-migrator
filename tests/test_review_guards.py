"""Guards of the 2026-12-02 fixes: what they must not change. These passed before the fixes too."""

from __future__ import annotations

from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import build_plan, set_flags, set_room

from .hue_factory import HueHome
from .test_runner import MockBackend, _plan, _runner
from .test_runner import _only_dimmer as only_dimmer


def test_excluding_then_including_still_works() -> None:
    """The orphan fix: the plain exclude / include of the plan is unchanged."""
    plan = _plan()
    first = plan["order"][0]
    set_flags(plan, first, excluded=True)
    assert set_room(plan, "Room", included=True) == [first] and plan["items"][first]["state"] == "pending"


def test_connectivity_issue_still_warns_and_a_connected_lamp_does_not() -> None:
    h = HueHome()
    h.light("Lamp A", "Room", status="connectivity_issue")
    h.light("Lamp B", "Room")
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    a, b = (plan["items"][i] for i in plan["order"])
    assert "connectivity_issue" in a["warnings"] and "connectivity_issue" not in b["warnings"]


async def test_an_unreachable_remote_is_still_migrated() -> None:
    """A battery device is reset with its own button: the bridge reaching it or not changes nothing."""
    plan = only_dimmer()
    backend = MockBackend()
    backend.reachable = False
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert ("delete", "Dimmer") in backend.calls


async def test_a_simulation_never_asks_to_confirm_a_skip() -> None:
    """Nothing is deleted in a simulation: its skip stays one click."""
    plan = _plan()
    backend = MockBackend()
    runner, _ = _runner(plan, backend, join_timeout=0.05)
    await runner.start()
    first = plan["order"][0]
    runner.skip(first)
    assert plan["items"][first]["state"] == "skipped" and "orphan" not in plan["items"][first]
