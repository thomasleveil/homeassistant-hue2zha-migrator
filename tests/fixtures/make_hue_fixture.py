"""Generate tests/fixtures/hue_v2_resources.json: a small fictional home in CLIP v2 format.

Format modelled on Home Assistant's tests/components/hue/fixtures/v2_resources.json.
All MAC addresses are fake (00:17:88:01:aa:00:00:xx). Run: uv run python tests/fixtures/make_hue_fixture.py
"""

import json
import uuid
from pathlib import Path

NS = uuid.UUID("6f1c2b7e-0000-4000-8000-000000000000")
SIGNIFY = "Signify Netherlands B.V."
res: list[dict] = []


def rid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


def ref(name: str, rtype: str) -> dict:
    return {"rid": rid(name), "rtype": rtype}


def device(key, name, model, product, services, archetype="unknown_archetype", mac=None, battery=None):
    svc = [ref(f"{key}/{t}{i}", t) for t, i in services]
    if mac:
        svc.append(ref(f"{key}/zigbee", "zigbee_connectivity"))
        res.append({"id": rid(f"{key}/zigbee"), "id_v1": "", "mac_address": mac,
                    "owner": ref(key, "device"), "status": "connected", "type": "zigbee_connectivity"})
    if battery is not None:
        svc.append(ref(f"{key}/device_power", "device_power"))
        res.append({"id": rid(f"{key}/device_power"), "id_v1": "", "owner": ref(key, "device"),
                    "power_state": {"battery_level": battery, "battery_state": "normal"},
                    "type": "device_power"})
    res.append({"id": rid(key), "id_v1": "", "metadata": {"archetype": archetype, "name": name},
                "product_data": {"certified": True, "manufacturer_name": SIGNIFY, "model_id": model,
                                 "product_archetype": archetype, "product_name": product,
                                 "software_version": "1.122.2"},
                "services": svc, "type": "device"})


def light(key, color=True):
    item = {"id": rid(f"{key}/light0"), "id_v1": "", "owner": ref(key, "device"), "type": "light",
            "metadata": {"archetype": "classic_bulb", "name": key}, "mode": "normal",
            "on": {"on": False}, "dimming": {"brightness": 50.0, "min_dim_level": 0.2},
            "color_temperature": {"mirek": 366, "mirek_valid": True,
                                  "mirek_schema": {"mirek_minimum": 153, "mirek_maximum": 500}},
            "alert": {"action_values": ["breathe"]},
            "dynamics": {"speed": 0.0, "speed_valid": False, "status": "none", "status_values": ["none"]}}
    if color:
        item["color"] = {"xy": {"x": 0.45, "y": 0.41}, "gamut_type": "B",
                         "gamut": {"red": {"x": 0.675, "y": 0.322}, "green": {"x": 0.409, "y": 0.518},
                                   "blue": {"x": 0.167, "y": 0.04}}}
    res.append(item)


def buttons(key, n):
    for i in range(n):
        res.append({"id": rid(f"{key}/button{i}"), "id_v1": "", "metadata": {"control_id": i + 1},
                    "owner": ref(key, "device"), "button": {"button_report": {"updated": "2026-11-01T08:00:00.000Z", "event": "short_release"}},
                    "type": "button"})


def group(kind, key, name, archetype, children):
    res.append({"id": rid(f"{key}/grouped_light"), "id_v1": "", "owner": ref(key, kind),
                "on": {"on": False}, "alert": {"action_values": ["breathe"]}, "type": "grouped_light"})
    res.append({"id": rid(key), "id_v1": "", "children": children, "metadata": {"archetype": archetype,
                "name": name}, "services": [ref(f"{key}/grouped_light", "grouped_light")], "type": kind})


# Bridge
device("bridge", "Hue Bridge", "BSB002", "Philips hue", [("bridge", 0)], "bridge_v2", mac="00:17:88:01:aa:00:00:00")
res.append({"id": rid("bridge/bridge0"), "id_v1": "", "bridge_id": "001788fffeaa0000",
            "owner": ref("bridge", "device"), "time_zone": {"time_zone": "Europe/Paris"}, "type": "bridge"})
# Mains-powered (Zigbee routers)
device("lamp_salon", "Plafond salon", "LCT001", "Hue color lamp", [("light", 0)], "classic_bulb",
       mac="00:17:88:01:aa:00:00:01")
light("lamp_salon")
device("lamp_chambre", "Lampe chambre", "LTW001", "Hue ambiance lamp", [("light", 0)], "classic_bulb",
       mac="00:17:88:01:aa:00:00:02")
light("lamp_chambre", color=False)
device("plug_tv", "Prise TV", "LOM002", "Hue smart plug", [("light", 0)], "plug", mac="00:17:88:01:aa:00:00:03")
light("plug_tv", color=False)
# Battery (end devices)
device("dimmer_salon", "Interrupteur salon", "RWL021", "Hue dimmer switch",
       [("button", i) for i in range(4)], mac="00:17:88:01:aa:00:00:04", battery=87)
buttons("dimmer_salon", 4)
device("motion_couloir", "Capteur couloir", "SML001", "Hue motion sensor", [("motion", 0)],
       mac="00:17:88:01:aa:00:00:05", battery=64)
res.append({"id": rid("motion_couloir/motion0"), "id_v1": "", "enabled": True,
            "motion": {"motion": False, "motion_valid": True}, "owner": ref("motion_couloir", "device"),
            "sensitivity": {"status": "set", "sensitivity": 2, "sensitivity_max": 2},
            "type": "motion"})
# Zigbee Green Power (no zigbee_connectivity, no battery)
# Real bridge (2026-11-30): Taps own a zgp_connectivity resource (source_id), no zigbee_connectivity.
device("tap_chambre", "Tap chambre", "ZGPSWITCH", "Hue tap switch",
       [("button", i) for i in range(4)] + [("zgp_connectivity", 0)])
res.append({"id": rid("tap_chambre/zgp_connectivity0"), "id_v1": "", "owner": ref("tap_chambre", "device"),
            "status": "unidirectional_incoming", "source_id": "00:00:00:00:00:aa:00:01",
            "type": "zgp_connectivity"})
buttons("tap_chambre", 4)

# Structures observed on a real bridge through HA (2026-11-30), anonymised:
# - a lamp in no Hue room whose Zigbee link is broken (HA shows it "unavailable")
device("lamp_hs", "Ampoule HS", "LCT001", "Hue color lamp", [("light", 0)], "classic_bulb",
       mac="00:17:88:01:aa:00:00:06")
light("lamp_hs")
res[-1]["on"] = {"on": False}
next(r for r in res if r["id"] == rid("lamp_hs/zigbee"))["status"] = "connectivity_issue"
# - a 1-button Smart button with an almost empty battery
device("button_chambre", "Smart button chambre", "ROM001", "Hue Smart button", [("button", 0)],
       mac="00:17:88:01:aa:00:00:07", battery=1)
buttons("button_chambre", 1)
next(r for r in res if r["id"] == rid("button_chambre/device_power"))["power_state"]["battery_state"] = "critical"

# Rooms and zone
group("room", "room_salon", "Salon", "living_room",
      [ref("lamp_salon", "device"), ref("plug_tv", "device"), ref("dimmer_salon", "device")])
group("room", "room_chambre", "Chambre", "bedroom",
      [ref("lamp_chambre", "device"), ref("tap_chambre", "device"), ref("button_chambre", "device")])
group("room", "room_couloir", "Couloir", "hallway", [ref("motion_couloir", "device")])
group("zone", "zone_jour", "Partie jour", "downstairs", [ref("lamp_salon/light0", "light")])

# Scenes (real format: static scenes also carry a palette, e.g. one color_temperature entry;
# HA treats a scene as dynamic only when palette.color has more than one entry)
res.append({"id": rid("scene_lecture"), "id_v1": "", "type": "scene", "group": ref("room_salon", "room"),
            "metadata": {"name": "Lecture", "appdata": "fake_r01_d01"}, "speed": 0.5, "auto_dynamic": False,
            "status": {"active": "inactive"}, "recall": {}, "last_actions_update": {"source": "clip"},
            "palette": {"color": [], "dimming": [], "effects": [], "effects_v2": [],
                        "color_temperature": [{"color_temperature": {"mirek": 300}, "dimming": {"brightness": 80.0}}]},
            "actions": [{"target": ref("lamp_salon/light0", "light"),
                         "action": {"on": {"on": True}, "dimming": {"brightness": 80.0},
                                    "color_temperature": {"mirek": 300}}},
                        {"target": ref("plug_tv/light0", "light"), "action": {"on": {"on": False}}}]})
res.append({"id": rid("scene_tropical"), "id_v1": "", "type": "scene", "group": ref("room_chambre", "room"),
            "metadata": {"name": "Crépuscule tropical"}, "speed": 0.6, "auto_dynamic": False,
            "status": {"active": "inactive"}, "recall": {},
            "palette": {"color": [{"color": {"xy": {"x": 0.5, "y": 0.4}}, "dimming": {"brightness": 70.0}},
                                  {"color": {"xy": {"x": 0.6, "y": 0.35}}, "dimming": {"brightness": 60.0}}],
                        "dimming": [], "color_temperature": [], "effects": [], "effects_v2": []},
            "actions": [{"target": ref("lamp_chambre/light0", "light"),
                         "action": {"on": {"on": True}, "dimming": {"brightness": 40.0},
                                    "color": {"xy": {"x": 0.5, "y": 0.4}}}}]})
res.append({"id": rid("scene_veilleuse_chambre"), "id_v1": "", "type": "scene", "group": ref("room_chambre", "room"),
            "metadata": {"name": "Veilleuse"}, "speed": 0.5, "auto_dynamic": False, "status": {"active": "inactive"},
            "recall": {}, "palette": {"color": [], "dimming": [], "color_temperature": [], "effects": []},
            "actions": [{"target": ref("lamp_chambre/light0", "light"),
                         "action": {"on": {"on": True}, "dimming": {"brightness": 1.0},
                                    "color_temperature": {"mirek": 447}}}]})

# Smart scene (time-based, e.g. "Lumière naturelle"): exposed by HA as a scene with is_active
res.append({"id": rid("smart_naturelle"), "type": "smart_scene", "metadata": {"name": "Lumière naturelle"},
            "group": ref("room_salon", "room"), "state": "inactive",
            "active_timeslot": {"timeslot_id": 0, "weekday": "monday"},
            "week_timeslots": [{"timeslots": [{"start_time": {"kind": "time", "time": {"hour": 7, "minute": 0,
                                                                                     "second": 0}},
                                               "target": ref("scene_lecture", "scene")}],
                                "recurrence": ["monday", "tuesday", "wednesday", "thursday", "friday",
                                               "saturday", "sunday"]}]})

# Behaviors, real format observed on a bridge (2026-11-30): buttons keyed by button id, per-button
# "where" or a top-level one, actions all_off / dim_up / dim_down / do_nothing / last_on,
# recall_single_extended, time_based_extended (slots by start time), scene_cycle_extended.
def script(key, name, category):
    res.append({"id": rid(key), "type": "behavior_script", "configuration_schema": {},
                "metadata": {"name": name, "category": category}, "version": "0.0.1", "description": name,
                "trigger_schema": {}, "state_schema": {}, "supported_features": [], "max_number_instances": None})


def instance(key, name, script_key, configuration, enabled=True, status="running"):
    res.append({"id": rid(key), "type": "behavior_instance", "script_id": rid(script_key), "enabled": enabled,
                "status": status, "last_error": "", "metadata": {"name": name},
                "configuration": configuration, "dependees": []})


def recall(scene_key):
    return {"action": {"recall": ref(scene_key, "scene")}}


script("script_accessories", "Hue Accessories", "accessory")
script("script_motion", "Motion Sensor", "accessory")
script("script_wakeup", "Basic wake up routine", "automation")

instance("bi_dimmer", "Hue dimmer switch salon", "script_accessories", {
    "device": ref("dimmer_salon", "device"), "model_id": "RWL021",
    "where": [{"group": ref("room_salon", "room")}],
    "buttons": {
        rid("dimmer_salon/button0"): {
            "on_long_press": {"action": "do_nothing"},
            "on_short_release": {"time_based_extended": {"slots": [
                {"actions": [recall("scene_lecture")], "start_time": {"hour": 7, "minute": 0}},
                {"actions": [recall("scene_lecture")], "start_time": {"hour": 23, "minute": 0}}],
                "with_off": {"enabled": False}}}},
        rid("dimmer_salon/button1"): {"on_repeat": {"action": "dim_up"}},
        rid("dimmer_salon/button2"): {"on_repeat": {"action": "dim_down"}},
        rid("dimmer_salon/button3"): {"on_long_press": {"action": "do_nothing"},
                                      "on_short_release": {"action": "all_off"}}}})

chambre = [{"group": ref("room_chambre", "room")}]
instance("bi_tap", "Tap chambre", "script_accessories", {
    "device": ref("tap_chambre", "device"), "model_id": "ZGPSWITCH",
    "buttons": {
        rid("tap_chambre/button0"): {"on_short_release": {"action": "all_off"}, "where": chambre},
        rid("tap_chambre/button1"): {"on_short_release": {"recall_single_extended": {
            "actions": [recall("scene_tropical")], "with_off": {"enabled": True}}}, "where": chambre},
        rid("tap_chambre/button2"): {"on_short_release": {"scene_cycle_extended": {
            "slots": [[recall("scene_tropical")], [recall("scene_veilleuse_chambre")]],
            "with_off": {"enabled": False}}}, "where": chambre},
        rid("tap_chambre/button3"): {"on_short_release": {"recall_single_extended": {
            "actions": [{"action": "last_on"}], "with_off": {"enabled": False}}}, "where": chambre}}})

instance("bi_motion", "Capteur couloir", "script_motion", {
    "source": ref("motion_couloir", "device"),
    "settings": {"daylight_sensitivity": {"dark_threshold": 13000, "offset": 7000}},
    "where": [{"group": ref("room_couloir", "room")}],
    "when": {"timeslots": [
        {"start_time": {"time": {"hour": 8, "minute": 0}, "type": "time"},
         "on_motion": {"recall_single": [recall("scene_lecture")]},
         "on_no_motion": {"after": {"minutes": 3}, "recall_single": [{"action": "all_off"}]}},
        {"start_time": {"time": {"hour": 23, "minute": 0}, "type": "time"},
         "on_motion": {"recall_single": [recall("scene_veilleuse_chambre")]},
         "on_no_motion": {"after": {"minutes": 2}, "recall_single": [{"action": "all_off"}]}}]}})

# Hue automation (wake-up), exposed by HA only as an on/off switch; not tied to any accessory
instance("bi_reveil", "Réveil", "script_wakeup", {
    "end_brightness": 100.0, "fade_in_duration": {"seconds": 900}, "style": "sunrise",
    "turn_lights_off_after": {"seconds": 7200},
    "when": {"recurrence_days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
             "time_point": {"time": {"hour": 7, "minute": 30}, "type": "time"}},
    "where": chambre}, enabled=False, status="disabled")

out = Path(__file__).with_name("hue_v2_resources.json")
out.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"{len(res)} resources -> {out}")
