"""Plan generation, reordering and per-device state machine (pure, no Home Assistant)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import (
    LOW_BATTERY_THRESHOLD,
    InvalidTransition,
    PlanError,
    build_plan,
    execution_order,
    move,
    reorder,
    requires_low_battery_ack,
    set_flags,
    transition,
)

from .hue_factory import HueHome


def _bridge(home: HueHome, entry_id: str = "entry0", title: str = "Bridge 0", ha=None) -> dict:
    return {"entry_id": entry_id, "title": title, "norm": normalize(home.resources), "ha": ha or {}}


def _names(plan: dict, ids: list[str]) -> list[str]:
    return [plan["items"][i]["name"] for i in ids]


def test_minimal_home_routers_then_batteries() -> None:
    h = HueHome()
    h.dimmer("Dimmer", "Salon")
    h.light("B lamp", "Salon")
    h.light("A lamp", "Salon")
    plan = build_plan([_bridge(h)])

    assert _names(plan, plan["order"]) == ["A lamp", "B lamp", "Dimmer"]
    assert _names(plan, execution_order(plan)) == ["A lamp", "B lamp", "Dimmer"]
    lamp = plan["items"][plan["order"][0]]
    assert lamp["category"] == "light" and lamp["role"] == "router" and lamp["state"] == "pending"
    assert lamp["pairing"]["method"] == "hue_delete_resets"
    assert [s["code"] for s in lamp["steps"]][:4] == ["check_backup", "remove_from_hue", "pairing", "wait_join"]
    assert lamp["steps"][1]["params"]["bridge"] == "Bridge 0"
    dimmer = plan["items"][plan["order"][2]]
    assert dimmer["category"] == "dimmer" and dimmer["pairing"]["method"] == "reset_button_battery"
    assert not requires_low_battery_ack(plan)
    assert "Hue Bridge" not in _names(plan, plan["order"])  # the bridge itself is never migrated


def test_rooms_start_from_coordinator_then_most_routers_and_no_room_last() -> None:
    h = HueHome()
    h.light("Lone", None)
    h.motion("Hall sensor", "Hall")
    h.light("Hall lamp", "Hall")
    for i in range(3):
        h.light(f"Living {i}", "Living")
    h.plug("Office plug", "Office")
    h.light("Office lamp", "Office")
    plan = build_plan([_bridge(h)], coordinator_area="hall")

    assert plan["room_order"] == ["Hall", "Living", "Office", None]
    assert _names(plan, plan["order"]) == [
        "Hall lamp", "Hall sensor", "Living 0", "Living 1", "Living 2", "Office lamp", "Office plug", "Lone"]
    assert plan["items"][plan["order"][6]]["category"] == "plug"
    assert plan["items"][plan["order"][1]]["pairing"]["method"] == "reset_button_back"


def test_green_power_zha_low_battery_and_connectivity() -> None:
    h = HueHome()
    h.tap("Tap", "Bedroom")
    lamp = h.light("Bedroom lamp", "Bedroom")
    h.light("Flaky", "Bedroom", status="connectivity_issue")
    h.button("Weak button", "Bedroom", battery=3)
    h.button("Other brand", "Bedroom", manufacturer="ACME")
    norm_lamp_mac = next(d["mac"] for d in normalize(h.resources)["devices"] if d["id"] == lamp["id"])
    plan = build_plan([_bridge(h)], zha_macs={norm_lamp_mac})
    items = {i["name"]: i for i in plan["items"].values()}

    assert items["Tap"]["excluded"] and items["Tap"]["exclusion_reason"] == "green_power_unsupported"
    assert items["Tap"]["state"] == "skipped" and items["Tap"]["pairing"]["method"] == "not_supported"
    assert items["Bedroom lamp"]["excluded"] and items["Bedroom lamp"]["exclusion_reason"] == "already_in_zha"
    assert "connectivity_issue" in items["Flaky"]["warnings"]
    assert "low_battery" in items["Weak button"]["warnings"]
    assert items["Other brand"]["pairing"]["method"] == "manufacturer_reset"
    assert requires_low_battery_ack(plan)
    assert _names(plan, execution_order(plan)) == ["Flaky", "Other brand", "Weak button"]
    set_flags(plan, items["Weak button"]["id"], excluded=True)
    assert not requires_low_battery_ack(plan)


def test_multi_bridge_items_are_scoped_by_bridge() -> None:
    a, b = HueHome(bridge=0), HueHome(bridge=1)
    a.light("Lamp", "Kitchen")
    b.light("Lamp", "Kitchen")
    b.dimmer("Dimmer", "Kitchen")
    plan = build_plan([_bridge(a, "e0", "Upstairs"), _bridge(b, "e1", "Downstairs")])

    assert len(plan["order"]) == 3
    assert sorted({i.split(":")[0] for i in plan["order"]}) == ["e0", "e1"]
    bridges = sorted(i["steps"][1]["params"]["bridge"] for i in plan["items"].values())
    assert bridges == ["Downstairs", "Downstairs", "Upstairs"]
    assert len({i["mac"] for i in plan["items"].values()}) == 3


def test_reorder_move_keep_last_and_exclude() -> None:
    h = HueHome()
    for n in ("A", "B", "C", "D"):
        h.light(n, "Room")
    plan = build_plan([_bridge(h)])
    a, b, c, d = plan["order"]

    move(plan, c, -2)
    assert _names(plan, plan["order"]) == ["C", "A", "B", "D"]
    move(plan, c, -5)  # clamped
    assert plan["order"][0] == c
    reorder(plan, [d, c, b, a])
    assert _names(plan, plan["order"]) == ["D", "C", "B", "A"]
    with pytest.raises(PlanError):
        reorder(plan, [d, c, b])
    with pytest.raises(PlanError):
        reorder(plan, [d, c, b, b])

    set_flags(plan, d, keep_last=True)
    set_flags(plan, b, excluded=True)
    assert _names(plan, execution_order(plan)) == ["C", "A", "D"]
    assert plan["items"][b]["state"] == "skipped"
    set_flags(plan, b, excluded=False)
    assert plan["items"][b]["state"] == "pending"

    transition(plan["items"][c], "backup_done")
    with pytest.raises(PlanError):
        move(plan, c, 1)  # already started: its position is frozen
    with pytest.raises(PlanError):
        set_flags(plan, c, excluded=True)


def test_state_machine() -> None:
    h = HueHome()
    h.light("Lamp", "Room")
    plan = build_plan([_bridge(h)])
    item = plan["items"][plan["order"][0]]

    for state in ("backup_done", "removing_from_hue", "waiting_pairing", "joined_zha", "configured", "restored"):
        transition(item, state, now="t")
    assert [e["state"] for e in item["history"]] == [
        "backup_done", "removing_from_hue", "waiting_pairing", "joined_zha", "configured", "restored"]
    with pytest.raises(InvalidTransition):
        transition(item, "pending")

    other = build_plan([_bridge(h)])["items"][plan["order"][0]]
    with pytest.raises(InvalidTransition):
        transition(other, "joined_zha")
    transition(other, "backup_done")
    transition(other, "failed", error="boom")
    assert other["error"] == "boom"
    transition(other, "pending")
    assert other["error"] is None


def test_explanations_from_behaviors_scenes_and_ha() -> None:
    resources = json.loads((Path(__file__).parent / "fixtures" / "hue_v2_resources.json").read_text())
    norm = normalize(resources)
    lamp_mac = next(d["mac"] for d in norm["devices"] if d["name"] == "Plafond salon")
    ha = {lamp_mac: {"device_id": "dev1", "name": "Plafond salon", "area": "Salon",
                     "entity_ids": ["light.plafond_salon"], "automations": ["automation.soir"], "scripts": []}}
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": norm, "ha": ha}])
    items = {i["name"]: i for i in plan["items"].values()}

    steps = {s["code"]: s["params"] for s in items["Plafond salon"]["steps"]}
    assert steps["restore"] == {"name": "Plafond salon", "area": "Salon", "entity_ids": ["light.plafond_salon"]}
    assert "Lecture" in steps["recreate_scenes"]["scenes"]
    assert steps["review_automations"] == {"automations": ["automation.soir"], "scripts": []}

    dimmer = {s["code"]: s["params"] for s in items["Interrupteur salon"]["steps"]}
    assert len(dimmer["recreate_buttons"]["buttons"]) == 4
    assert dimmer["recreate_buttons"]["behavior"] == "Hue dimmer switch salon"
    assert "restore" not in dimmer and "no_ha_device" in items["Interrupteur salon"]["warnings"]

    motion = {s["code"]: s["params"] for s in items["Capteur couloir"]["steps"]}
    assert motion["recreate_motion"]["behaviors"] == ["Capteur couloir"]


def test_one_low_battery_threshold_of_5_percent_for_every_device_type() -> None:
    """t475u: a single 5 % threshold; the Hue battery_state only counts when the level is unknown."""
    h = HueHome()
    h.dimmer("Dimmer 2", "Kitchen", battery=2)
    h.motion("Motion 4", "Kitchen", battery=4)
    h.button("Button 5", "Kitchen", battery=5)
    h.dimmer("Dimmer 10", "Kitchen", battery=10)
    hue_low = h.motion("Motion 12 said low", "Kitchen", battery=12)
    no_level = h.button("Button no level", "Kitchen", battery=50)
    h.svc(hue_low, "device_power")[0]["power_state"]["battery_state"] = "low"
    power = h.svc(no_level, "device_power")[0]["power_state"]
    del power["battery_level"]
    power["battery_state"] = "critical"
    plan = build_plan([_bridge(h)], zha_macs=set())
    low = {i["name"] for i in plan["items"].values() if "low_battery" in i["warnings"]}
    assert LOW_BATTERY_THRESHOLD == 5
    assert low == {"Dimmer 2", "Motion 4", "Button no level"}
