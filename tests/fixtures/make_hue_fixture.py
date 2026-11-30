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
            "type": "motion"})
# Zigbee Green Power (no zigbee_connectivity, no battery)
# Real bridge (2026-11-30): Taps own a zgp_connectivity resource (source_id), no zigbee_connectivity.
device("tap_chambre", "Tap chambre", "ZGPSWITCH", "Hue tap switch",
       [("button", i) for i in range(4)] + [("zgp_connectivity", 0)])
res.append({"id": rid("tap_chambre/zgp_connectivity0"), "id_v1": "", "owner": ref("tap_chambre", "device"),
            "status": "connected", "source_id": "aa:00:00:01", "type": "zgp_connectivity"})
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

# Scenes
res.append({"id": rid("scene_lecture"), "id_v1": "", "type": "scene", "group": ref("room_salon", "room"),
            "metadata": {"name": "Lecture"}, "speed": 0.5, "auto_dynamic": False, "status": {"active": "inactive"},
            "palette": {"color": [], "dimming": [], "color_temperature": []},
            "actions": [{"target": ref("lamp_salon/light0", "light"),
                         "action": {"on": {"on": True}, "dimming": {"brightness": 80.0},
                                    "color_temperature": {"mirek": 300}}},
                        {"target": ref("plug_tv/light0", "light"), "action": {"on": {"on": False}}}]})
res.append({"id": rid("scene_tropical"), "id_v1": "", "type": "scene", "group": ref("room_chambre", "room"),
            "metadata": {"name": "Crépuscule tropical"}, "speed": 0.6, "auto_dynamic": True,
            "status": {"active": "inactive"},
            "palette": {"color": [{"color": {"xy": {"x": 0.5, "y": 0.4}}, "dimming": {"brightness": 70.0}}],
                        "dimming": [], "color_temperature": []},
            "actions": [{"target": ref("lamp_chambre/light0", "light"),
                         "action": {"on": {"on": True}, "dimming": {"brightness": 40.0},
                                    "color": {"xy": {"x": 0.5, "y": 0.4}}}}]})

# Smart scene (time-based, e.g. "Lumière naturelle"): exposed by HA as a scene with is_active
res.append({"id": rid("smart_naturelle"), "type": "smart_scene", "metadata": {"name": "Lumière naturelle"},
            "group": ref("room_salon", "room"), "state": "inactive",
            "active_timeslot": {"timeslot_id": 0, "weekday": "monday"},
            "week_timeslots": [{"timeslots": [{"start_time": {"kind": "time", "time": {"hour": 7, "minute": 0,
                                                                                     "second": 0}},
                                               "target": ref("scene_lecture", "scene")}],
                                "recurrence": ["monday", "tuesday", "wednesday", "thursday", "friday",
                                               "saturday", "sunday"]}]})

# Behaviors: which switch drives which room (format as seen in the Hue API)
res.append({"id": rid("script_switch"), "type": "behavior_script", "configuration_schema": {},
            "metadata": {"name": "Hue dimmer switch", "category": "accessory"}, "version": "0.0.1",
            "description": "Dimmer switch behavior", "trigger_schema": {}, "state_schema": {},
            "supported_features": [], "max_number_instances": None})
res.append({"id": rid("bi_dimmer"), "type": "behavior_instance", "script_id": rid("script_switch"),
            "enabled": True, "status": "running", "last_error": "", "metadata": {"name": "Interrupteur salon"},
            "configuration": {"device": ref("dimmer_salon", "device"),
                              "buttons": {rid("dimmer_salon/button0"): {
                                  "on_short_release": {"recall_single": [
                                      {"action": {"recall": ref("scene_lecture", "scene")}}]},
                                  "where": [{"group": ref("room_salon", "room")}]}},
                              "where": [{"group": ref("room_salon", "room")}]},
            "dependees": [{"target": ref("room_salon", "room"), "level": "critical", "type": "ResourceDependee"}]})
res.append({"id": rid("bi_tap"), "type": "behavior_instance", "script_id": rid("script_switch"),
            "enabled": True, "status": "running", "last_error": "", "metadata": {"name": "Tap chambre"},
            "configuration": {"device": ref("tap_chambre", "device"),
                              "where": [{"group": ref("room_chambre", "room")}]}, "dependees": []})

# Hue automation (wake-up), exposed by HA only as an on/off switch; not tied to any accessory
res.append({"id": rid("script_wakeup"), "type": "behavior_script", "configuration_schema": {},
            "metadata": {"name": "Wake up", "category": "automation"}, "version": "0.0.1",
            "description": "Wake up with light", "trigger_schema": {}, "state_schema": {},
            "supported_features": [], "max_number_instances": None})
res.append({"id": rid("bi_reveil"), "type": "behavior_instance", "script_id": rid("script_wakeup"),
            "enabled": False, "status": "disabled", "last_error": "", "metadata": {"name": "Réveil"},
            "configuration": {"when": {"time_point": {"type": "time", "time": {"hour": 7, "minute": 0}}},
                              "where": [{"group": ref("room_chambre", "room")}], "fade_in_duration": {"seconds": 900}},
            "dependees": []})

out = Path(__file__).with_name("hue_v2_resources.json")
out.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"{len(res)} resources -> {out}")
