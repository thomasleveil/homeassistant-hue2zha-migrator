"""Every kind of Hue behavior found in a real backup (2026-12-01) → its Home Assistant automation.

Rules validated physically by Thomas on 01/12/2026: cycle window 2 s; RWL021 On = scene of the slot /
quick presses cycle, never off (with_off false); Off = toggle (on -> all off, off -> last scene from the
shared index); +/- = one 15 % step per press and continuous while held, floor 3; the scene index is
shared by every remote driving the same lights."""

from __future__ import annotations

from custom_components.hue2zha.rules import generate, hue_leftovers, owned_by

from .hue_factory import HueHome

ON, UP, DOWN, OFF = 1, 2, 3, 4
TBE = "time_based_extended"


def _light(h, dev):
    return h.svc(dev, "light")[0]["id"]


def _ctx(h, devs, migrated, *, zha=None, hue=None, sensors=None):
    return {"light_entities": {_light(h, d): f"light.{d['metadata']['name'].lower().replace(' ', '_')}" for d in devs},
            "migrated": {d["id"] for d in migrated}, "zha_device_ids": zha or {}, "hue_device_ids": hue or {},
            "sensor_entities": sensors or {}}


def _branch(cfg, tid):
    def ids(br):
        i = br["conditions"][0].get("id")
        return i if isinstance(i, list) else [i]
    return next(br["sequence"] for br in cfg["actions"][0]["choose"] if tid in ids(br))


def _kitchen():
    h = HueHome()
    k1, k2 = h.light("K1", "Cuisine"), h.light("K2", "Cuisine")
    dim = h.dimmer("Dimmer cuisine", "Cuisine")
    bright = h.scene("Lumineux", "Cuisine", [(k1, {"brightness": 100.0, "mirek": 233}), (k2, {"brightness": 100.0, "mirek": 233})])
    dimmed = h.scene("Atténué", "Cuisine", [(k1, {"brightness": 40.0, "mirek": 400}), (k2, {"brightness": 40.0, "mirek": 400})])
    night = h.scene("Veilleuse", "Cuisine", [(k1, {"brightness": 0.0, "xy": (0.56, 0.40)}), (k2, {"on": False})])
    b = h.accessory("Hue dimmer switch cuisine", dim, {
        OFF: {"on_long_press": {"action": "do_nothing"}, "on_short_release": {"action": "all_off"}},
        DOWN: {"on_repeat": {"action": "dim_down"}},
        UP: {"on_repeat": {"action": "dim_up"}},
        ON: {"on_long_press": {"action": "do_nothing"}, "on_short_release": {TBE: {
            "slots": h.slots((7, 0, [bright]), (20, 0, [dimmed]), (23, 0, [night])), "with_off": {"enabled": False}}}},
    }, where=h.where(h.room("Cuisine")))
    return h, k1, k2, dim, b


def test_rwl021_dimmer_on_cycles_off_toggles_plus_minus_step_and_hold() -> None:
    h, k1, k2, dim, _ = _kitchen()
    p = generate(h.resources, _ctx(h, [k1, k2], [k1, k2, dim], zha={dim["id"]: "zha-dim"}))[0]
    cfg = p["config"]
    trig = {t["id"]: (t["type"], t["subtype"]) for t in cfg["triggers"]}
    assert trig == {"b1_short": ("remote_button_short_press", "turn_on"), "b1_double": ("remote_button_double_press", "turn_on"),
                    "b4_short": ("remote_button_short_press", "turn_off"),
                    "b2_short": ("remote_button_short_press", "dim_up"), "b2_hold": ("remote_button_long_press", "dim_up"),
                    "b3_short": ("remote_button_short_press", "dim_down"), "b3_hold": ("remote_button_long_press", "dim_down")}
    on = _branch(cfg, "b1_short")
    assert "light.turn_off" not in str(on)  # with_off false: On never switches off
    helpers = {hp["entity_id"]: hp for hp in p["helpers"]}
    assert helpers["input_number.hue2zha_cuisine_fenetre_cycle"]["value"] == 2
    assert "input_number.hue2zha_cuisine_index_scene" in helpers
    assert "input_datetime.hue2zha_dimmer_cuisine_dernier_appui_on" in helpers
    assert "+ 2) %" in str(_branch(cfg, "b1_double"))  # a double press jumps two scenes (two quick presses)
    off = _branch(cfg, "b4_short")
    assert "light.turn_off" in str(off) and "scenes[last | int]" in str(off)  # toggle: off, or the last scene
    assert "input_number.hue2zha_cuisine_index_scene" in str(off)
    for tid in ("b2_short", "b2_hold"):
        assert "'brightness_step_pct': 15" in str(_branch(cfg, tid))
    for tid in ("b3_short", "b3_hold"):
        assert "[3, (state_attr(repeat.item, 'brightness') | int(0)) - 38] | max" in str(_branch(cfg, tid))
    assert p["scenes"][2]["entities"]["light.k1"]["brightness"] == 3  # 0 % -> lamp floor, never 1


def test_scene_index_shared_by_remotes_driving_the_same_lights() -> None:
    h, k1, k2, dim, _ = _kitchen()
    btn = h.button("Bouton cuisine", "Cuisine")
    bright, dimmed = (next(r for r in h.resources if r.get("type") == "scene" and r["metadata"]["name"] == n)
                      for n in ("Lumineux", "Atténué"))
    h.accessory("Smart button cuisine", btn, {1: {"on_short_release": {TBE: {"slots": h.slots((7, 0, [bright]), (20, 0, [dimmed])),
                                                                         "with_off": {"enabled": True}}}}},
                where=h.where(h.room("Cuisine")))
    props = generate(h.resources, _ctx(h, [k1, k2], [k1, k2, dim, btn], zha={dim["id"]: "d", btn["id"]: "b"}))
    index = [{hp["entity_id"] for hp in p["helpers"] if hp["entity_id"].endswith("index_scene")} for p in props]
    assert index == [{"input_number.hue2zha_cuisine_index_scene"}] * 2


def _bedroom_tap():
    h = HueHome()
    c1 = h.light("C1", "Chambre")
    tap = h.tap("Tap chambre", "Chambre")
    lecture = h.scene("Lecture", "Chambre", [(c1, {"brightness": 80.0, "mirek": 300})])
    faint = h.scene("Atténué", "Chambre", [(c1, {"brightness": 30.0, "mirek": 400})])
    room = h.where(h.room("Chambre"))
    h.accessory("Tap chambre", tap, {
        1: {"on_short_release": {"action": "all_off"}, "where": room},
        2: {"on_short_release": {"recall_single_extended": {"actions": [{"action": "last_on"}], "with_off": {"enabled": False}}}, "where": room},
        3: {"on_short_release": {"recall_single_extended": {"actions": [h.recall(lecture)], "with_off": {"enabled": True}}}, "where": room},
        4: {"on_short_release": {"scene_cycle_extended": {"slots": [[h.recall(lecture)], [h.recall(faint)]],
                                                          "with_off": {"enabled": False}}}, "where": room},
    })
    return h, c1, tap


def test_green_power_tap_stays_on_hue_toggle_last_on_and_scene_cycle() -> None:
    h, c1, tap = _bedroom_tap()
    p = generate(h.resources, _ctx(h, [c1], [c1], hue={tap["id"]: "hue-tap"}))[0]
    cfg = p["config"]
    assert {t["event_data"]["subtype"] for t in cfg["triggers"]} == {1, 2, 3, 4}
    assert all(t["event_type"] == "hue_event" and t["event_data"]["type"] == "short_release" for t in cfg["triggers"])
    assert _branch(cfg, "b1_short")[0]["action"] == "light.turn_off"
    last_on = _branch(cfg, "b2_short")
    assert last_on == [{"action": "light.turn_on", "target": {"entity_id": ["light.c1"]}}]  # HA restores the last state
    toggle = str(_branch(cfg, "b3_short"))
    assert "light.turn_off" in toggle and "scene.hue2zha_chambre_lecture" in toggle
    cycle = _branch(cfg, "b4_short")
    assert cycle[0]["variables"]["scenes"] == ["scene.hue2zha_chambre_lecture", "scene.hue2zha_chambre_attenue"]
    # lights off -> back to the first scene (Thomas, 01/12/2026: "je crois que ça reprend à la première")
    assert cycle[0]["variables"]["pick"] == "{{ (next | int) if lit else 0 }}"
    # its own position: the order of the list is not the order of the time slots
    assert "input_number.hue2zha_tap_chambre_index_cycle" in str(cycle) and "index_scene" not in str(cycle)
    assert "scene_cycle_restart_approx" in p["notes"]


def test_scene_cycle_shares_the_index_when_it_lists_the_time_slot_scenes_in_order() -> None:
    h = HueHome()
    c1 = h.light("C1", "Chambre")
    tap = h.tap("Tap chambre", "Chambre")
    a = h.scene("Lecture", "Chambre", [(c1, {"brightness": 80.0})])
    b = h.scene("Atténué", "Chambre", [(c1, {"brightness": 30.0})])
    room = h.where(h.room("Chambre"))
    h.accessory("Tap chambre", tap, {
        1: {"on_short_release": {TBE: {"slots": h.slots((7, 0, [a]), (20, 0, [b])), "with_off": {"enabled": False}}}, "where": room},
        2: {"on_short_release": {"scene_cycle_extended": {"slots": [[h.recall(a)], [h.recall(b)]], "with_off": {"enabled": False}}}, "where": room},
    })
    p = generate(h.resources, _ctx(h, [c1], [c1], hue={tap["id"]: "hue-tap"}))[0]
    assert "input_number.hue2zha_chambre_index_scene" in str(_branch(p["config"], "b2_short"))


def test_long_press_home_off_switches_every_light_of_the_home() -> None:
    h = HueHome()
    c1, s1 = h.light("C1", "Chambre"), h.light("S1", "Séjour")
    btn = h.button("Bouton chambre", "Chambre")
    sc = h.scene("Lecture", "Chambre", [(c1, {"brightness": 80.0})])
    h.accessory("Smart button chambre", btn, {1: {"on_long_press": {"action": "home_off"}, "on_short_release": {
        TBE: {"slots": h.slots((7, 0, [sc])), "with_off": {"enabled": True}}}, "where": h.where(h.room("Chambre"))}})
    p = generate(h.resources, _ctx(h, [c1, s1], [btn, c1], zha={btn["id"]: "b"}))[0]
    hold = _branch(p["config"], "b1_hold")
    assert hold == [{"action": "light.turn_off", "target": {"entity_id": ["light.c1", "light.s1"]}}]


def _wc():
    h = HueHome()
    w = h.light("WC", "Toilette")
    sensor = h.motion("capteur WC", "Toilette")
    morning = h.scene("Stimulation", "Toilette", [(w, {"brightness": 100.0, "mirek": 156})])
    evening = h.scene("Lecture", "Toilette", [(w, {"brightness": 80.0, "mirek": 346})])
    night = h.scene("Veilleuse", "Toilette", [(w, {"brightness": 0.0, "xy": (0.56, 0.40)})])
    natural = h.smart_scene("Lumière naturelle", "Toilette", [(7, 0, morning), ("sunset", 0, evening), (0, 0, night)])
    b = h.raw_behavior("capteur WC", "bba79770-19f1-11ec-9621-0242ac130002", {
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
    return h, w, sensor, b, sensors


def test_motion_sensor_darkness_slots_smart_scene_delays_and_manual_lights() -> None:
    h, w, sensor, _, sensors = _wc()
    p = generate(h.resources, _ctx(h, [w], [w, sensor], sensors=sensors))[0]
    cfg = p["config"]
    text = str(cfg)
    # darkness: Hue light_level 13678 -> 10^((13678-1)/10000) = 23.3 lx
    assert "{'condition': 'numeric_state', 'entity_id': 'sensor.capteur_wc_illuminance', 'below': 23.3}" in text
    # lights already on (switched on by hand): the sensor neither changes nor switches them off
    owner = "input_boolean.hue2zha_capteur_wc_allume_par_le_capteur"
    assert owner in {hp["entity_id"] for hp in p["helpers"]}
    motion = _branch(cfg, "motion")
    # used to require every light 'off' (review defect 3: an unavailable lamp blocked the rule): now "none on"
    none_on = {"condition": "not", "conditions": [{"condition": "template", "value_template":
        "{{ ['light.wc'] | select('is_state', 'on') | list | count > 0 }}"}]}  # a missing lamp counts as off
    assert motion[1]["if"][0] == none_on and f"'input_boolean.turn_on', 'target': {{'entity_id': '{owner}'}}" in str(motion)
    delays = {t["id"]: t["for"] for t in cfg["triggers"] if t.get("to") == "off" and "for" in t}
    assert delays == {"no_motion_4": {"minutes": 4}, "no_motion_2": {"minutes": 2},
                      "pre_off_4": {"seconds": 210}, "pre_off_2": {"seconds": 90}}  # pre-extinction 30 s before (t480u)
    off4 = _branch(cfg, "no_motion_4")
    # used to pin "slot | int in [0]" (review defect 1: the timer of the other slot never switched off); now one
    # branch for every timer and slot start, the delay of the slot current now
    assert _branch(cfg, "slot_start") is off4 and _branch(cfg, "pre_off_2") is off4
    assert off4[0]["variables"]["delays"] == [240, 120] and off4[0]["variables"]["waits"] == [210, 90]
    assert owner in str(off4) and "light.turn_off" in str(off4)
    # the smart scene follows its own time slots, sunset included
    assert "sun.sun" in text and "scene.hue2zha_toilette_stimulation" in text and "scene.hue2zha_toilette_lecture" in text
    assert "smart_scene_approx" not in p["notes"]
    # the smart scene's slow change from one of its slots to the next (transition_duration 60 s), while the
    # sensor keeps the lights on
    slot_change = [t for t in cfg["triggers"] if t["id"] == "smart_slot"]
    assert {t.get("at") or t.get("event") for t in slot_change} == {"07:00:00", "sunset", "00:00:00"}
    change = str(_branch(cfg, "smart_slot"))
    assert owner in change and "'transition': 60" in change and "scene.hue2zha_toilette_lecture" in change
    assert "{{ slot | int in [0] }}" in change  # only in the sensor slots that recall the smart scene


def test_grouped_motion_sensors_always_dark() -> None:
    h = HueHome()
    lamp = h.light("Couloir", "Couloir")
    s1, s2 = h.motion("Capteur couloir", "Couloir"), h.motion("Capteur entrée", "Couloir")
    grp = h.service_group("Couloirs", [s1, s2])
    sc = h.scene("Lumineux", "Couloir", [(lamp, {"brightness": 100.0})])
    h.raw_behavior("Couloirs", "67d9395b-4403-42cc-b5f0-740b699d67c6", {
        "light_level": {"daylight": {"daylight_sensitivity": {"settings": {"dark_threshold": 65534, "offset": 7000}}}},
        "motion": {"when": {"timeslots": [{"on_motion": {"recall_single": [h.recall(sc)]},
                                           "on_no_motion": {"after": {"minutes": 3}, "recall_single": [{"action": "all_off"}]},
                                           "start_time": {"time": {"hour": 8, "minute": 0}, "type": "time"}}]},
                   "where": h.where(h.room("Couloir"))},
        "source": {"rid": grp["id"], "rtype": "service_group"}})
    sensors = {s1["id"]: {"motion": "binary_sensor.c1_motion", "illuminance": "sensor.c1_lux"},
               s2["id"]: {"motion": "binary_sensor.c2_motion", "illuminance": "sensor.c2_lux"}}
    p = generate(h.resources, _ctx(h, [lamp], [lamp, s1], sensors=sensors))[0]
    cfg = p["config"]
    assert "numeric_state" not in str(cfg)  # 65534: always dark on Hue
    on = next(t for t in cfg["triggers"] if t["id"] == "motion")
    assert on["entity_id"] == ["binary_sensor.c1_motion", "binary_sensor.c2_motion"]
    # used to pin a plain "all sensors off now" (review defect 2: no duration on the other sensor): now the time
    # since the last change of the sensor that went quiet last
    assert "for e in ['binary_sensor.c1_motion', 'binary_sensor.c2_motion']" in str(_branch(cfg, "no_motion_3")[0]["variables"]["quiet"])
    # t480u: pre-extinction 30 s before the 3 min, on every sensor; a motion on either one during it recalls the scene
    pre = next(t for t in cfg["triggers"] if t["id"] == "pre_off_3")
    assert pre["entity_id"] == on["entity_id"] and pre["for"] == {"seconds": 150}
    assert "// 2, 3] | max" in str(_branch(cfg, "pre_off_3"))
    assert "['binary_sensor.c1_motion', 'binary_sensor.c2_motion'] if e != trigger.entity_id" in str(_branch(cfg, "motion"))


def test_disabled_hue_automations_are_generated_disabled_or_listed() -> None:
    h = HueHome()
    s1 = h.light("S1", "Séjour")
    zone = h.zone("partie jour", [s1])
    h.raw_behavior("Réveil", "ff8957e3-2eb9-4699-a0c8-ad2cb3ede704", {
        "end_brightness": 100.0, "fade_in_duration": {"seconds": 1500}, "style": "basic",
        "when": {"recurrence_days": ["monday", "friday"], "time_point": {"time": {"hour": 7, "minute": 30}, "type": "time"}},
        "where": h.where(zone)}, enabled=False)
    h.raw_behavior("Quitter le domicile", "0194752a-2d53-4f92-8209-dfdc52745af3", {"what": [], "where": []}, enabled=False)
    props = generate(h.resources, _ctx(h, [s1], [s1]))
    p = next(p for p in props if p["behavior"] == "Réveil")
    assert p["disabled"] is True and owned_by(props, s1["id"], remaining=set()) == []
    text = str(p["config"])
    assert "'at': '07:30:00'" in text and "'weekday': ['mon', 'fri']" in text
    assert "'brightness_pct': 100" in text and "'transition': 1500" in text
    left = hue_leftovers(h.resources, {s1["id"]})["behaviors"]
    assert {"name": "Quitter le domicile", "reason": "leaving_home_unsupported", "enabled": False} in left
