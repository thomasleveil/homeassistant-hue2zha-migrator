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
                battery=None, manufacturer="Signify Netherlands B.V.", product_name=None, gp=False) -> dict:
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
                                             "battery_state": "normal" if battery >= 15 else "critical"})
        for i, svc in enumerate(services, 1):
            if svc == "button":
                add("button", metadata={"control_id": i})
            elif svc == "motion":
                add("motion", sensitivity={"sensitivity": 2, "sensitivity_max": 2})
            elif svc != "bridge":
                add(svc, metadata={"name": name})
        if room:
            self.room(room)["children"].append({"rid": dev["id"], "rtype": "device"})
        return dev

    def light(self, name, room, *, model="LCT001", archetype="sultan_bulb", status="connected",
              manufacturer="Signify Netherlands B.V."):
        return self._device(name, model, archetype, services=["light"], room=room,
                            mac=self.mac(next(self._n)), status=status, manufacturer=manufacturer)

    def plug(self, name, room):
        return self._device(name, "LOM002", "plug", services=["light"], room=room, mac=self.mac(next(self._n)))

    def dimmer(self, name, room, battery=80):
        return self._device(name, "RWL021", "unknown_archetype", services=["button"] * 4, room=room,
                            mac=self.mac(next(self._n)), battery=battery)

    def button(self, name, room, battery=80, manufacturer="Signify Netherlands B.V."):
        return self._device(name, "ROM001", "unknown_archetype", services=["button"], room=room,
                            mac=self.mac(next(self._n)), battery=battery, manufacturer=manufacturer)

    def motion(self, name, room, battery=80):
        return self._device(name, "SML001", "unknown_archetype", services=["motion"], room=room,
                            mac=self.mac(next(self._n)), battery=battery)

    def tap(self, name, room):
        return self._device(name, "ZGPSWITCH", "unknown_archetype", services=["button"] * 4, room=room,
                            mac=f"00:00:00:00:00:f{self.bridge}:00:{next(self._n):02x}", gp=True)
