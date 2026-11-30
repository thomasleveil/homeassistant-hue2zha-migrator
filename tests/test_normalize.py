import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "normalize", Path(__file__).parents[1] / "custom_components/hue2zha/normalize.py")
normalize_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(normalize_mod)

DEV = lambda i, name, model, services: {"id": i, "type": "device", "metadata": {"name": name},
    "product_data": {"model_id": model}, "services": [{"rid": s[1], "rtype": s[0]} for s in services]}
RESOURCES = [
    DEV("d-lamp", "Canapé", "LCT001", [("light", "l1"), ("zigbee_connectivity", "z1")]),
    DEV("d-sw", "Switch", "RWL021", [("button", "b1"), ("device_power", "p1"), ("zigbee_connectivity", "z2")]),
    DEV("d-tap", "Tap", "ZGPSWITCH", [("button", "b2")]),
    {"id": "l1", "type": "light", "owner": {"rid": "d-lamp", "rtype": "device"}, "metadata": {"name": "Canapé"}},
    {"id": "z1", "type": "zigbee_connectivity", "owner": {"rid": "d-lamp", "rtype": "device"},
     "mac_address": "00:17:88:01:bb:00:00:01", "status": "connected"},
    {"id": "z2", "type": "zigbee_connectivity", "owner": {"rid": "d-sw", "rtype": "device"},
     "mac_address": "00:17:88:01:bb:00:00:02", "status": "connected"},
    {"id": "p1", "type": "device_power", "owner": {"rid": "d-sw", "rtype": "device"},
     "power_state": {"battery_level": 80}},
    {"id": "b1", "type": "button", "owner": {"rid": "d-sw", "rtype": "device"}},
    {"id": "r1", "type": "room", "metadata": {"name": "Salon"},
     "children": [{"rid": "d-lamp", "rtype": "device"}, {"rid": "d-sw", "rtype": "device"}]},
    {"id": "s1", "type": "scene", "metadata": {"name": "Lecture"}, "group": {"rid": "r1", "rtype": "room"},
     "actions": [{"target": {"rid": "l1", "rtype": "light"},
                  "action": {"on": {"on": True}, "dimming": {"brightness": 80.0},
                             "color_temperature": {"mirek": 300}}}]},
    {"id": "bi1", "type": "behavior_instance", "metadata": {"name": "Switch Salon"}, "enabled": True,
     "script_id": "x", "configuration": {"device": {"rid": "d-sw", "rtype": "device"},
                                         "where": [{"group": {"rid": "r1", "rtype": "room"}}],
                                         "buttons": {"b1": {"on_short_release": {"action": "all_off"}}}},
     "application_key": "SECRET"},
]


def test_normalize_roles_rooms_scenes_switches():
    norm = normalize_mod.normalize(normalize_mod.strip_secrets(RESOURCES))
    devs = {d["id"]: d for d in norm["devices"]}
    assert devs["d-lamp"]["role"] == "router" and devs["d-lamp"]["room"] == "Salon"
    assert devs["d-sw"]["role"] == "end_device"
    assert devs["d-tap"]["role"] == "non_zigbee"
    assert norm["scenes"][0]["actions"][0] == {
        "light": "l1", "light_name": "Canapé", "on": True, "brightness": 80.0,
        "mirek": 300, "xy": None, "has_gradient_or_effect": False}
    sw = next(s for s in norm["switches"] if s["device"] == "d-sw")
    assert sw["behavior"]["where"] == [{"type": "room", "name": "Salon"}]
    assert sw["buttons"] == [{"button": "b1", "control_id": None, "where": [{"type": "room", "name": "Salon"}],
                              "events": {"on_short_release": {"type": "all_off"}}}]


def test_strip_secrets():
    assert "SECRET" not in repr(normalize_mod.strip_secrets(RESOURCES))
