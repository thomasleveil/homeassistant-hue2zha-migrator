"""Behaviours kept by the modular refactoring that are defects a user can hit.

Each test asserts the correct behaviour and is a strict xfail: it flips (and fails the suite) the day the
defect is fixed, so the marker is removed with the fix.
"""

from __future__ import annotations

import pytest

from custom_components.hue2zha import plan as plan_mod
from custom_components.hue2zha import rules
from custom_components.hue2zha.plan import PlanError
from custom_components.hue2zha.runner import current_item

from .hue_factory import HueHome


def _helper_ids(p: dict) -> set[str]:
    return {h["entity_id"] for h in p.get("helpers") or []}


@pytest.mark.xfail(strict=True, reason="manager.edit only refuses edits while 'running': including a skipped "
                   "device placed before a device in 'configured' (review pending, or after a restart) makes it "
                   "the current device, and the review then applies to the wrong item")
def test_including_a_device_ahead_of_a_configured_one_keeps_the_configured_one_current() -> None:
    items = {}
    for name, state in (("a", "skipped"), ("b", "configured"), ("c", "pending")):
        items[f"b1:{name}"] = {"id": f"b1:{name}", "bridge": "b1", "hue_device_id": f"h-{name}", "name": name,
                               "state": state, "excluded": False, "keep_last": False, "error": None,
                               "history": [], "warnings": [], "room": None, "mac": None, "ha": None,
                               "exclusion_reason": None}
    plan = {"version": 1, "created_at": "2026-01-01T00:00:00+00:00", "backup_id": None,
            "acks": {"low_battery": True}, "room_order": [None], "order": list(items), "items": items}
    assert current_item(plan) == "b1:b"
    try:
        plan_mod.set_flags(plan, "b1:a", excluded=False)  # "include" a device skipped earlier in the run
    except PlanError:
        pass  # refusing the edit is a correct answer too
    assert current_item(plan) == "b1:b"
    migrated, remaining = plan_mod.split_migrated(plan, ["b1:a"])
    assert not (migrated & remaining)


@pytest.mark.xfail(strict=True, reason="remote helpers are named after the Hue device name only: two remotes "
                   "called the same share their press timestamps, dimming direction and window")
def test_same_named_remotes_do_not_share_helpers() -> None:
    h = HueHome()
    ctx: dict = {"light_entities": {}, "migrated": set()}
    for i, room in enumerate(("Chambre", "Salon")):
        light = h.light(f"L{i}", room)
        btn = h.button("Bouton", room)
        a = h.scene(f"A{i}", room, [(light, {"brightness": 80.0})])
        b = h.scene(f"B{i}", room, [(light, {"brightness": 30.0})])
        h.button_behavior(f"Bouton {room}", btn, [h.room(room)], slots=[(7, 0, [a]), (20, 0, [b])])
        ctx["light_entities"][h.svc(light, "light")[0]["id"]] = f"light.l{i}"
        ctx["migrated"] |= {light["id"], btn["id"]}
    p1, p2 = rules.generate(h.resources, ctx)
    assert _helper_ids(p1) and _helper_ids(p2)
    assert not _helper_ids(p1) & _helper_ids(p2), sorted(_helper_ids(p1) & _helper_ids(p2))
