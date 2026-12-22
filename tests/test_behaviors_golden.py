"""Characterization of the behavior generator: the full `generate()` and `hue_leftovers()` output for every
home the rules tests build, dumped as JSON into tests/golden/behaviors.json and compared byte for byte.

Written on the untouched generator (0.8.0) before the rules were split into `behaviors/`: it proves the
split changed nothing. Key order is kept (not sorted) because it is part of the output: it reaches
automations.yaml. The homes are copied here, not imported from the other test modules, so that editing those
tests never moves the reference silently.

When a change of the generated rules is intended, regenerate the file and review its diff:
    uv run python -m tests.test_behaviors_golden

Regenerated once since, on purpose (0.9.1): the four scene-cycle rules of a smart button in ZHA gained their
double-press trigger and branch; without them each automation is the 0.8.0 one byte for byte, helpers and
scenes included. And once more (after 0.9.3): helper labels in English ("fenetre cycle" -> "cycle window"...), each
renamed helper with its old `legacy_entity_id`; translated back and with the YAML text unwrapped, the file is
the previous one.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from custom_components.hue2zha.rules import generate, hue_leftovers

from .hue_factory import HueHome

GOLDEN = Path(__file__).parent / "golden" / "behaviors.json"
FIXTURE = Path(__file__).parent / "fixtures" / "hue_v2_resources.json"
BUTTON, MOTION = "67d9395b-4403-42cc-b5f0-740b699d67c6", "bba79770-19f1-11ec-9621-0242ac130002"
WAKE_UP, LEAVING_HOME = "ff8957e3-2eb9-4699-a0c8-ad2cb3ede704", "0194752a-2d53-4f92-8209-dfdc52745af3"
TBE = "time_based_extended"


# --- contexts -------------------------------------------------------------------------------------------

def _light(h: HueHome, dev: dict) -> str:
    return h.svc(dev, "light")[0]["id"]


def _ctx(h: HueHome, devs: list[dict], migrated: list[dict], *, zha=None, hue=None, sensors=None) -> dict:
    """The context of tests/test_rules_types.py: light.<name> for every listed lamp."""
    return {"light_entities": {_light(h, d): f"light.{d['metadata']['name'].lower().replace(' ', '_')}" for d in devs},
            "migrated": {d["id"] for d in migrated}, "zha_device_ids": zha or {}, "hue_device_ids": hue or {},
            "sensor_entities": sensors or {}}


def _devices(resources: list[dict]) -> list[str]:
    return [r["id"] for r in resources if r.get("type") == "device"]


def _bare(resources: list[dict]) -> dict:
    """Every device migrated, nothing known of Home Assistant: placeholders and *_unknown notes."""
    return {"migrated": set(_devices(resources))}


Case = tuple[list[dict], dict[str, dict]]


# --- homes of tests/test_rules.py -----------------------------------------------------------------------

def _rules_home() -> tuple[HueHome, dict]:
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
    h.button_behavior("Smart button", btn, [h.room("Séjour"), h.room("Cuisine")],
                      slots=[(7, 0, [day_s, day_k]), (22, 0, [night_s, night_k])])
    h.button_behavior("Tap rule", tap, [h.room("Séjour"), h.room("Cuisine")], slots=[(0, 0, [day_s, day_k])],
                      with_off=False, repeat=None, control_id=1)
    return h, {"a": a, "b": b, "k": k, "btn": btn, "tap": tap}


def _rules_ctx(h: HueHome, d: dict, migrated: list[str]) -> dict:
    return {"light_entities": {_light(h, d["a"]): "light.lamp_a", _light(h, d["b"]): "light.lamp_b",
                               _light(h, d["k"]): "light.kitchen"},
            "migrated": {d[x]["id"] for x in migrated},
            "zha_device_ids": {d["btn"]["id"]: "zha-dev-button"},
            "hue_device_ids": {d["tap"]["id"]: "hue-dev-tap", d["btn"]["id"]: "hue-dev-button"},
            "sensor_entities": {}}


def rules_button_and_tap() -> Case:
    h, d = _rules_home()
    return h.resources, {"none": _rules_ctx(h, d, []), "button_and_lamps": _rules_ctx(h, d, ["a", "b", "btn"]),
                         "lamps_only": _rules_ctx(h, d, ["a", "b"]), "everything": _rules_ctx(h, d, list(d))}


def rules_lamp_floor() -> Case:
    h, d = _rules_home()
    h.svc(d["a"], "light")[0].setdefault("dimming", {})["min_dim_level"] = 5.0
    h.svc(d["b"], "light")[0].setdefault("dimming", {})["min_dim_level"] = 0.04
    low = h.scene("Veilleuse", "Séjour", [(d["a"], {"brightness": 0.0, "mirek": 454}),
                                          (d["b"], {"brightness": 0.2, "mirek": 454})])
    h.button_behavior("Low", d["btn"], [h.room("Séjour")], slots=[(0, 0, [low])], with_off=False, repeat=None)
    return h.resources, {"button_and_lamps": _rules_ctx(h, d, ["a", "b", "btn"])}


def rules_hall_motion() -> Case:
    h = HueHome()
    lamp = h.light("Hall lamp", "Hall")
    sensor = h.motion("Sensor", "Hall")
    sc = h.scene("Bright", "Hall", [(lamp, {"brightness": 70.0, "mirek": 300})])
    h.motion_behavior("Hall rule", sensor, [h.room("Hall")], slots=[(8, 0, sc, 3)], dark_threshold=10001)
    ctx = {"light_entities": {_light(h, lamp): "light.hall_lamp"}, "migrated": {sensor["id"], lamp["id"]},
           "zha_device_ids": {}, "hue_device_ids": {},
           "sensor_entities": {sensor["id"]: {"motion": "binary_sensor.sensor_occupancy",
                                              "illuminance": "sensor.sensor_illuminance"}}}
    return h.resources, {"sensor_and_lamp": ctx, "lamp_only": ctx | {"migrated": {lamp["id"]}}}


# --- homes of tests/test_rules_types.py -----------------------------------------------------------------

ON, UP, DOWN, OFF = 1, 2, 3, 4


def _kitchen() -> tuple[HueHome, dict, dict, dict]:
    h = HueHome()
    k1, k2 = h.light("K1", "Cuisine"), h.light("K2", "Cuisine")
    dim = h.dimmer("Dimmer cuisine", "Cuisine")
    bright = h.scene("Lumineux", "Cuisine", [(k1, {"brightness": 100.0, "mirek": 233}), (k2, {"brightness": 100.0, "mirek": 233})])
    dimmed = h.scene("Atténué", "Cuisine", [(k1, {"brightness": 40.0, "mirek": 400}), (k2, {"brightness": 40.0, "mirek": 400})])
    night = h.scene("Veilleuse", "Cuisine", [(k1, {"brightness": 0.0, "xy": (0.56, 0.40)}), (k2, {"on": False})])
    h.accessory("Hue dimmer switch cuisine", dim, {
        OFF: {"on_long_press": {"action": "do_nothing"}, "on_short_release": {"action": "all_off"}},
        DOWN: {"on_repeat": {"action": "dim_down"}},
        UP: {"on_repeat": {"action": "dim_up"}},
        ON: {"on_long_press": {"action": "do_nothing"}, "on_short_release": {TBE: {
            "slots": h.slots((7, 0, [bright]), (20, 0, [dimmed]), (23, 0, [night])), "with_off": {"enabled": False}}}},
    }, where=h.where(h.room("Cuisine")))
    return h, k1, k2, dim


def types_rwl021_dimmer() -> Case:
    h, k1, k2, dim = _kitchen()
    return h.resources, {"dimmer_and_lamps": _ctx(h, [k1, k2], [k1, k2, dim], zha={dim["id"]: "zha-dim"}),
                         "lamps_only": _ctx(h, [k1, k2], [k1, k2], hue={dim["id"]: "hue-dim"})}


def types_shared_scene_index() -> Case:
    h, k1, k2, dim = _kitchen()
    btn = h.button("Bouton cuisine", "Cuisine")
    bright, dimmed = (next(r for r in h.resources if r.get("type") == "scene" and r["metadata"]["name"] == n)
                      for n in ("Lumineux", "Atténué"))
    h.accessory("Smart button cuisine", btn, {1: {"on_short_release": {TBE: {
        "slots": h.slots((7, 0, [bright]), (20, 0, [dimmed])), "with_off": {"enabled": True}}}}},
        where=h.where(h.room("Cuisine")))
    return h.resources, {"remotes_and_lamps": _ctx(h, [k1, k2], [k1, k2, dim, btn], zha={dim["id"]: "d", btn["id"]: "b"})}


def types_green_power_tap() -> Case:
    h = HueHome()
    c1 = h.light("C1", "Chambre")
    tap = h.tap("Tap chambre", "Chambre")
    lecture = h.scene("Lecture", "Chambre", [(c1, {"brightness": 80.0, "mirek": 300})])
    faint = h.scene("Atténué", "Chambre", [(c1, {"brightness": 30.0, "mirek": 400})])
    room = h.where(h.room("Chambre"))
    h.accessory("Tap chambre", tap, {
        1: {"on_short_release": {"action": "all_off"}, "where": room},
        2: {"on_short_release": {"recall_single_extended": {"actions": [{"action": "last_on"}], "with_off": {"enabled": False}}},
            "where": room},
        3: {"on_short_release": {"recall_single_extended": {"actions": [h.recall(lecture)], "with_off": {"enabled": True}}},
            "where": room},
        4: {"on_short_release": {"scene_cycle_extended": {"slots": [[h.recall(lecture)], [h.recall(faint)]],
                                                          "with_off": {"enabled": False}}}, "where": room},
    })
    return h.resources, {"lamp_only": _ctx(h, [c1], [c1], hue={tap["id"]: "hue-tap"}),
                         "tap_and_lamp": _ctx(h, [c1], [c1, tap], zha={tap["id"]: "zha-tap"})}


def types_tap_dial_tap_switch() -> Case:
    """A tap dial's rule in the "Tap Switch" shape of a real bridge (2026-12-21): button1..button4, rotary."""
    h = HueHome()
    a, b = h.light("A", "Salon"), h.light("B", "Salon")
    dial = h.tap_dial("Dial salon", "Salon")
    zone = h.where(h.zone("Appartement", [a, b]))
    scenes = [h.scene(f"Scene {i}", "Salon", [(a, {"brightness": 10.0 * i, "mirek": 450}),
                                                (b, {"brightness": 10.0 * i, "mirek": 450})]) for i in range(1, 5)]
    h.tap_switch("Dial salon", dial, {
        cid: {"on_long_press": {"action": "all_off"},
              "on_short_release": {"recall_single_extended": {"actions": [h.recall(sc)], "with_off": {"enabled": False}}},
              "where": zone} for cid, sc in enumerate(scenes, 1)},
        rotary={"on_dim_off": {"action": "all_off"}, "on_dim_on": {"recall_single": [{"action": "last_on"}]}, "where": zone})
    return h.resources, {"dial_and_lamps": _ctx(h, [a, b], [a, b, dial], zha={dial["id"]: "zha-dial"}),
                         "lamps_only": _ctx(h, [a, b], [a, b], hue={dial["id"]: "hue-dial"})}


def types_scene_cycle_on_slot_scenes() -> Case:
    h = HueHome()
    c1 = h.light("C1", "Chambre")
    tap = h.tap("Tap chambre", "Chambre")
    a = h.scene("Lecture", "Chambre", [(c1, {"brightness": 80.0})])
    b = h.scene("Atténué", "Chambre", [(c1, {"brightness": 30.0})])
    room = h.where(h.room("Chambre"))
    h.accessory("Tap chambre", tap, {
        1: {"on_short_release": {TBE: {"slots": h.slots((7, 0, [a]), (20, 0, [b])), "with_off": {"enabled": False}}},
            "where": room},
        2: {"on_short_release": {"scene_cycle_extended": {"slots": [[h.recall(a)], [h.recall(b)]],
                                                          "with_off": {"enabled": True}}}, "where": room},
    })
    return h.resources, {"lamp_only": _ctx(h, [c1], [c1], hue={tap["id"]: "hue-tap"})}


def types_home_off() -> Case:
    h = HueHome()
    c1, s1 = h.light("C1", "Chambre"), h.light("S1", "Séjour")
    btn = h.button("Bouton chambre", "Chambre")
    sc = h.scene("Lecture", "Chambre", [(c1, {"brightness": 80.0})])
    h.accessory("Smart button chambre", btn, {1: {"on_long_press": {"action": "home_off"}, "on_short_release": {
        TBE: {"slots": h.slots((7, 0, [sc])), "with_off": {"enabled": True}}}, "where": h.where(h.room("Chambre"))}})
    return h.resources, {"button_and_lamp": _ctx(h, [c1, s1], [btn, c1], zha={btn["id"]: "b"}),
                         "lamp_only": _ctx(h, [c1, s1], [c1], hue={btn["id"]: "hb"})}


def types_wc_smart_scene() -> Case:
    h = HueHome()
    w = h.light("WC", "Toilette")
    sensor = h.motion("capteur WC", "Toilette")
    morning = h.scene("Stimulation", "Toilette", [(w, {"brightness": 100.0, "mirek": 156})])
    evening = h.scene("Lecture", "Toilette", [(w, {"brightness": 80.0, "mirek": 346})])
    night = h.scene("Veilleuse", "Toilette", [(w, {"brightness": 0.0, "xy": (0.56, 0.40)})])
    natural = h.smart_scene("Lumière naturelle", "Toilette", [(7, 0, morning), ("sunset", 0, evening), (0, 0, night)])
    h.raw_behavior("capteur WC", MOTION, {
        "settings": {"daylight_sensitivity": {"dark_threshold": 13678, "offset": 7000}},
        "source": {"rid": sensor["id"], "rtype": "device"},
        "when": {"timeslots": [
            {"on_motion": {"recall_single": [h.recall(natural)]},
             "on_no_motion": {"after": {"minutes": 4}, "recall_single": [{"action": "all_off"}]},
             "start_time": {"time": {"hour": 8, "minute": 0}, "type": "time"}},
            {"on_motion": {"recall_single": [h.recall(night)]},
             "on_no_motion": {"after": {"minutes": 2}, "recall_single": [{"action": "all_off"}]},
             "start_time": {"time": {"hour": 23, "minute": 0}, "type": "time"}}]},
        "where": h.where(h.room("Toilette"))})
    sensors = {sensor["id"]: {"motion": "binary_sensor.capteur_wc_motion", "illuminance": "sensor.capteur_wc_illuminance"}}
    return h.resources, {"sensor_and_lamp": _ctx(h, [w], [w, sensor], sensors=sensors),
                         "lamp_only": _ctx(h, [w], [w], sensors=sensors)}


def types_grouped_sensors_always_dark() -> Case:
    h = HueHome()
    lamp = h.light("Couloir", "Couloir")
    s1, s2 = h.motion("Capteur couloir", "Couloir"), h.motion("Capteur entrée", "Couloir")
    grp = h.service_group("Couloirs", [s1, s2])
    sc = h.scene("Lumineux", "Couloir", [(lamp, {"brightness": 100.0})])
    # the button script id on a motion configuration, as the test does: dispatch goes by configuration shape
    h.raw_behavior("Couloirs", BUTTON, {
        "light_level": {"daylight": {"daylight_sensitivity": {"settings": {"dark_threshold": 65534, "offset": 7000}}}},
        "motion": {"when": {"timeslots": [{"on_motion": {"recall_single": [h.recall(sc)]},
                                           "on_no_motion": {"after": {"minutes": 3}, "recall_single": [{"action": "all_off"}]},
                                           "start_time": {"time": {"hour": 8, "minute": 0}, "type": "time"}}]},
                   "where": h.where(h.room("Couloir"))},
        "source": {"rid": grp["id"], "rtype": "service_group"}})
    sensors = {s1["id"]: {"motion": "binary_sensor.c1_motion", "illuminance": "sensor.c1_lux"},
               s2["id"]: {"motion": "binary_sensor.c2_motion", "illuminance": "sensor.c2_lux"}}
    return h.resources, {"one_sensor_and_lamp": _ctx(h, [lamp], [lamp, s1], sensors=sensors)}


def types_disabled_wake_up_and_leaving_home() -> Case:
    h = HueHome()
    s1 = h.light("S1", "Séjour")
    zone = h.zone("partie jour", [s1])
    h.raw_behavior("Réveil", WAKE_UP, {
        "end_brightness": 100.0, "fade_in_duration": {"seconds": 1500}, "style": "basic",
        "when": {"recurrence_days": ["monday", "friday"], "time_point": {"time": {"hour": 7, "minute": 30}, "type": "time"}},
        "where": h.where(zone)}, enabled=False)
    h.raw_behavior("Quitter le domicile", LEAVING_HOME, {"what": [], "where": []}, enabled=False)
    return h.resources, {"lamp": _ctx(h, [s1], [s1])}


# --- homes of tests/test_motion_live.py and tests/test_review_conversion.py ------------------------------

def _wc_timed(n_sensors: int, n_lamps: int, *, live: bool) -> Case:
    """WC rule: 08:00 slot off after 4 min, 23:00 slot off after 2 min. `live`: the home of
    tests/test_motion_live.py (one named sensor, a darkness threshold), else the one of
    tests/test_review_conversion.py (one sensor or a group of them, one lamp or more)."""
    h = HueHome()
    lamps = [h.light("WC" if i == 0 else f"WC{i + 1}", "Toilette") for i in range(n_lamps)]
    sens = [h.motion("capteur WC" if live else f"capteur {i}", "Toilette") for i in range(n_sensors)]
    day = h.scene("Lecture", "Toilette", [(w, {"brightness": 80.0, "mirek": 346}) for w in lamps])
    night = h.scene("Veilleuse", "Toilette", [(w, {"brightness": 1.0, "mirek": 454}) for w in lamps])
    src = ({"rid": sens[0]["id"], "rtype": "device"} if n_sensors == 1 else
           {"rid": h.service_group("grp", sens)["id"], "rtype": "service_group"})
    cfg: dict = {"source": src, "when": {"timeslots": [
        {"on_motion": {"recall_single": [h.recall(day)]},
         "on_no_motion": {"after": {"minutes": 4}, "recall_single": [{"action": "all_off"}]},
         "start_time": {"time": {"hour": 8, "minute": 0}, "type": "time"}},
        {"on_motion": {"recall_single": [h.recall(night)]},
         "on_no_motion": {"after": {"minutes": 2}, "recall_single": [{"action": "all_off"}]},
         "start_time": {"time": {"hour": 23, "minute": 0}, "type": "time"}}]},
        "where": h.where(h.room("Toilette"))}
    if live:
        cfg = {"settings": {"daylight_sensitivity": {"dark_threshold": 13678, "offset": 7000}}, **cfg}
        sensors = {sens[0]["id"]: {"motion": "binary_sensor.capteur_wc_motion", "illuminance": "sensor.capteur_wc_illuminance"}}
    else:
        sensors = {s["id"]: {"motion": f"binary_sensor.m{i}", "illuminance": f"sensor.l{i}"} for i, s in enumerate(sens)}
    h.raw_behavior("capteur WC", MOTION, cfg)
    return h.resources, {"sensors_and_lamps": _ctx(h, lamps, [*lamps, *sens], sensors=sensors)}


def live_wc() -> Case:
    return _wc_timed(1, 1, live=True)


def review_wc() -> Case:
    return _wc_timed(1, 1, live=False)


def review_wc_two_sensors() -> Case:
    return _wc_timed(2, 1, live=False)


def review_wc_two_lamps() -> Case:
    return _wc_timed(1, 2, live=False)


# --- the CLIP v2 fixture and the variants no test above reaches -----------------------------------------

def fixture_home() -> Case:
    resources = json.loads(FIXTURE.read_text(encoding="utf-8"))
    devices = {r["id"]: r for r in resources if r.get("type") == "device"}
    lights = {r["id"]: (r.get("owner") or {}).get("rid") for r in resources if r.get("type") == "light"}
    light_entities = {lid: "light." + devices[dev]["metadata"]["name"].lower().replace(" ", "_")
                      for lid, dev in lights.items()}
    sensors = {(r.get("owner") or {}).get("rid"): {"motion": "binary_sensor.couloir_motion",
                                                   "illuminance": "sensor.couloir_illuminance"}
               for r in resources if r.get("type") == "motion"}
    full = {"light_entities": light_entities, "migrated": set(devices),
            "zha_device_ids": {d: f"zha-{i}" for i, d in enumerate(devices)},
            "hue_device_ids": {d: f"hue-{i}" for i, d in enumerate(devices)}, "sensor_entities": sensors}
    return resources, {"everything": full, "lamps_only": full | {"migrated": set(lights.values())}}


def edge_variants() -> Case:
    """Wake-up (sunrise, lights off after), smart scene and dynamic scene recalled by a button, gradient and
    effects, an unknown action and event, RWL022, a dimmer whose +/- alternate, time slots on a long press
    over the whole home (bridge_home), an event with nothing to do, motion with two light-level entities, an
    offset and an unknown sensor entity, a smart scene recalled by a motion rule."""
    h = HueHome()
    l1, l2 = h.light("L1", "Salon"), h.light("L2", "Salon")
    lamp3 = h.light("L3", "Bureau", model="LCT024")
    dim = h.dimmer("Dimmer salon", "Salon")
    rwl22 = h._device("Dimmer bureau", "RWL022", "unknown_archetype", services=["button"] * 4, room="Bureau",
                      mac=h.mac(90), battery=50)
    sensor = h.motion("Capteur salon", "Salon")
    s2 = h.motion("Capteur bureau", "Bureau")
    warm = h.scene("Chaud", "Salon", [(l1, {"brightness": 60.0, "mirek": 400}), (l2, {"brightness": 0.0})])
    cold = h.scene("Froid", "Salon", [(l1, {"brightness": 90.0, "mirek": 200}), (l2, {"on": False})])
    party = h.scene("Fête", "Salon", [(l1, {"brightness": 50.0, "xy": (0.2, 0.6)}), (l2, {"brightness": 50.0})])
    party["palette"] = {"color": [{"x": 1}, {"x": 2}]}
    party["actions"][0]["action"]["gradient"] = {"points": []}
    office = h.scene("Travail", "Bureau", [(lamp3, {"brightness": 100.0, "mirek": 233})])
    smart = h.smart_scene("Naturel", "Salon", [(6, 30, cold), ("sunset", 0, warm)], transition_ms=0)
    weekly = h.smart_scene("Semaine", "Salon", [(8, 0, warm)])
    weekly["week_timeslots"].append({"timeslots": [], "recurrence": ["sunday"]})
    home = {"id": h._id(), "type": "bridge_home", "children": []}
    h.resources.append(home)
    salon = h.where(h.room("Salon"))
    bureau = h.where(h.room("Bureau"))
    h.accessory("Dimmer salon", dim, {
        ON: {"on_short_release": {"recall_single_extended": {"actions": [h.recall(smart), h.recall(party)],
                                                             "with_off": {"enabled": True}}},
             "on_long_press": {"action": "blink"}},
        UP: {"on_repeat": {"action": "dim_alternate"}, "on_short_release": {"recall_single": [h.recall(weekly)]}},
        DOWN: {"on_initial_press": {"teleport": {}}, "on_long_release": {"action": "all_off"}},
        OFF: {"on_short_release": {"action": "all_off"}},
    }, where=salon)
    h.accessory("Dimmer bureau", rwl22, {
        ON: {"on_short_release": {TBE: {"slots": h.slots((7, 0, [office]), (12, 0, [smart])), "with_off": {"enabled": True}}}},
        OFF: {"on_short_release": {"action": "all_off"}, "on_long_release": {"where": bureau}},
        UP: {"on_long_press": {"action": "dim_up"}},
        DOWN: {"on_long_press": {TBE: {"slots": h.slots((7, 0, [office]), (19, 0, [smart])), "with_off": {"enabled": True}}},
               "where": [{"group": {"rid": home["id"], "rtype": "bridge_home"}}]},
    }, where=bureau)
    h.raw_behavior("Mouvement salon", MOTION, {
        "settings": {"daylight_sensitivity": {"dark_threshold": 20000, "offset": 3000}},
        "source": {"rid": h.service_group("salon+bureau", [sensor, s2])["id"], "rtype": "service_group"},
        "when": {"timeslots": [
            {"on_motion": {"recall_single": [h.recall(smart)]},
             "on_no_motion": {"after": {"minutes": 1}, "recall_single": [{"action": "all_off"}]},
             "start_time": {"kind": "sunset", "time": {"hour": 0, "minute": 0}}},
            {"on_motion": {"recall_single": [h.recall(cold)]},
             "on_no_motion": {"after": {"minutes": 10}, "recall_single": [h.recall(warm)]},
             "start_time": {"time": {"hour": 6, "minute": 0}, "type": "time"}},
            {"on_motion": {"recall_single": [{"action": "last_on"}]},
             "start_time": {"time": {"hour": 1, "minute": 0}, "type": "time"}}]},
        "where": salon})
    h.raw_behavior("Réveil salon", WAKE_UP, {
        "end_brightness": 80.4, "fade_in_duration": {"seconds": 600}, "style": "sunrise",
        "turn_lights_off_after": {"seconds": 3600},
        "when": {"time_point": {"time": {"hour": 6, "minute": 45}, "type": "time"}}, "where": salon})
    h.raw_behavior("Inconnu", "00000000-0000-0000-0000-000000000000", {"where": salon})
    light_devs = [l1, l2, lamp3]
    sensors = {sensor["id"]: {"motion": "binary_sensor.salon_motion", "illuminance": "sensor.salon_lux"},
               s2["id"]: {"illuminance": "sensor.bureau_lux"}}
    zha = {dim["id"]: "zha-dim", rwl22["id"]: "zha-rwl22"}
    return h.resources, {
        "everything": _ctx(h, light_devs, [*light_devs, dim, rwl22, sensor, s2], zha=zha, sensors=sensors),
        "lamps_only": _ctx(h, light_devs, light_devs, hue={dim["id"]: "hue-dim"}, sensors=sensors),
        "one_lamp": _ctx(h, light_devs, [l1], sensors={}),
    }


HOMES: dict[str, Callable[[], Case]] = {f.__name__: f for f in (
    rules_button_and_tap, rules_lamp_floor, rules_hall_motion,
    types_rwl021_dimmer, types_shared_scene_index, types_green_power_tap, types_tap_dial_tap_switch,
    types_scene_cycle_on_slot_scenes,
    types_home_off, types_wc_smart_scene, types_grouped_sensors_always_dark, types_disabled_wake_up_and_leaving_home,
    live_wc, review_wc, review_wc_two_sensors, review_wc_two_lamps, fixture_home, edge_variants)}


def snapshot() -> str:
    """Every home: generate() with an empty context, every device migrated and nothing known of Home
    Assistant, and the contexts the tests use; hue_leftovers() for each migrated set."""
    out: dict[str, dict] = {}
    for name, build in HOMES.items():
        resources, contexts = build()
        contexts = {"empty": {}, "bare": _bare(resources), **contexts}
        out[name] = {ctx_name: {"generate": generate(resources, ctx),
                                "hue_leftovers": hue_leftovers(resources, set(ctx.get("migrated") or ()))}
                     for ctx_name, ctx in contexts.items()}
    return json.dumps(out, ensure_ascii=False, indent=1) + "\n"


def test_generated_rules_match_the_golden_file() -> None:
    assert snapshot() == GOLDEN.read_text(encoding="utf-8")


def test_the_golden_file_covers_every_behavior_kind() -> None:
    text = GOLDEN.read_text(encoding="utf-8")
    for needle in ('"trigger": "device"', '"event_type": "hue_event"', '"id": "no_motion_', '"id": "pre_off_',
                   '"id": "slot_start"', '"id": "smart_slot"', '"id": "wake"', '"disabled": true',
                   "scene_cycle_restart_approx", "leaving_home_unsupported", "behavior_unsupported",
                   "wake_up_sunrise_approx", "zha_trigger_to_check", "action_unsupported:blink",
                   "event_unsupported:teleport", "dynamic_scene_static", "smart_scene_weekdays_approx",
                   "motion_entity_unknown", "daylight_offset_ignored"):
        assert needle in text, needle


if __name__ == "__main__":
    GOLDEN.parent.mkdir(exist_ok=True)
    GOLDEN.write_text(snapshot(), encoding="utf-8")
    print(f"{GOLDEN}: {GOLDEN.stat().st_size} bytes")
