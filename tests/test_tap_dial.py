"""Hue tap dial switch (RDM002) rule → its Home Assistant automation.

A real bridge (2026-12-21) gives the tap dial's rule the "Tap Switch" script
(f306f634-acdb-4dd6-bdf5-48dd626d667e), whose configuration names the buttons `button1`..`button4` instead of
the `buttons` map of the "Hue Accessories" script; the dial is a `rotary` key. The shape is the real one, the
names and ids are made up."""

from __future__ import annotations

from custom_components.hue2zha.behaviors import button, converter_for
from custom_components.hue2zha.rules import generate, hue_leftovers

from .hue_factory import HueHome
from .test_rules_types import _branch, _ctx

TAP_SWITCH = "f306f634-acdb-4dd6-bdf5-48dd626d667e"


def _living_room():
    h = HueHome()
    a, b = h.light("A", "Salon"), h.light("B", "Salon")
    dial = h.tap_dial("Dial salon", "Salon")
    zone = h.zone("Appartement", [a, b])
    scenes = [h.scene(f"Scene {i}", "Salon", [(a, {"brightness": 10.0 * i, "mirek": 450}),
                                                (b, {"brightness": 10.0 * i, "mirek": 450})]) for i in range(1, 5)]
    where = h.where(zone)
    buttons = {cid: {"on_long_press": {"action": "all_off"},
                     "on_short_release": {"recall_single_extended": {"actions": [h.recall(sc)],
                                                                     "with_off": {"enabled": False}}},
                     "where": where}
               for cid, sc in enumerate(scenes, 1)}
    rotary = {"on_dim_off": {"action": "all_off"}, "on_dim_on": {"recall_single": [{"action": "last_on"}]},
              "where": where}
    rule = h.tap_switch("Dial salon", dial, buttons, rotary=rotary)
    return h, a, b, dial, rule


def test_tap_switch_rule_of_a_migrated_tap_dial_becomes_an_automation() -> None:
    h, a, b, dial, rule = _living_room()
    proposals = generate(h.resources, _ctx(h, [a, b], [a, b, dial], zha={dial["id"]: "zha-dial"}))
    p = next((p for p in proposals if p["behavior_id"] == rule["id"]), None)
    assert p is not None, "the tap dial's Tap Switch rule generated nothing"
    cfg = p["config"]
    trig = {t["id"]: (t["type"], t["subtype"]) for t in cfg["triggers"] if t.get("subtype", "").startswith("button")}
    assert all(t["device_id"] == "zha-dial" for t in cfg["triggers"])
    for cid in range(1, 5):
        assert trig[f"b{cid}_short"] == ("remote_button_short_press", f"button_{cid}")
        assert trig[f"b{cid}_hold"] == ("remote_button_long_press", f"button_{cid}")
        assert "scene.turn_on" in str(_branch(cfg, f"b{cid}_short"))
        assert "light.turn_off" in str(_branch(cfg, f"b{cid}_hold"))
    recalled = [_branch(cfg, f"b{cid}_short")[-1]["target"]["entity_id"] for cid in range(1, 5)]
    assert len(set(recalled)) == 4  # each button its own scene


def test_tap_switch_rule_is_not_listed_as_left_on_the_bridge() -> None:
    h, a, b, dial, _ = _living_room()
    left = hue_leftovers(h.resources, {a["id"], b["id"], dial["id"]})["behaviors"]
    assert [x["name"] for x in left] == []



def test_button_rule_shapes_are_recognized_and_nothing_else() -> None:
    def rule(cfg: dict) -> dict:
        return {"type": "behavior_instance", "script_id": "any", "configuration": cfg}

    assert button.recognizes(rule({"buttons": {}}))
    assert button.recognizes(rule({"button1": {}, "device": {}}))
    for cfg in ({"source": {}, "when": {}}, {"when": {}, "where": [], "fade_in_duration": {}}, {"what": [], "where": []},
                {"button": {}}, {"buttons_extra": {}}, {"buttonA": {}}, {"button²": {}}):
        assert not button.recognizes(rule(cfg)), cfg
    _, _, _, _, tap = _living_room()
    assert converter_for(tap).name == "button"

# --- the dial ----------------------------------------------------------------------------------------------
# Seen on a real RDM002 in ZHA (2026-12-21): turning the dial fires zha_event `step_with_on_off`
# (step_mode 0 = up, 1 = down, step_size growing with the speed), which the zha-quirks device triggers
# `remote_button_short_press` / `dim_up` and `dim_down` match; a rule on `dim_up` ran on the real dial.


def test_dial_of_a_migrated_tap_dial_dims_its_lights() -> None:
    h, a, b, dial, rule = _living_room()
    p = next(p for p in generate(h.resources, _ctx(h, [a, b], [a, b, dial], zha={dial["id"]: "zha-dial"}))
             if p["behavior_id"] == rule["id"])
    trig = {t["id"]: (t["type"], t["subtype"], t["device_id"]) for t in p["config"]["triggers"]}
    assert trig["rotary_up"] == ("remote_button_short_press", "dim_up", "zha-dial")
    assert trig["rotary_down"] == ("remote_button_short_press", "dim_down", "zha-dial")


def test_dial_left_on_the_bridge_is_reported_not_converted() -> None:
    h, a, b, dial, rule = _living_room()
    p = next(p for p in generate(h.resources, _ctx(h, [a, b], [a, b], hue={dial["id"]: "hue-dial"}))
             if p["behavior_id"] == rule["id"])
    assert not any(t["id"].startswith("rotary") for t in p["config"]["triggers"])
    assert "rotary_left_on_bridge" in p["notes"]


def test_a_rule_with_a_dial_queues_few_runs() -> None:
    """One run per dial step: on a real RDM002 a fast turn queued runs and the lights kept changing seconds after
    the dial stopped. A rule with a dial keeps at most 3 waiting; a rule without one keeps the default 20."""
    h, a, b, dial, rule = _living_room()
    ctx = _ctx(h, [a, b], [a, b, dial], zha={dial["id"]: "zha-dial"})
    p = next(p for p in generate(h.resources, ctx) if p["behavior_id"] == rule["id"])
    assert (p["config"]["mode"], p["config"]["max"], p["config"]["max_exceeded"]) == ("queued", 3, "silent")
    del rule["configuration"]["rotary"]
    p = next(p for p in generate(h.resources, ctx) if p["behavior_id"] == rule["id"])
    assert p["config"]["max"] == 20
