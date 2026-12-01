"""Per-room selection: include/exclude a whole room, or migrate only one room."""

from __future__ import annotations

from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import (
    PlanError,
    build_plan,
    execution_order,
    only_room,
    room_summary,
    set_flags,
    set_room,
    to_migrate,
    transition,
)

from .hue_factory import HueHome
from .test_dump import home  # noqa: F401
from .test_panel_api import _by_name, _cmd


def _plan() -> dict:
    h = HueHome()
    h.light("Salon 1", "Salon")
    h.light("Salon 2", "Salon")
    h.dimmer("Dimmer salon", "Salon")
    h.light("Chambre 1", "Chambre")
    h.tap("Tap chambre", "Chambre")
    h.light("Lone", None)
    return build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}],
                      zha_macs=set())


def _id(plan: dict, name: str) -> str:
    return next(i for i, it in plan["items"].items() if it["name"] == name)


def _rooms(plan: dict) -> dict:
    return {r["room"]: r for r in room_summary(plan)}


def _migrated(plan: dict) -> list[str]:
    return sorted(plan["items"][i]["name"] for i in execution_order(plan))


def test_summary_counts_and_tristate() -> None:
    plan = _plan()
    rooms = room_summary(plan)
    assert [r["room"] for r in rooms] == plan["room_order"]
    by = _rooms(plan)
    assert (by["Salon"]["total"], by["Salon"]["included"], by["Salon"]["selection"]) == (3, 3, "all")
    # Green Power tap: excluded automatically, not counted as selectable.
    chambre = by["Chambre"]
    assert (chambre["total"], chambre["included"], chambre["eligible"], chambre["auto_excluded"]) == (2, 1, 1, 1)
    assert chambre["selection"] == "all"
    assert by[None]["total"] == 1

    set_flags(plan, _id(plan, "Salon 2"), excluded=True)
    assert _rooms(plan)["Salon"]["selection"] == "mixed"
    assert _rooms(plan)["Salon"]["included"] == 2
    set_flags(plan, _id(plan, "Salon 1"), excluded=True)
    set_flags(plan, _id(plan, "Dimmer salon"), excluded=True)
    assert _rooms(plan)["Salon"]["selection"] == "none"


def test_set_room_excludes_then_includes_whole_room_but_never_auto_exclusions() -> None:
    plan = _plan()
    changed = set_room(plan, "Chambre", included=False)
    assert [plan["items"][i]["name"] for i in changed] == ["Chambre 1"]
    assert _migrated(plan) == ["Dimmer salon", "Lone", "Salon 1", "Salon 2"]
    assert plan["items"][_id(plan, "Chambre 1")]["exclusion_reason"] == "user"

    set_room(plan, "Chambre", included=True)
    tap = plan["items"][_id(plan, "Tap chambre")]
    assert tap["excluded"] and tap["exclusion_reason"] == "green_power_unsupported"  # untouched
    assert "Chambre 1" in _migrated(plan)


def test_set_room_skips_started_devices() -> None:
    plan = _plan()
    started = plan["items"][_id(plan, "Salon 1")]
    transition(started, "backup_done")
    set_room(plan, "Salon", included=False)
    assert started["excluded"] is False and started["state"] == "backup_done"
    assert plan["items"][_id(plan, "Salon 2")]["excluded"] is True
    by = _rooms(plan)["Salon"]
    assert (by["locked"], by["eligible"]) == (1, 2)


def test_only_room_excludes_everything_else() -> None:
    plan = _plan()
    set_flags(plan, _id(plan, "Chambre 1"), excluded=True)
    other_started = plan["items"][_id(plan, "Lone")]
    transition(other_started, "backup_done")
    only_room(plan, "Chambre")
    assert _migrated(plan) == ["Chambre 1", "Lone"]  # Lone already started: left alone
    by = _rooms(plan)
    assert by["Salon"]["selection"] == "none" and by["Chambre"]["selection"] == "all"
    assert plan["items"][_id(plan, "Tap chambre")]["exclusion_reason"] == "green_power_unsupported"

    only_room(plan, "Salon")
    assert _migrated(plan) == ["Dimmer salon", "Lone", "Salon 1", "Salon 2"]

    with pytest.raises(PlanError, match="no device"):
        only_room(plan, None)  # its only device has started
    fresh = _plan()
    only_room(fresh, None)  # devices without a Hue room form their own group
    assert _migrated(fresh) == ["Lone"]


def test_only_room_counts_only_the_devices_left_to_migrate() -> None:
    """Bug 01/12/2026 (room "TV", one plug): the toast said 2 devices, because a device of another room
    already migrated (restored, never excluded) stayed in the execution order."""
    plan = _plan()
    done = plan["items"][_id(plan, "Salon 1")]
    for state in ("backup_done", "removing_from_hue", "waiting_pairing", "joined_zha", "configured", "restored"):
        transition(done, state)
    only_room(plan, "Chambre")
    assert _migrated(plan) == ["Chambre 1", "Salon 1"]  # the order keeps it (done list of the progress)
    assert [plan["items"][i]["name"] for i in to_migrate(plan)] == ["Chambre 1"]


def test_errors() -> None:
    plan = _plan()
    with pytest.raises(PlanError, match="unknown room"):
        set_room(plan, "Garage", included=True)
    with pytest.raises(PlanError, match="unknown room"):
        only_room(plan, "Garage")
    h = HueHome()
    h.light("L", "Salon")
    h.tap("T", "Entrée")
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    assert _rooms(plan)["Entrée"]["selection"] == "locked"
    with pytest.raises(PlanError, match="no device"):
        only_room(plan, "Entrée")
    with pytest.raises(PlanError, match="no device"):
        set_room(plan, "Entrée", included=True)


async def test_websocket_room_commands_persist(hass: HomeAssistant, home: Path, fake_bridge,  # noqa: F811
                                               hass_ws_client, hass_storage) -> None:
    ws = await hass_ws_client(hass)
    state = (await _cmd(ws, "plan/generate"))["result"]
    assert {r["room"] for r in state["rooms"]} >= {"Salon", "Chambre"}

    msg = await _cmd(ws, "plan/only_room", room="Chambre")
    assert msg["success"], msg
    state = msg["result"]
    items = _by_name(state["plan"])
    assert items["Lampe chambre"]["excluded"] is False
    assert items["Tap chambre"]["exclusion_reason"] == "green_power_unsupported"
    assert items["Plafond salon"]["exclusion_reason"] == "already_in_zha"
    assert all(state["plan"]["items"][i]["room"] == "Chambre" for i in state["execution_order"])
    await hass.async_block_till_done()
    saved = hass_storage["hue2zha"]["data"]["plan"]
    assert saved["items"][items["Lampe chambre"]["id"]]["excluded"] is False
    assert all(saved["items"][i]["room"] == "Chambre" for i in execution_order(saved))

    msg = await _cmd(ws, "plan/room", room="Chambre", included=False)
    assert msg["success"] and msg["result"]["execution_order"] == []
    msg = await _cmd(ws, "plan/room", room=None, included=True)
    assert msg["success"], msg
    msg = await _cmd(ws, "plan/room", room="Garage", included=True)
    assert not msg["success"] and msg["error"]["code"] == "plan_error"
