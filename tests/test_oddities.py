"""Defects a user can hit, found while the modular refactoring was checked against 0.8.0.

Each test asserts the correct behaviour. A defect not fixed yet is a strict xfail: it flips (and fails the
suite) the day the defect is fixed, so the marker is removed with the fix. Fixed in 0.9.1: a device put
ahead of one in progress, same-named remotes sharing their helpers, the double press of every Philips remote.
Fixed in 0.9.2: the icon of the RDM004 wall switch module.
"""

from __future__ import annotations

import copy
import json

import pytest

from custom_components.hue2zha import plan as plan_mod
from custom_components.hue2zha import rules
from custom_components.hue2zha.icons import icon_for
from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import PlanError, build_plan
from custom_components.hue2zha.runner import current_item

from .hue_factory import HueHome


def _helper_ids(p: dict) -> set[str]:
    return {h["entity_id"] for h in p.get("helpers") or []}


def _plan(*states: tuple[str, str], rooms: dict[str, str] | None = None) -> dict:
    items = {}
    for name, state in states:
        items[f"b1:{name}"] = {"id": f"b1:{name}", "bridge": "b1", "hue_device_id": f"h-{name}", "name": name,
                               "state": state, "excluded": False, "keep_last": False, "error": None,
                               "history": [], "warnings": [], "room": (rooms or {}).get(name), "mac": None,
                               "ha": None, "exclusion_reason": None}
    return {"version": 1, "created_at": "2026-01-01T00:00:00+00:00", "backup_id": None,
            "acks": {"low_battery": True}, "room_order": [None], "order": list(items), "items": items}


@pytest.mark.parametrize("started", ["backup_done", "waiting_pairing", "joined_zha", "configured", "failed"])
def test_including_a_device_ahead_of_one_in_progress_is_refused(started: str) -> None:
    """Including a device skipped earlier made it the current one: the review of the device in "configured"
    (pending, or found again after a restart) was then applied to the wrong item."""
    plan = _plan(("a", "skipped"), ("b", started), ("c", "pending"))
    before = copy.deepcopy(plan)
    assert current_item(plan) == "b1:b"
    with pytest.raises(PlanError, match="b"):
        plan_mod.set_flags(plan, "b1:a", excluded=False)  # "include" a device skipped earlier in the run
    assert plan == before  # refused whole: nothing changed
    assert current_item(plan) == "b1:b"
    migrated, remaining = plan_mod.split_migrated(plan, [current_item(plan)])
    assert not (migrated & remaining)


def test_a_room_edit_putting_a_device_ahead_of_one_in_progress_changes_nothing() -> None:
    """The room boxes go through the same edit: refused whole, not applied to half of the room."""
    plan = _plan(("a", "skipped"), ("b", "configured"), ("c", "skipped"), ("d", "pending"),
                 rooms={"a": "Salon", "b": "Salon", "c": "Salon", "d": "Salon"})
    before = copy.deepcopy(plan)
    for edit in (lambda: plan_mod.set_room(plan, "Salon", included=True), lambda: plan_mod.only_room(plan, "Salon")):
        with pytest.raises(PlanError):
            edit()
        assert plan == before


def test_keep_last_cannot_bring_a_device_ahead_of_one_in_progress() -> None:
    plan = _plan(("a", "pending"), ("b", "configured"))
    plan["items"]["b1:a"]["keep_last"] = True  # a waits at the end of the queue, b is the current device
    before = copy.deepcopy(plan)
    assert current_item(plan) == "b1:b"
    with pytest.raises(PlanError):
        plan_mod.set_flags(plan, "b1:a", keep_last=False)
    assert plan == before


def test_edits_behind_the_device_in_progress_stay_allowed() -> None:
    """Control: the queue after the current device is still the user's to change."""
    plan = _plan(("a", "restored"), ("b", "configured"), ("c", "skipped"), ("d", "pending"), ("e", "pending"))
    plan_mod.set_flags(plan, "b1:c", excluded=False)  # include a device skipped, placed after the current one
    plan_mod.set_flags(plan, "b1:d", excluded=True)
    plan_mod.set_flags(plan, "b1:e", keep_last=True)
    plan_mod.move(plan, "b1:e", -1)
    assert current_item(plan) == "b1:b"
    assert plan["items"]["b1:c"]["state"] == "pending" and plan["items"]["b1:d"]["state"] == "skipped"
    assert plan_mod.execution_order(plan) == ["b1:a", "b1:b", "b1:c", "b1:e"]


def test_nothing_in_progress_means_no_restriction() -> None:
    """Control: before a run, and between two devices, any device may be included."""
    plan = _plan(("a", "skipped"), ("b", "restored"), ("c", "pending"))
    plan_mod.set_flags(plan, "b1:a", excluded=False)
    assert current_item(plan) == "b1:a"


def _two_remotes(names: tuple[str, str]) -> tuple[dict, dict]:
    h = HueHome()
    ctx: dict = {"light_entities": {}, "migrated": set()}
    for i, room in enumerate(("Chambre", "Salon")):
        light = h.light(f"L{i}", room)
        btn = h.button(names[i], room)
        a = h.scene(f"A{i}", room, [(light, {"brightness": 80.0})])
        b = h.scene(f"B{i}", room, [(light, {"brightness": 30.0})])
        h.button_behavior(f"Bouton {room}", btn, [h.room(room)], slots=[(7, 0, [a]), (20, 0, [b])])
        ctx["light_entities"][h.svc(light, "light")[0]["id"]] = f"light.l{i}"
        ctx["migrated"] |= {light["id"], btn["id"]}
    p1, p2 = rules.generate(h.resources, ctx)
    return p1, p2


@pytest.mark.parametrize("names", [("Bouton", "Bouton"), ("Bouton", "bouton"), ("Télécommande", "Telecommande")])
def test_same_named_remotes_do_not_share_helpers(names: tuple[str, str]) -> None:
    """Helpers were named after the Hue device name only: two remotes whose names give the same entity id
    shared their press timestamps (a press on one advanced the other's scene cycle)."""
    p1, p2 = _two_remotes(names)
    assert _helper_ids(p1) and _helper_ids(p2)
    assert not _helper_ids(p1) & _helper_ids(p2), sorted(_helper_ids(p1) & _helper_ids(p2))


def test_the_helpers_of_same_named_remotes_do_not_depend_on_the_migration_progress() -> None:
    """The automations are generated again at each device: the helpers of a remote keep their ids whether
    its namesake is migrated yet or not, and the scene index of the room stays shared by both."""
    h = HueHome()
    light, btn, twin = h.light("L", "Salon"), h.button("Bouton", "Salon"), h.button("Bouton", "Salon")
    a = h.scene("A", "Salon", [(light, {"brightness": 80.0})])
    b = h.scene("B", "Salon", [(light, {"brightness": 30.0})])
    for dev in (btn, twin):
        h.button_behavior("Bouton Salon", dev, [h.room("Salon")], slots=[(7, 0, [a]), (20, 0, [b])])
    entities = {h.svc(light, "light")[0]["id"]: "light.l"}
    first, _ = rules.generate(h.resources, {"light_entities": entities, "migrated": {light["id"], btn["id"]}})
    p1, p2 = rules.generate(h.resources, {"light_entities": entities, "migrated": {light["id"], btn["id"], twin["id"]}})
    assert _helper_ids(first) == _helper_ids(p1)
    shared = _helper_ids(p1) & _helper_ids(p2)
    assert shared and all("salon" in e and "bouton" not in e for e in shared), shared  # the room's helpers only
    assert _helper_ids(p1) - shared and _helper_ids(p2) - shared  # and each remote has its own


def test_remotes_with_their_own_name_keep_plain_helper_names() -> None:
    """Control: nothing is added to the name of a remote that is alone to bear it (ids of 0.9.0 unchanged)."""
    p1, p2 = _two_remotes(("Bouton lit", "Bouton canapé"))
    assert "input_datetime.hue2zha_bouton_lit_dernier_appui_court" in _helper_ids(p1)
    assert "input_datetime.hue2zha_bouton_canape_dernier_appui_court" in _helper_ids(p2)


def test_smart_button_scene_cycle_listens_to_the_double_press() -> None:
    """zha-quirks' PhilipsRemoteCluster (every Philips remote, ROM001 included) turns two releases within
    300 ms into one remote_button_double_press and no short press: only the dimmer switch declared it, so a
    quick double press on a smart button did nothing."""
    h = HueHome()
    light = h.light("L", "Salon")
    btn = h.button("Bouton", "Salon")
    a = h.scene("A", "Salon", [(light, {"brightness": 80.0})])
    b = h.scene("B", "Salon", [(light, {"brightness": 30.0})])
    h.accessory("Bouton", btn, {1: {"on_short_release": {"time_based_extended": {
        "slots": h.slots((7, 0, [a]), (20, 0, [b])), "with_off": {"enabled": False}}}, "where": h.where(h.room("Salon"))}})
    ctx = {"light_entities": {h.svc(light, "light")[0]["id"]: "light.l"}, "migrated": {light["id"], btn["id"]}}
    (p,) = rules.generate(h.resources, ctx)
    text = json.dumps(p["config"])
    assert "remote_button_short_press" in text  # the converter ran on the ZHA side
    assert "remote_button_double_press" in text


def test_rdm004_shows_the_wall_switch_module_icon() -> None:
    """RDM004 is a revision of the wall switch module (same zha-quirks class as RDM001): it took the smart
    button's icon through the RDM prefix."""
    assert icon_for("RDM004", "unknown_archetype", "button") == icon_for("RDM001", "unknown_archetype", "button")


@pytest.mark.xfail(strict=True, reason="ZHA supports Green Power since Home Assistant 2026.11.0 and the installed "
                   "zha-quirks ships a Hue Tap quirk (philips/hue_tap.py); the plan still excludes the Hue Tap as "
                   "'Green Power: not supported by ZHA'")
def test_hue_tap_is_not_excluded_as_unsupported_by_zha() -> None:
    h = HueHome()
    tap = h.tap("Tap", "Salon")
    plan = build_plan([{"entry_id": "b1", "title": "Bridge", "norm": normalize(h.resources), "ha": {}}])
    item = plan["items"][f"b1:{tap['id']}"]
    assert item["exclusion_reason"] != "green_power_unsupported"
    assert item["pairing"]["method"] != "not_supported"
