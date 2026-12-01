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


def test_migrated_button_controls_every_target_with_time_slots_off_and_dimming() -> None:
    h, d = _home()
    props = generate(h.resources, _ctx(h, d, ["a", "b", "btn"]))
    p = next(p for p in props if p["behavior"] == "Smart button")
    cfg = p["config"]
    assert cfg["id"] == p["id"] == f"hue2zha_{d['smart']['id']}" and cfg["alias"].endswith("Smart button")
    triggers = {t["type"]: t for t in cfg["triggers"]}  # ZHA device triggers (quirk PhilipsROM001)
    assert set(triggers) == {"remote_button_short_release", "remote_button_long_press"}
    assert all(t["trigger"] == "device" and t["domain"] == "zha" and t["subtype"] == "turn_on"
               and t["device_id"] == "zha-dev-button" for t in triggers.values())
    assert cfg["mode"] == "queued"
    # with_off: lights on -> all off (every target, the kitchen too: the button is no longer on the bridge)
    offs = _calls(cfg["actions"], "light.turn_off")
    assert any(set(o["target"]["entity_id"]) == {"light.lamp_a", "light.lamp_b", "light.kitchen"} for o in offs)
    # time slots recall Home Assistant scenes generated from the Hue scenes, light by light
    scenes = {sc["name"]: sc for sc in p["scenes"]}
    assert set(scenes) == {"Séjour Day", "Cuisine Day", "Séjour Night", "Cuisine Night"}
    assert scenes["Séjour Day"]["entities"]["light.lamp_a"] == {"state": "on", "brightness": 254, "color_temp_kelvin": 4000}
    assert scenes["Séjour Day"]["entities"]["light.lamp_b"]["brightness"] == 127
    assert scenes["Cuisine Day"]["entities"]["light.kitchen"]["xy_color"] == [0.3, 0.3]
    assert scenes["Séjour Night"]["entities"]["light.lamp_b"] == {"state": "off"}
    recalls = {c["target"]["entity_id"] for c in _calls(cfg["actions"], "scene.turn_on")}
    assert recalls == {"scene.sejour_day", "scene.cuisine_day", "scene.sejour_night", "scene.cuisine_night"}
    times = [c for c in str(cfg["actions"]).split("'after': ")[1:]]
    assert len(times) >= 2  # one branch per time slot
    assert "dim_alternate_approx" in p["notes"]
    assert set(p["devices"]) >= {d["btn"]["id"], d["a"]["id"], d["b"]["id"]}


def test_button_left_on_hue_only_drives_the_migrated_lights() -> None:
    h, d = _home()
    props = generate(h.resources, _ctx(h, d, ["a", "b"]))
    p = next(p for p in props if p["behavior"] == "Tap rule")
    trig = p["config"]["triggers"][0]
    assert trig["event_type"] == "hue_event" and trig["event_data"] == {
        "device_id": "hue-dev-tap", "type": "short_release", "subtype": 1}
    # the bridge still handles the kitchen: the scene keeps the migrated lights only
    assert [sc["entities"].keys() for sc in p["scenes"]] == [{"light.lamp_a": 0, "light.lamp_b": 0}.keys()]
    assert p["scenes"][0]["name"] == "Séjour Day"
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
