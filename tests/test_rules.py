"""Hue behaviors (button and motion rules) → Home Assistant automations, as faithful as possible.

Generated when the behavior involves a migrated device: its source (button / sensor now in ZHA) or its
targets (lights now in ZHA, the source staying on the Hue bridge)."""

from __future__ import annotations

from custom_components.hue2zha.rules import generate, owned_by

from .hue_factory import HueHome


def _home():
    h = HueHome()
    a = h.light("Lamp A", "Séjour")
    b = h.light("Lamp B", "Séjour")
    k = h.light("Kitchen", "Cuisine")
    btn = h.button("Button", "Séjour")
    tap = h.tap("Tap", "Séjour")
    day_s = h.scene("Day", "Séjour", [(a, {"brightness": 100.0, "mirek": 250}), (b, {"brightness": 50.0, "mirek": 250})])
    day_k = h.scene("Day", "Cuisine", [(k, {"brightness": 80.0, "xy": (0.3, 0.3)})])
    night_s = h.scene("Night", "Séjour", [(a, {"brightness": 10.0, "mirek": 454}), (b, {"on": False})])
    night_k = h.scene("Night", "Cuisine", [(k, {"on": False})])
    smart = h.button_behavior("Smart button", btn, [h.room("Séjour"), h.room("Cuisine")],
                              slots=[(7, 0, [day_s, day_k]), (22, 0, [night_s, night_k])])
    tap_b = h.button_behavior("Tap rule", tap, [h.room("Séjour"), h.room("Cuisine")], slots=[(0, 0, [day_s, day_k])],
                              with_off=False, repeat=None, control_id=1)
    return h, {"a": a, "b": b, "k": k, "btn": btn, "tap": tap, "smart": smart, "tap_b": tap_b}


def _ctx(h, d, migrated):
    light = lambda dev: h.svc(dev, "light")[0]["id"]
    return {
        "light_entities": {light(d["a"]): "light.lamp_a", light(d["b"]): "light.lamp_b", light(d["k"]): "light.kitchen"},
        "migrated": {d[x]["id"] for x in migrated},
        "zha_device_ids": {d["btn"]["id"]: "zha-dev-button"},
        "hue_device_ids": {d["tap"]["id"]: "hue-dev-tap", d["btn"]["id"]: "hue-dev-button"},
        "sensor_entities": {},
    }


def _calls(seq, service):
    out = []
    for step in seq:
        if isinstance(step, dict):
            if step.get("action") == service:
                out.append(step)
            for v in step.values():
                if isinstance(v, list):
                    out += _calls(v, service)
                elif isinstance(v, dict):
                    out += _calls([v], service)
    return out


def test_nothing_when_no_migrated_device_is_involved() -> None:
    h, d = _home()
    assert generate(h.resources, _ctx(h, d, [])) == []


def _branch(cfg, tid):
    return next(br["sequence"] for br in cfg["actions"][0]["choose"] if br["conditions"][0].get("id") == tid)


def test_migrated_button_toggles_cycles_time_slots_and_dims_like_hue() -> None:
    """Reference validated on the real button (Thomas, 01/12/2026): first short press toggles (all off ->
    scene of the current slot, else off); short presses within a window cycle through the slots; long
    press dims, first down, alternating at each release."""
    h, d = _home()
    props = generate(h.resources, _ctx(h, d, ["a", "b", "btn"]))
    p = next(p for p in props if p["behavior"] == "Smart button")
    cfg = p["config"]
    assert cfg["id"] == p["id"] == f"hue2zha_{d['smart']['id']}" and cfg["alias"].endswith("Smart button")
    triggers = {t["id"]: t for t in cfg["triggers"]}  # ZHA device triggers (quirk PhilipsROM001)
    assert {k: t["type"] for k, t in triggers.items()} == {
        "b1_short": "remote_button_short_press", "b1_hold": "remote_button_long_press", "b1_release": "remote_button_long_release",
        # 0.9.1: two releases within 300 ms reach ZHA as one double press and no short press (zha-quirks)
        "b1_double": "remote_button_double_press"}
    assert all(t["trigger"] == "device" and t["domain"] == "zha" and t["subtype"] == "turn_on"
               and t["device_id"] == "zha-dev-button" for t in triggers.values())
    assert cfg["mode"] == "queued"
    # one Home Assistant scene per time slot, merging the Hue scenes of every target room, light by light
    scenes = {sc["id"]: sc for sc in p["scenes"]}
    assert set(scenes) == {"hue2zha_sejour_cuisine_day", "hue2zha_sejour_cuisine_night"}
    day = scenes["hue2zha_sejour_cuisine_day"]
    assert day["name"] == "hue2zha – Séjour+Cuisine Day"
    assert day["entities"]["light.lamp_a"] == {"state": "on", "brightness": 254, "color_mode": "color_temp", "color_temp_kelvin": 4000}
    assert day["entities"]["light.kitchen"]["color_mode"] == "xy"
    assert day["entities"]["light.lamp_b"]["brightness"] == 127
    assert day["entities"]["light.kitchen"]["xy_color"] == [0.3, 0.3]
    assert scenes["hue2zha_sejour_cuisine_night"]["entities"]["light.lamp_b"] == {"state": "off"}
    short = _branch(cfg, "b1_short")
    variables = short[0]["variables"]
    assert variables["scenes"] == ["scene.hue2zha_sejour_cuisine_day", "scene.hue2zha_sejour_cuisine_night"]
    assert set(variables["lights"]) == {"light.lamp_a", "light.lamp_b", "light.kitchen"}
    assert "0 if 420 <= m < 1320 else 1" in variables["slot"]
    text = str(cfg)
    assert "| float(-1) | int(-1)" in text and "| int(0) +" not in text  # '4.0' | int(0) gives 0 in HA
    helpers = {hp["entity_id"]: hp for hp in p["helpers"]}
    # index and cycle window shared by every remote of these lights; the rest per remote
    assert set(helpers) == {"input_number.hue2zha_sejour_cuisine_index_scene", "input_number.hue2zha_sejour_cuisine_fenetre_cycle",
                            "input_datetime.hue2zha_button_dernier_appui_court", "input_number.hue2zha_button_fenetre_variation",
                            "input_datetime.hue2zha_button_dernier_appui_long", "input_boolean.hue2zha_button_variation_montante"}
    assert helpers["input_number.hue2zha_sejour_cuisine_fenetre_cycle"]["value"] == 2  # validated: 2 s
    assert helpers["input_number.hue2zha_button_fenetre_variation"]["value"] == 10
    assert "initial" not in helpers["input_boolean.hue2zha_button_variation_montante"]["config"]
    # toggle: lights on outside the window -> everything off (the kitchen too: the button left the bridge)
    offs = _calls(short, "light.turn_off")
    assert offs and offs[0]["target"]["entity_id"] == "{{ lights }}"
    assert "input_boolean.turn_off" in str(short)  # a short press resets the dimming direction (down first)
    hold, release = _branch(cfg, "b1_hold"), _branch(cfg, "b1_release")
    assert "brightness_step_pct" in str(hold) and "[3, (state_attr(repeat.item, 'brightness') | int(0)) - 38] | max" in str(hold)
    assert "input_boolean.toggle" in str(release)
    assert "dim_alternate_approx" not in p["notes"]
    assert set(p["devices"]) >= {d["btn"]["id"], d["a"]["id"], d["b"]["id"]}


def test_brightness_zero_is_the_lamp_floor_never_1() -> None:
    h, d = _home()
    h.svc(d["a"], "light")[0].setdefault("dimming", {})["min_dim_level"] = 5.0
    h.svc(d["b"], "light")[0].setdefault("dimming", {})["min_dim_level"] = 0.04
    low = h.scene("Veilleuse", "Séjour", [(d["a"], {"brightness": 0.0, "mirek": 454}), (d["b"], {"brightness": 0.2, "mirek": 454})])
    h.button_behavior("Low", d["btn"], [h.room("Séjour")], slots=[(0, 0, [low])], with_off=False, repeat=None)
    p = next(p for p in generate(h.resources, _ctx(h, d, ["a", "b", "btn"])) if p["behavior"] == "Low")
    ents = p["scenes"][0]["entities"]
    assert ents["light.lamp_a"]["brightness"] == 13 and ents["light.lamp_b"]["brightness"] == 3


def test_button_left_on_hue_only_drives_the_migrated_lights() -> None:
    h, d = _home()
    props = generate(h.resources, _ctx(h, d, ["a", "b"]))
    p = next(p for p in props if p["behavior"] == "Tap rule")
    trig = p["config"]["triggers"][0]
    assert trig["event_type"] == "hue_event" and trig["event_data"] == {
        "device_id": "hue-dev-tap", "type": "short_release", "subtype": 1}
    # the bridge still handles the kitchen: the scene keeps the migrated lights only
    assert [sc["entities"].keys() for sc in p["scenes"]] == [{"light.lamp_a": 0, "light.lamp_b": 0}.keys()]
    assert p["scenes"][0]["id"] == "hue2zha_sejour_day_zha"
    assert p["helpers"] == []
    assert p["source_on_hue"] is True


def test_owned_by_the_source_or_the_last_migrated_target() -> None:
    h, d = _home()
    props = generate(h.resources, _ctx(h, d, ["a", "b", "btn"]))
    smart = [p for p in props if p["behavior"] == "Smart button"]
    assert owned_by(smart, d["btn"]["id"], remaining=set()) == smart
    tap = [p for p in props if p["behavior"] == "Tap rule"]
    assert owned_by(tap, d["a"]["id"], remaining={d["b"]["id"]}) == []  # Lamp B still to migrate
    assert owned_by(tap, d["b"]["id"], remaining=set()) == tap


def test_motion_rule_with_timeout_and_darkness() -> None:
    h = HueHome()
    lamp = h.light("Hall lamp", "Hall")
    sensor = h.motion("Sensor", "Hall")
    sc = h.scene("Bright", "Hall", [(lamp, {"brightness": 70.0, "mirek": 300})])
    b = h.motion_behavior("Hall rule", sensor, [h.room("Hall")], slots=[(8, 0, sc, 3)], dark_threshold=10001)
    ctx = {"light_entities": {h.svc(lamp, "light")[0]["id"]: "light.hall_lamp"}, "migrated": {sensor["id"], lamp["id"]},
           "zha_device_ids": {}, "hue_device_ids": {},
           "sensor_entities": {sensor["id"]: {"motion": "binary_sensor.sensor_occupancy",
                                              "illuminance": "sensor.sensor_illuminance"}}}
    p = generate(h.resources, ctx)[0]
    cfg = p["config"]
    assert p["id"] == f"hue2zha_{b['id']}"
    on = next(t for t in cfg["triggers"] if t.get("to") == "on")
    off = next(t for t in cfg["triggers"] if t.get("to") == "off")
    assert on["entity_id"] == off["entity_id"] == "binary_sensor.sensor_occupancy"
    assert off["for"] == {"minutes": 3}
    dark = [c for c in str(cfg).split("numeric_state")[1:]]
    assert dark and "sensor.sensor_illuminance" in str(cfg)
    assert _calls(cfg["actions"], "light.turn_off")[0]["target"]["entity_id"] == ["light.hall_lamp"]


def test_hue_leftovers_empty_rooms_and_orphan_scenes() -> None:
    from custom_components.hue2zha.rules import hue_leftovers

    h, d = _home()
    out = hue_leftovers(h.resources, {d["a"]["id"], d["b"]["id"]})
    assert {"type": "room", "name": "Séjour"} in out["empty_groups"]
    assert {"name": "Day", "group": "Séjour"} in out["orphan_scenes"]
    assert not any(g["name"] == "Cuisine" for g in out["empty_groups"])
