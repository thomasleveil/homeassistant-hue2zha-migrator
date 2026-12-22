"""Small builder of fake Hue CLIP v2 resource lists, for homes of any shape (pure tests).

All MACs are fake (00:17:88:01:f<bridge>:…). Only the fields read by normalize() are produced.
"""

from __future__ import annotations

import itertools
import uuid


class HueHome:
    def __init__(self, bridge: int = 0) -> None:
        self.bridge = bridge
        self._n = itertools.count(1)
        self.resources: list[dict] = []
        self.rooms: dict[str, dict] = {}
        self._device("Hue Bridge", "BSB002", "bridge", services=["bridge"], room=None)

    def _id(self) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_OID, f"hue2zha-test-{self.bridge}-{next(self._n)}"))

    def mac(self, i: int) -> str:
        return f"00:17:88:01:f{self.bridge}:00:00:{i:02x}"

    def room(self, name: str) -> dict:
        if name not in self.rooms:
            r = {"id": self._id(), "type": "room", "metadata": {"name": name, "archetype": "other"},
                 "children": []}
            self.rooms[name] = r
            self.resources.append(r)
        return self.rooms[name]

    def _device(self, name, model, archetype, *, services, room, mac=None, status="connected",
                battery=None, manufacturer="Signify Netherlands B.V.", product_name=None, gp=False,
                powerup=None) -> dict:
        dev = {"id": self._id(), "type": "device", "metadata": {"name": name, "archetype": archetype},
               "product_data": {"model_id": model, "manufacturer_name": manufacturer,
                                "product_name": product_name or model, "product_archetype": archetype},
               "services": []}
        self.resources.append(dev)

        def add(rtype: str, **fields) -> dict:
            res = {"id": self._id(), "type": rtype, "owner": {"rid": dev["id"], "rtype": "device"}, **fields}
            self.resources.append(res)
            dev["services"].append({"rid": res["id"], "rtype": rtype})
            return res

        if gp:
            add("zgp_connectivity", status="unidirectional_incoming", source_id=mac)
        elif mac:
            add("zigbee_connectivity", mac_address=mac, status=status)
        if battery is not None:
            add("device_power", power_state={"battery_level": battery,
                                             "battery_state": "normal" if battery >= 5 else "critical"})
        for i, svc in enumerate(services, 1):
            if svc == "button":
                add("button", metadata={"control_id": i})
            elif svc == "motion":
                add("motion", sensitivity={"sensitivity": 2, "sensitivity_max": 2})
            elif svc == "light":
                add("light", metadata={"name": name}, powerup=powerup or {"preset": "safety", "configured": True,
                    "on": {"mode": "on", "on": {"on": True}},
                    "dimming": {"mode": "dimming", "dimming": {"brightness": 100.0}},
                    "color": {"mode": "color_temperature", "color_temperature": {"mirek": 366}}})
            elif svc != "bridge":
                add(svc, metadata={"name": name})
        if room:
            self.room(room)["children"].append({"rid": dev["id"], "rtype": "device"})
        return dev

    def light(self, name, room, *, model="LCT001", archetype="sultan_bulb", status="connected",
              manufacturer="Signify Netherlands B.V.", powerup=None):
        return self._device(name, model, archetype, services=["light"], room=room,
                            mac=self.mac(next(self._n)), status=status, manufacturer=manufacturer, powerup=powerup)

    def plug(self, name, room):
        return self._device(name, "LOM002", "plug", services=["light"], room=room, mac=self.mac(next(self._n)))

    def dimmer(self, name, room, battery=80):
        return self._device(name, "RWL021", "unknown_archetype", services=["button"] * 4, room=room,
                            mac=self.mac(next(self._n)), battery=battery)

    def button(self, name, room, battery=80, manufacturer="Signify Netherlands B.V."):
        return self._device(name, "ROM001", "unknown_archetype", services=["button"], room=room,
                            mac=self.mac(next(self._n)), battery=battery, manufacturer=manufacturer)

    def tap_dial(self, name, room, battery=80):
        """A Hue tap dial switch (RDM002): four buttons and a rotary dial."""
        return self._device(name, "RDM002", "unknown_archetype", services=["button"] * 4 + ["relative_rotary"],
                            room=room, mac=self.mac(next(self._n)), battery=battery)

    def motion(self, name, room, battery=80):
        return self._device(name, "SML001", "unknown_archetype", services=["motion"], room=room,
                            mac=self.mac(next(self._n)), battery=battery)

    def tap(self, name, room, *, source_id=None):
        """A Hue Tap; its source id is in the range of the zha-quirks Hue Tap quirk (0x00400000-0x004FFFFF),
        written the way the bridge writes it: four zero bytes, then the 32-bit id, most significant first."""
        return self._device(name, "ZGPSWITCH", "unknown_archetype", services=["button"] * 4, room=room,
                            mac=source_id or f"00:00:00:00:00:4{self.bridge}:00:{next(self._n):02x}", gp=True)

    def gp_switch(self, name, room, *, model="FOHSWITCH", manufacturer="PhilipsFoH"):
        """A Green Power switch that is not a Hue Tap (Friends of Hue switch)."""
        return self._device(name, model, "unknown_archetype", services=["button"] * 4, room=room,
                            mac=f"00:00:00:00:01:7{self.bridge}:00:{next(self._n):02x}", gp=True,
                            manufacturer=manufacturer)

    # --- scenes and behaviors (shape observed on a real bridge, 2026-11-30) -------------------------
    def svc(self, dev: dict, rtype: str) -> list[dict]:
        ids = [s["rid"] for s in dev["services"] if s["rtype"] == rtype]
        return [r for r in self.resources if r["id"] in ids]

    def zone(self, name: str, lights: list[dict]) -> dict:
        z = {"id": self._id(), "type": "zone", "metadata": {"name": name},
             "children": [{"rid": self.svc(d, "light")[0]["id"], "rtype": "light"} for d in lights]}
        self.resources.append(z)
        return z

    def scene(self, name: str, room: str, states: list[tuple[dict, dict]]) -> dict:
        """states: [(light device, {"on": bool, "brightness": %, "mirek": int, "xy": (x, y)})]"""
        actions = []
        for dev, st in states:
            a = {"on": {"on": st.get("on", True)}}
            if "brightness" in st:
                a["dimming"] = {"brightness": st["brightness"]}
            if "mirek" in st:
                a["color_temperature"] = {"mirek": st["mirek"]}
            if "xy" in st:
                a["color"] = {"xy": {"x": st["xy"][0], "y": st["xy"][1]}}
            actions.append({"target": {"rid": self.svc(dev, "light")[0]["id"], "rtype": "light"}, "action": a})
        sc = {"id": self._id(), "type": "scene", "metadata": {"name": name},
              "group": {"rid": self.room(room)["id"], "rtype": "room"}, "actions": actions}
        self.resources.append(sc)
        return sc

    def button_behavior(self, name: str, dev: dict, where: list[dict], *, slots: list[tuple[int, int, list[dict]]],
                        with_off: bool = True, repeat: str | None = "dim_alternate", control_id: int = 1) -> dict:
        btn = next(b for b in self.svc(dev, "button") if b["metadata"]["control_id"] == control_id)
        cfg: dict = {"on_short_release": {"time_based_extended": {"slots": [
            {"start_time": {"hour": h, "minute": m},
             "actions": [{"action": {"recall": {"rid": sc["id"], "rtype": "scene"}}} for sc in scenes]}
            for h, m, scenes in slots], "with_off": {"enabled": with_off}}},
            "where": [{"group": {"rid": g["id"], "rtype": g["type"]}} for g in where]}
        if repeat:
            cfg["on_repeat"] = {"action": repeat}
        b = {"id": self._id(), "type": "behavior_instance", "script_id": "67d9395b-4403-42cc-b5f0-740b699d67c6",
             "enabled": True, "metadata": {"name": name}, "status": "running",
             "configuration": {"buttons": {btn["id"]: cfg}, "device": {"rid": dev["id"], "rtype": "device"},
                               "model_id": dev["product_data"]["model_id"]}}
        self.resources.append(b)
        return b

    def motion_behavior(self, name: str, dev: dict, where: list[dict], *, slots: list[tuple[int, int, dict, int]],
                        dark_threshold: int | None = None) -> dict:
        cfg = {"source": {"rid": dev["id"], "rtype": "device"},
               "where": [{"group": {"rid": g["id"], "rtype": g["type"]}} for g in where],
               "when": {"timeslots": [
                   {"start_time": {"type": "time", "time": {"hour": h, "minute": m}},
                    "on_motion": {"recall_single": [{"action": {"recall": {"rid": sc["id"], "rtype": "scene"}}}]},
                    "on_no_motion": {"after": {"minutes": after}, "recall_single": [{"action": "all_off"}]}}
                   for h, m, sc, after in slots]}}
        if dark_threshold is not None:
            cfg["settings"] = {"daylight_sensitivity": {"dark_threshold": dark_threshold, "offset": 7000}}
        b = {"id": self._id(), "type": "behavior_instance", "script_id": "bba79770-19f1-11ec-9621-0242ac130002",
             "enabled": True, "metadata": {"name": name}, "status": "running", "configuration": cfg}
        self.resources.append(b)
        return b

    # --- raw behaviors, in the exact shapes of a real bridge backup (2026-12-01) --------------------
    @staticmethod
    def recall(sc: dict) -> dict:
        return {"action": {"recall": {"rid": sc["id"], "rtype": sc["type"]}}}

    @staticmethod
    def slots(*slots: tuple[int, int, list[dict]]) -> list[dict]:
        return [{"actions": [HueHome.recall(s) for s in scenes], "start_time": {"hour": h, "minute": m}} for h, m, scenes in slots]

    @staticmethod
    def where(*groups: dict) -> list[dict]:
        return [{"group": {"rid": g["id"], "rtype": g["type"]}} for g in groups]

    def accessory(self, name: str, dev: dict, buttons: dict[int, dict], *, where: list[dict] | None = None,
                  enabled: bool = True) -> dict:
        """Hue Accessories behavior; `buttons` by control_id, each with the raw Hue event configs."""
        by_cid = {b["metadata"]["control_id"]: b["id"] for b in self.svc(dev, "button")}
        cfg: dict = {"buttons": {by_cid[cid]: bc for cid, bc in buttons.items()},
                     "device": {"rid": dev["id"], "rtype": "device"}, "model_id": dev["product_data"]["model_id"]}
        if where:
            cfg["where"] = where
        return self.raw_behavior(name, "67d9395b-4403-42cc-b5f0-740b699d67c6", cfg, enabled=enabled)

    def tap_switch(self, name: str, dev: dict, buttons: dict[int, dict], *, rotary: dict | None = None,
                   enabled: bool = True) -> dict:
        """"Tap Switch" behavior, the shape a real bridge gives a tap dial's rule (2026-12-21): the buttons are
        keys `button1`..`button4` (control_id N), not a `buttons` map keyed by button id, and the dial is a
        `rotary` key. `buttons` by control_id, each with its raw Hue event configs and its `where`."""
        cfg: dict = {f"button{cid}": bc for cid, bc in buttons.items()}
        cfg["device"] = {"rid": dev["id"], "rtype": "device"}
        if rotary is not None:
            cfg["rotary"] = rotary
        return self.raw_behavior(name, "f306f634-acdb-4dd6-bdf5-48dd626d667e", cfg, enabled=enabled)

    def raw_behavior(self, name: str, script_id: str, cfg: dict, *, enabled: bool = True) -> dict:
        b = {"id": self._id(), "type": "behavior_instance", "script_id": script_id, "enabled": enabled,
             "metadata": {"name": name}, "status": "running" if enabled else "disabled", "configuration": cfg}
        self.resources.append(b)
        return b

    def smart_scene(self, name: str, room: str, slots: list[tuple[str | int, int, dict]], transition_ms: int = 60000) -> dict:
        """slots: [(hour or "sunset", minute, scene)]"""
        ts = [{"start_time": {"kind": "sunset", "time": {"hour": 0, "minute": 0, "second": 0}} if h == "sunset"
               else {"kind": "time", "time": {"hour": h, "minute": m, "second": 0}},
               "target": {"rid": sc["id"], "rtype": "scene"}} for h, m, sc in slots]
        s = {"id": self._id(), "type": "smart_scene", "metadata": {"name": name},
             "group": {"rid": self.room(room)["id"], "rtype": "room"},
             "week_timeslots": [{"timeslots": ts, "recurrence": ["monday"]}], "transition_duration": transition_ms,
             "state": "inactive"}
        self.resources.append(s)
        return s

    def service_group(self, name: str, sensors: list[dict]) -> dict:
        children = []
        for dev in sensors:
            children += [{"rid": r["id"], "rtype": r["type"]} for r in self.svc(dev, "motion")]
        g = {"id": self._id(), "type": "service_group", "metadata": {"name": name}, "children": children, "services": []}
        self.resources.append(g)
        return g
