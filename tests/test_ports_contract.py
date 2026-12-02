"""Contract of the ports: every assertion runs twice, against the in-memory fake (tests/fakes.py) and against
the real adapter in the test Home Assistant (real registries, states and YAML files; actions recorded by
`async_mock_service`; Hue through a fake aiohue HTTP layer serving CLIP v2 shapes). A fake and its adapter
that drift apart fail here.

Each world offers the same arrange helpers (`add_area`, `add_device`, `add_entity`, `join`, `set_state`,
`put_file`) and the same view of the actions it received (`calls`)."""

from __future__ import annotations

import asyncio
import copy
from typing import Any

import pytest
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.hue2zha.adapters.home_assistant import HomeAssistantAdapter
from custom_components.hue2zha.adapters.hue import HueBridgeAdapter
from custom_components.hue2zha.adapters.zha import ZhaAdapter
from custom_components.hue2zha.backend import PERMIT_DURATION, HABackend

from .fakes import FakeHomeAssistant, FakeHue, FakeZha
from .test_dump import MAC_LAMP_SALON, home  # noqa: F401

MAC = "00:17:88:01:fe:00:00:01"
OTHER_MAC = "00:17:88:01:fe:00:00:02"
BRIDGES = ("b1", "b2")
ACTIONS = (("zha", "permit"), ("zha", "set_zigbee_cluster_attribute"), ("automation", "reload"),
           ("scene", "reload"), ("automation", "turn_off"), ("select", "select_option"),
           ("light", "turn_on"), ("light", "turn_off"))


# --- the two worlds -----------------------------------------------------------------------------------

class FakeWorld:
    def __init__(self) -> None:
        self.ha = FakeHomeAssistant()
        self.zha = FakeZha(self.ha)
        self.hue = FakeHue()
        for bridge in BRIDGES:
            self.hue.bridges[bridge] = {}

    def add_area(self, name: str) -> str:
        return self.ha.add_area(name)

    def add_device(self, **fields: Any) -> Any:
        return self.ha.add_device(**fields)

    def add_entity(self, entity_id: str, **fields: Any) -> Any:
        return self.ha.add_entity(entity_id, **fields)

    def join(self, mac: str, entities: tuple[str, ...] = (), **fields: Any) -> Any:
        return self.zha.join(mac, entities, **fields)

    def set_state(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self.ha.set_state(entity_id, state, attributes)

    def put_file(self, name: str, items: list[dict]) -> None:
        self.ha.files[name] = copy.deepcopy(items)

    def hue_device(self, bridge: str, hue_device_id: str, connectivity: str | None = "connected") -> None:
        self.hue.add_device(bridge, hue_device_id, connectivity)

    def set_zha_channel(self, channel: int) -> None:
        self.zha.channel = channel

    def calls(self, domain: str, service: str) -> list[dict]:
        return [data for d, s, data in self.ha.calls if (d, s) == (domain, service)]


class FakeAiohue:
    """The HTTP layer of an aiohue HueBridgeV2: CLIP v2 resources in a list, GET by type and device DELETE."""

    def __init__(self) -> None:
        self.resources: list[dict] = []

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        if method.lower() == "get":
            rtype = path.removeprefix("clip/v2/resource/")
            return [copy.deepcopy(r) for r in self.resources if r["type"] == rtype]
        if method.lower() == "delete" and path.startswith("clip/v2/resource/device/"):
            device_id = path.removeprefix("clip/v2/resource/device/")
            self.resources = [r for r in self.resources
                              if r["id"] != device_id and (r.get("owner") or {}).get("rid") != device_id]
            return [{"rid": device_id, "rtype": "device"}]
        raise AssertionError(f"unexpected bridge request: {method} {path}")


class RealWorld:
    def __init__(self, hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch | None = None) -> None:
        self.hass = hass
        self.monkeypatch = monkeypatch
        self.entries = {}
        for domain in ("zha", "hue", "other"):
            self.entries[domain] = MockConfigEntry(domain=domain, title=domain)
            self.entries[domain].add_to_hass(hass)
        self.mocks = {action: async_mock_service(hass, *action) for action in ACTIONS}
        self.clients = {bridge: FakeAiohue() for bridge in BRIDGES}
        self.ha = HomeAssistantAdapter(hass)
        self.zha = ZhaAdapter(hass)
        self.hue = HueBridgeAdapter(self.clients)

    def add_area(self, name: str) -> str:
        return ar.async_get(self.hass).async_create(name).id

    def add_device(self, *, zha_mac: str | None = None, hue_id: str | None = None, name_by_user: str | None = None,
                   area_id: str | None = None, **fields: Any) -> dr.DeviceEntry:
        dev_reg = dr.async_get(self.hass)
        if zha_mac:
            where = {"config_entry_id": self.entries["zha"].entry_id, "connections": {(dr.CONNECTION_ZIGBEE, zha_mac)}}
        elif hue_id:
            where = {"config_entry_id": self.entries["hue"].entry_id, "identifiers": {("hue", hue_id)}}
        else:
            where = {"config_entry_id": self.entries["other"].entry_id, "identifiers": {("other", str(len(dev_reg.devices)))}}
        device = dev_reg.async_get_or_create(**where, **fields)
        if name_by_user or area_id:
            device = dev_reg.async_update_device(device.id, name_by_user=name_by_user, area_id=area_id)
        return device

    def add_entity(self, entity_id: str, *, platform: str = "zha", unique_id: str | None = None,
                   device_class: str | None = None, **fields: Any) -> er.RegistryEntry:
        domain, object_id = entity_id.split(".", 1)
        reg = er.async_get(self.hass)
        entry = reg.async_get_or_create(domain, platform, unique_id or entity_id, suggested_object_id=object_id, **fields)
        if device_class:
            entry = reg.async_update_entity(entry.entity_id, device_class=device_class)
        assert entry.entity_id == entity_id
        return entry

    def join(self, mac: str, entities: tuple[str, ...] = (), **fields: Any) -> dr.DeviceEntry:
        device = self.add_device(zha_mac=mac, **fields)
        for entity_id in entities:
            self.add_entity(entity_id, device_id=device.id, unique_id=f"{mac}-{entity_id}")
        return device

    def set_state(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self.hass.states.async_set(entity_id, state, attributes)

    def put_file(self, name: str, items: list[dict]) -> None:
        with open(self.hass.config.path(name), "w", encoding="utf-8") as f:
            yaml.safe_dump(items, f, allow_unicode=True)

    def hue_device(self, bridge: str, hue_device_id: str, connectivity: str | None = "connected") -> None:
        client = self.clients[bridge]
        client.resources.append({"id": hue_device_id, "type": "device", "services": []})
        if connectivity is not None:
            client.resources.append({"id": f"zc-{hue_device_id}", "type": "zigbee_connectivity", "status": connectivity,
                                     "owner": {"rid": hue_device_id, "rtype": "device"}})

    def set_zha_channel(self, channel: int) -> None:
        """A running ZHA network on this channel, as its gateway proxy reports it."""
        from types import SimpleNamespace

        from homeassistant.components.zha import helpers

        network = SimpleNamespace(channel=channel)
        proxy = SimpleNamespace(gateway=SimpleNamespace(state=SimpleNamespace(network_info=network)))
        assert self.monkeypatch is not None
        self.monkeypatch.setattr(helpers, "get_zha_gateway_proxy", lambda hass: proxy)

    def calls(self, domain: str, service: str) -> list[dict]:
        return [dict(c.data) for c in self.mocks[(domain, service)]]


@pytest.fixture(params=["fake", "real"])
async def world(request, hass: HomeAssistant, tmp_path, monkeypatch) -> FakeWorld | RealWorld:
    hass.config.config_dir = str(tmp_path)
    return FakeWorld() if request.param == "fake" else RealWorld(hass, monkeypatch)


# --- Hue ----------------------------------------------------------------------------------------------

async def test_hue_has_device(world) -> None:
    world.hue_device("b1", "dev-1")
    assert await world.hue.has_device("b1", "dev-1") is True
    assert await world.hue.has_device("b1", "dev-2") is False
    assert await world.hue.has_device("b2", "dev-1") is False  # each bridge its own devices
    with pytest.raises(KeyError):
        await world.hue.has_device("unknown-bridge", "dev-1")


@pytest.mark.parametrize(("connectivity", "reachable"), [("connected", True), ("disconnected", False),
                                                         ("connectivity_issue", False), (None, True)])
async def test_hue_is_reachable(world, connectivity, reachable) -> None:
    world.hue_device("b1", "other", "connected")
    world.hue_device("b1", "dev-1", connectivity)
    assert await world.hue.is_reachable("b1", "dev-1") is reachable


async def test_hue_delete_device(world) -> None:
    world.hue_device("b1", "dev-1")
    world.hue_device("b1", "dev-2")
    await world.hue.delete_device("b1", "dev-1")
    assert await world.hue.has_device("b1", "dev-1") is False
    assert await world.hue.has_device("b1", "dev-2") is True


# --- ZHA ----------------------------------------------------------------------------------------------

async def test_zha_open_pairing(world) -> None:
    await world.zha.open_pairing(PERMIT_DURATION, device="b1:dev-1")
    assert world.calls("zha", "permit") == [{"duration": PERMIT_DURATION}]


async def test_zha_device(world) -> None:
    joined = world.join(MAC, ("light.lamp",), name="LCT001", manufacturer="Signify", model="LCT001")
    world.add_device(hue_id="dev-1")
    device = world.zha.device(MAC)
    assert device is not None and device.id == joined.id
    assert (device.name, device.manufacturer, device.model, device.name_by_user) == ("LCT001", "Signify", "LCT001", None)
    assert world.zha.device(OTHER_MAC) is None


async def test_zha_device_ids_by_mac(world) -> None:
    lamp = world.join(MAC, ("light.lamp",))
    button = world.join(OTHER_MAC)
    world.add_device(hue_id="dev-1")
    assert world.zha.device_ids_by_mac() == {MAC: lamp.id, OTHER_MAC: button.id}


async def test_zha_wait_ready_at_once(world) -> None:
    world.join(MAC, ("light.lamp",))
    assert await world.zha.wait_ready(MAC, 30) is True


async def test_zha_wait_ready_needs_an_entity(world) -> None:
    world.join(MAC)  # interview not finished: no entity yet
    assert await world.zha.wait_ready(MAC, 0.05) is False
    assert await world.zha.wait_ready(OTHER_MAC, 0.05) is False


async def test_zha_wait_ready_detects_the_join(world) -> None:
    task = asyncio.create_task(world.zha.wait_ready(MAC, 30))
    await asyncio.sleep(0)
    assert not task.done()
    world.join(MAC, ("light.lamp",))
    assert await asyncio.wait_for(task, 2) is True


async def test_zha_network_channel_is_none_when_it_cannot_be_read(world) -> None:
    assert world.zha.network_channel() is None


async def test_zha_network_channel(world) -> None:
    world.set_zha_channel(15)
    assert world.zha.network_channel() == 15
    world.set_zha_channel(0)  # zigpy's "no channel set"
    assert world.zha.network_channel() is None


async def test_device_entities_expose_their_unique_id(world) -> None:
    device = world.join(MAC)
    world.add_entity("event.tap_button_1", device_id=device.id, unique_id=f"{MAC}-button_1")
    assert [e.unique_id for e in world.ha.device_entities(device.id)] == [f"{MAC}-button_1"]


async def test_zha_cluster_endpoint_falls_back_to_the_hue_light_endpoint(world) -> None:
    world.join(MAC, ("light.lamp",))
    assert world.zha.cluster_endpoint(MAC, 6) == 11
    assert world.zha.cluster_endpoint(OTHER_MAC, 6) == 11


async def test_zha_write_attribute(world) -> None:
    world.join(MAC, ("light.lamp",))
    await world.zha.write_attribute(MAC, 11, 6, 0x4003, 0xFF, device="b1:dev-1")
    assert world.calls("zha", "set_zigbee_cluster_attribute") == [
        {"ieee": MAC, "endpoint_id": 11, "cluster_id": 6, "cluster_type": "in", "attribute": 0x4003, "value": 0xFF}]


async def test_zha_read_attribute_of_a_device_out_of_reach(world) -> None:
    assert await world.zha.read_attribute(OTHER_MAC, 11, 6, 0x4003) is None


# --- Home Assistant: registries -----------------------------------------------------------------------

async def test_ha_hue_device(world) -> None:
    device = world.add_device(hue_id="dev-1", name="Hue lamp")
    world.join(MAC)
    assert world.ha.hue_device("dev-1").id == device.id
    assert world.ha.hue_device("dev-2") is None


async def test_ha_device_entities(world) -> None:
    lamp = world.join(MAC, ("light.lamp", "sensor.lamp_rssi"))
    world.join(OTHER_MAC, ("sensor.button_battery",))
    entities = world.ha.device_entities(lamp.id)
    assert [(e.entity_id, e.domain) for e in entities] == [("light.lamp", "light"), ("sensor.lamp_rssi", "sensor")]


async def test_ha_entity(world) -> None:
    lamp = world.join(MAC)
    world.add_entity("select.lamp_start_up", device_id=lamp.id, translation_key="start_up_on_off")
    world.add_entity("sensor.lamp_battery", device_id=lamp.id, original_device_class="battery")
    world.add_entity("binary_sensor.lamp_motion", device_id=lamp.id, device_class="motion")
    select = world.ha.entity("select.lamp_start_up")
    assert (select.domain, select.translation_key, select.device_class, select.original_device_class) == \
        ("select", "start_up_on_off", None, None)
    battery = world.ha.entity("sensor.lamp_battery")
    assert (battery.device_class, battery.original_device_class) == (None, "battery")
    assert world.ha.entity("binary_sensor.lamp_motion").device_class == "motion"
    assert world.ha.entity("light.free") is None


async def test_ha_entity_id_for(world) -> None:
    world.add_entity("light.kitchen", platform="hue", unique_id="light-k")
    world.add_entity("light.kitchen_zha", platform="zha", unique_id="light-k")
    assert world.ha.entity_id_for("light", "hue", "light-k") == "light.kitchen"
    assert world.ha.entity_id_for("light", "zha", "light-k") == "light.kitchen_zha"
    assert world.ha.entity_id_for("light", "hue", "light-x") is None


async def test_ha_automation_entities(world) -> None:
    world.add_entity("automation.morning", platform="automation", unique_id="a1")
    world.add_entity("light.kitchen", platform="hue", unique_id="a2")
    assert world.ha.automation_entities() == {"a1": "automation.morning"}


async def test_ha_areas(world) -> None:
    salon = world.add_area("Salon Bleu")
    assert world.ha.area_name(salon) == "Salon Bleu"
    assert world.ha.area_id_by_name("Salon Bleu") == salon
    assert world.ha.area_id_by_name("salon bleu") == salon
    assert world.ha.area_id_by_name("Cuisine") is None
    assert world.ha.area_name("no-such-area") is None


async def test_ha_update_device(world) -> None:
    world.join(MAC, ("light.lamp",), name="LCT001")
    salon = world.add_area("Salon")
    world.ha.update_device(world.zha.device(MAC).id, name_by_user="Ceiling", area_id=salon)
    device = world.zha.device(MAC)
    assert (device.name_by_user, device.area_id, device.name) == ("Ceiling", salon, "LCT001")


async def test_ha_rename_entity(world) -> None:
    lamp = world.join(MAC, ("light.lct001",))
    world.ha.rename_entity("light.lct001", "light.ceiling")
    assert world.ha.entity("light.lct001") is None
    assert world.ha.entity("light.ceiling").domain == "light"
    assert [e.entity_id for e in world.ha.device_entities(lamp.id)] == ["light.ceiling"]
    assert world.ha.entity_id_for("light", "zha", f"{MAC}-light.lct001") == "light.ceiling"


# --- Home Assistant: states ---------------------------------------------------------------------------

async def test_ha_state(world) -> None:
    world.set_state("light.lamp", "on", {"brightness": 140, "xy_color": [0.4, 0.4]})
    state = world.ha.state("light.lamp")
    assert state.state == "on" and state.attributes["brightness"] == 140
    assert list(state.attributes["xy_color"]) == [0.4, 0.4]
    assert world.ha.state("light.none") is None


async def test_ha_entity_ids_with_state(world) -> None:
    world.set_state("input_number.index", "0")
    world.set_state("input_boolean.flag", "off")
    world.set_state("light.lamp", "on")
    assert world.ha.entity_ids_with_state(("input_number", "input_boolean")) == {"input_number.index",
                                                                                  "input_boolean.flag"}


# --- Home Assistant: YAML configuration ----------------------------------------------------------------

async def test_ha_config_files_missing_read_as_empty(world) -> None:
    assert await world.ha.automations() == []
    assert await world.ha.scenes() == []


async def test_ha_save_automations_replaces_by_id_and_reloads(world) -> None:
    world.put_file("automations.yaml", [{"id": "mine", "alias": "Mine", "triggers": [], "actions": []}])
    await world.ha.save_automations([{"id": "hue2zha_x", "alias": "x", "triggers": [], "actions": []}])
    await world.ha.save_automations([{"id": "hue2zha_x", "alias": "x (v2)", "triggers": [], "actions": []}])
    autos = await world.ha.automations()
    assert [(a["id"], a["alias"]) for a in autos] == [("mine", "Mine"), ("hue2zha_x", "x (v2)")]
    assert len(world.calls("automation", "reload")) == 2 and world.calls("scene", "reload") == []


async def test_ha_save_scenes_replaces_by_id_and_reloads(world) -> None:
    scene = {"id": "hue2zha_s1", "name": "Séjour Lecture", "entities": {"light.lamp": {"state": "on", "brightness": 200}}}
    world.put_file("scenes.yaml", [{"id": "hue2zha_s1", "name": "old", "entities": {}}, {"id": "own", "name": "Own",
                                                                                       "entities": {}}])
    await world.ha.save_scenes([scene])
    assert await world.ha.scenes() == [scene, {"id": "own", "name": "Own", "entities": {}}]
    assert len(world.calls("scene", "reload")) == 1 and world.calls("automation", "reload") == []


# --- Home Assistant: actions ---------------------------------------------------------------------------

async def test_ha_turn_off_automation(world) -> None:
    await world.ha.turn_off_automation("automation.hand_made")
    assert world.calls("automation", "turn_off") == [{"entity_id": "automation.hand_made"}]


async def test_ha_select_option(world) -> None:
    await world.ha.select_option("select.sensor_sensitivity", "High")
    assert world.calls("select", "select_option") == [{"entity_id": "select.sensor_sensitivity", "option": "High"}]


async def test_ha_set_light(world) -> None:
    await world.ha.set_light("light.lamp", True, {"brightness": 140, "color_temp_kelvin": 2700})
    await world.ha.set_light("light.lamp", False, {})
    assert world.calls("light", "turn_on") == [{"entity_id": "light.lamp", "brightness": 140, "color_temp_kelvin": 2700}]
    assert world.calls("light", "turn_off") == [{"entity_id": "light.lamp"}]


# --- the backend over either world: same migration, same result ------------------------------------------

async def test_backend_migrates_one_light_the_same_way_on_both_worlds(world) -> None:
    world.hue_device("b1", "dev-1")
    world.add_area("Salon")
    backend = HABackend.from_ports(hue=world.hue, zha=world.zha, ha=world.ha, backup=None)
    backend.settle = 0
    item = {"id": "b1:dev-1", "bridge": "b1", "hue_device_id": "dev-1", "mac": MAC, "model_id": "LCT001",
            "settings": {"powerup": {"preset": "powerfail", "on": {"mode": "previous"}}},
            "pre_state": {"on": True, "brightness": 140},
            "ha": {"name": "Ceiling", "area": "Salon", "entity_ids": ["light.ceiling", "sensor.ceiling_zigbee_connectivity"]}}

    assert await backend.hue_device_present(item) and await backend.hue_device_reachable(item)
    await backend.permit_join(item)
    await backend.remove_from_hue(item)
    assert not await backend.hue_device_present(item)
    waiting = asyncio.create_task(backend.wait_joined(item, 30))
    await asyncio.sleep(0)
    world.join(MAC, ("light.signify_lct001", "sensor.signify_lct001_rssi"), name="LCT001",
               manufacturer="Signify", model="LCT001")
    assert await asyncio.wait_for(waiting, 2) is True

    restored = await backend.restore(item)
    assert restored["renamed"] == [{"from": "light.signify_lct001", "to": "light.ceiling"},
                                   {"from": "sensor.signify_lct001_rssi", "to": "sensor.ceiling_rssi"}]
    assert restored["hue_only"] == ["sensor.ceiling_zigbee_connectivity"] and restored["manual"] == []
    assert await backend.restore_light(item) == {"entity_id": "light.ceiling", "applied": item["pre_state"]}
    settings = await backend.apply_settings(item)
    assert settings["powerup"]["written"] == 1
    assert await backend.verify(item) == {"in_zha": True, "name_ok": True, "area_ok": True, "entities": 2}
    assert world.calls("zha", "permit") == [{"duration": PERMIT_DURATION}]
    assert world.calls("light", "turn_on") == [{"entity_id": "light.ceiling", "brightness": 140}]
    assert [c["attribute"] for c in world.calls("zha", "set_zigbee_cluster_attribute")] == [0x4003]


# --- ZHA adapter against a live ZHA gateway (mocked radio): what the in-memory world cannot host ----------

async def test_zha_adapter_finds_the_endpoint_through_a_live_gateway(hass: HomeAssistant, home) -> None:  # noqa: F811
    """Not a contract test (the fake holds no zigpy device; its `endpoints` map stands for this lookup): the
    endpoint comes from the device's real endpoints, the Hue light endpoint only when none serves the cluster."""
    zha = ZhaAdapter(hass)
    assert zha.device(MAC_LAMP_SALON) is not None
    assert zha.cluster_endpoint(MAC_LAMP_SALON, 6) == 1  # the mocked colour light serves OnOff on endpoint 1
    assert zha.cluster_endpoint(MAC_LAMP_SALON, 0xFC00) == 11
