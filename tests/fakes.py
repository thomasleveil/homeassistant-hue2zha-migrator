"""In-memory fakes of the three ports (custom_components/hue2zha/ports.py), for any test.

    ha = FakeHomeAssistant()
    zha = FakeZha(ha)            # ZHA devices live in the Home Assistant registry, as in the real thing
    hue = FakeHue()
    backend = HABackend.from_ports(hue=hue, zha=zha, ha=ha, backup=None)

Arrange with the `add_*` / `set_*` / `join` helpers; every action lands in `ha.calls` as
(domain, service, data), the way `async_mock_service` records them. tests/test_ports_contract.py holds each
fake to the behaviour of its real adapter. Deliberately not simulated: loading automations at reload (a
saved automation gets no entity or state) and Zigbee radio timing.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

HUE_LIGHT_ENDPOINT = 11


@dataclass(frozen=True)
class FakeDevice:
    id: str
    name: str | None = None
    name_by_user: str | None = None
    area_id: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    zha_mac: str | None = None  # in ZHA under this address
    hue_id: str | None = None  # Hue integration device (v2 device id)


@dataclass(frozen=True)
class FakeEntity:
    entity_id: str
    device_id: str | None = None
    platform: str = "zha"
    unique_id: str | None = None
    translation_key: str | None = None
    device_class: str | None = None
    original_device_class: str | None = None
    entity_category: str | None = None

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]


@dataclass(frozen=True)
class FakeState:
    state: str
    attributes: Mapping[str, Any] = field(default_factory=dict)


class FakeHomeAssistant:
    """Registries, states, automations.yaml / scenes.yaml and actions, in dicts."""

    def __init__(self) -> None:
        self.devices: dict[str, FakeDevice] = {}
        self.entities: dict[str, FakeEntity] = {}  # entity_id -> entry, registry order
        self.areas: dict[str, str] = {}  # area id -> name
        self.states: dict[str, FakeState] = {}
        self.files: dict[str, list[dict]] = {}  # "automations.yaml" -> its list
        self.calls: list[tuple[str, str, dict]] = []

    # arrange
    def add_area(self, name: str) -> str:
        area_id = f"area_{len(self.areas) + 1}"
        self.areas[area_id] = name
        return area_id

    def add_device(self, **fields: Any) -> FakeDevice:
        device = FakeDevice(id=f"device_{len(self.devices) + 1}", **fields)
        self.devices[device.id] = device
        return device

    def add_entity(self, entity_id: str, **fields: Any) -> FakeEntity:
        assert entity_id not in self.entities, f"{entity_id} already registered"
        entity = FakeEntity(entity_id, **fields)
        self.entities[entity_id] = entity
        return entity

    def set_state(self, entity_id: str, state: str, attributes: Mapping[str, Any] | None = None) -> None:
        self.states[entity_id] = FakeState(state, dict(attributes or {}))

    # registries
    def hue_device(self, hue_device_id: str) -> FakeDevice | None:
        return next((d for d in self.devices.values() if d.hue_id == hue_device_id), None)

    def device_entities(self, device_id: str) -> list[FakeEntity]:
        return [e for e in self.entities.values() if e.device_id == device_id]

    def entity(self, entity_id: str) -> FakeEntity | None:
        return self.entities.get(entity_id)

    def entity_id_for(self, domain: str, platform: str, unique_id: str) -> str | None:
        return next((e.entity_id for e in self.entities.values()
                     if e.domain == domain and e.platform == platform and e.unique_id == unique_id), None)

    def automation_entities(self) -> dict[str, str]:
        return {e.unique_id: e.entity_id for e in self.entities.values()
                if e.domain == "automation" and e.platform == "automation"}

    def area_name(self, area_id: str) -> str | None:
        return self.areas.get(area_id)

    def area_id_by_name(self, name: str) -> str | None:
        """Matched as the area registry does: case and spaces ignored."""
        key = name.casefold().replace(" ", "")
        return next((i for i, n in self.areas.items() if n.casefold().replace(" ", "") == key), None)

    def update_device(self, device_id: str, **changes: Any) -> None:
        self.devices[device_id] = replace(self.devices[device_id], **changes)

    def rename_entity(self, entity_id: str, new_entity_id: str) -> None:
        assert new_entity_id not in self.entities, f"{new_entity_id} is taken"
        self.entities = {(new_entity_id if k == entity_id else k): (replace(e, entity_id=new_entity_id)
                                                                    if k == entity_id else e)
                         for k, e in self.entities.items()}

    # states
    def state(self, entity_id: str) -> FakeState | None:
        return self.states.get(entity_id)

    def entity_ids_with_state(self, domains: Iterable[str]) -> set[str]:
        wanted = set(domains)
        return {eid for eid in self.states if eid.split(".", 1)[0] in wanted}

    # YAML configuration
    async def automations(self) -> list[dict]:
        return copy.deepcopy(self.files.get("automations.yaml", []))

    async def scenes(self) -> list[dict]:
        return copy.deepcopy(self.files.get("scenes.yaml", []))

    async def save_automations(self, configs: list[dict]) -> None:
        self._write_by_id("automations.yaml", configs)
        self.calls.append(("automation", "reload", {}))

    async def save_scenes(self, scenes: list[dict]) -> None:
        self._write_by_id("scenes.yaml", scenes)
        self.calls.append(("scene", "reload", {}))

    def _write_by_id(self, name: str, configs: list[dict]) -> None:
        current = self.files.setdefault(name, [])
        for cfg in copy.deepcopy(configs):
            idx = next((i for i, a in enumerate(current) if a.get("id") == cfg["id"]), None)
            if idx is None:
                current.append(cfg)
            else:
                current[idx] = cfg

    # actions
    async def turn_off_automation(self, entity_id: str) -> None:
        self.calls.append(("automation", "turn_off", {"entity_id": entity_id}))

    async def select_option(self, entity_id: str, option: str) -> None:
        self.calls.append(("select", "select_option", {"entity_id": entity_id, "option": option}))

    async def set_light(self, entity_id: str, on: bool, attributes: Mapping[str, Any]) -> None:
        self.calls.append(("light", "turn_on" if on else "turn_off", {"entity_id": entity_id} | dict(attributes)))


class FakeZha:
    """ZHA over a FakeHomeAssistant: a device is in ZHA when its registry entry has a `zha_mac`."""

    def __init__(self, ha: FakeHomeAssistant) -> None:
        self.ha = ha
        self.endpoints: dict[tuple[str, int], int] = {}  # (mac, cluster) -> endpoint; else 11
        self.attributes: dict[tuple[str, int, int, int], Any] = {}  # what the device answers to a read
        self.channel: int | None = None  # the network's Zigbee channel (None: ZHA not running)

    # arrange
    def join(self, mac: str, entities: Iterable[str] = (), **fields: Any) -> FakeDevice:
        """The device joins ZHA: registered under its address, with these entities (entity ids)."""
        device = self.ha.add_device(zha_mac=mac, **fields)
        for entity_id in entities:
            self.ha.add_entity(entity_id, device_id=device.id, unique_id=f"{mac}-{entity_id}")
        return device

    # port
    async def open_pairing(self, duration: int, *, device: str | None) -> None:
        self.ha.calls.append(("zha", "permit", {"duration": duration}))

    def device(self, mac: str) -> FakeDevice | None:
        return next((d for d in self.ha.devices.values() if d.zha_mac == mac), None)

    def device_ids_by_mac(self) -> dict[str, str]:
        return {d.zha_mac.lower(): d.id for d in self.ha.devices.values() if d.zha_mac}

    def network_channel(self) -> int | None:
        return self.channel or None

    async def wait_ready(self, mac: str, timeout: float) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while not self._ready(mac):
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(0.001)
        return True

    def _ready(self, mac: str) -> bool:
        device = self.device(mac)
        return device is not None and bool(self.ha.device_entities(device.id))

    def cluster_endpoint(self, mac: str, cluster_id: int) -> int:
        return self.endpoints.get((mac, cluster_id), HUE_LIGHT_ENDPOINT)

    async def write_attribute(self, mac: str, endpoint: int, cluster_id: int, attribute: int, value: Any, *,
                              device: str | None) -> None:
        self.ha.calls.append(("zha", "set_zigbee_cluster_attribute",
                              {"ieee": mac, "endpoint_id": endpoint, "cluster_id": cluster_id,
                               "cluster_type": "in", "attribute": attribute, "value": value}))
        if self.device(mac) is not None:
            self.attributes[(mac, endpoint, cluster_id, attribute)] = value

    async def read_attribute(self, mac: str, endpoint: int, cluster_id: int, attribute: int) -> Any:
        if self.device(mac) is None:
            return None
        return self.attributes.get((mac, endpoint, cluster_id, attribute))


class FakeHue:
    """Hue bridges as {bridge: {hue_device_id: zigbee connectivity status or None}}."""

    def __init__(self) -> None:
        self.bridges: dict[str, dict[str, str | None]] = {}
        self.deleted: list[tuple[str, str]] = []

    # arrange
    def add_device(self, bridge: str, hue_device_id: str, connectivity: str | None = "connected") -> None:
        self.bridges.setdefault(bridge, {})[hue_device_id] = connectivity

    # port
    async def has_device(self, bridge: str, hue_device_id: str) -> bool:
        return hue_device_id in self.bridges[bridge]

    async def is_reachable(self, bridge: str, hue_device_id: str) -> bool:
        return self.bridges[bridge].get(hue_device_id) in (None, "connected")

    async def delete_device(self, bridge: str, hue_device_id: str) -> None:
        self.bridges[bridge].pop(hue_device_id, None)
        self.deleted.append((bridge, hue_device_id))
