"""Real backend in a test Home Assistant (mocked actions, no radio): join detected from the registries
(no polling), settings written through ZHA actions, automations written to automations.yaml."""

from __future__ import annotations

import asyncio

import pytest
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.hue2zha.backend import HABackend
from custom_components.hue2zha.runner import RunError

MAC = "00:17:88:01:fe:00:00:01"
PREVIOUS = {"preset": "powerfail", "on": {"mode": "previous"}, "dimming": {"mode": "previous"},
            "color": {"mode": "previous"}}


def _zha(hass) -> MockConfigEntry:
    entry = MockConfigEntry(domain="zha", title="ZHA")
    entry.add_to_hass(hass)
    return entry


def _join(hass, entry, mac=MAC, entities=(("light", "light", None),)) -> dr.DeviceEntry:
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,
                                                 connections={(dr.CONNECTION_ZIGBEE, mac)}, name="LCT001")
    for domain, suffix, tkey in entities:
        er.async_get(hass).async_get_or_create(domain, "zha", f"{mac}-{suffix}", device_id=dev.id,
                                               config_entry=entry, translation_key=tkey)
    return dev


def _backend(hass) -> HABackend:
    b = HABackend(hass, bridges={}, backup=None)
    b.settle = 0
    return b


async def test_join_detected_from_the_registries(hass: HomeAssistant) -> None:
    entry = _zha(hass)
    backend = _backend(hass)
    task = asyncio.create_task(backend.wait_joined({"mac": MAC}, 30))
    await asyncio.sleep(0)
    assert not task.done()
    _join(hass, entry)  # device + its first entity, as ZHA creates them once the device is initialized
    assert await asyncio.wait_for(task, 2) is True


async def test_join_needs_an_entity_and_times_out(hass: HomeAssistant) -> None:
    entry = _zha(hass)
    backend = _backend(hass)
    _join(hass, entry, entities=())  # interview not finished: no entity yet
    assert await backend.wait_joined({"mac": MAC}, 0.05) is False


async def test_already_joined_returns_at_once(hass: HomeAssistant) -> None:
    _join(hass, _zha(hass))
    assert await _backend(hass).wait_joined({"mac": MAC}, 30) is True


async def test_settings_written_through_zha_actions(hass: HomeAssistant) -> None:
    entry = _zha(hass)
    _join(hass, entry, entities=(("light", "light", None),))
    writes = async_mock_service(hass, "zha", "set_zigbee_cluster_attribute")
    result = await _backend(hass).apply_settings({"mac": MAC, "model_id": "LCT001", "settings": {"powerup": PREVIOUS}})
    got = {(c.data["cluster_id"], c.data["attribute"]): c.data["value"] for c in writes}
    assert got == {(6, 0x4003): 0xFF, (8, 0x4000): 0xFF, (0x300, 0x4010): 0xFFFF}
    assert all(c.data["ieee"] == MAC and c.data["cluster_type"] == "in" for c in writes)
    assert result["powerup"]["written"] == 3


async def test_motion_sensitivity_through_the_select_entity(hass: HomeAssistant) -> None:
    entry = _zha(hass)
    _join(hass, entry, entities=(("binary_sensor", "occupancy", None), ("select", "sens", "motion_sensitivity")))
    selects = async_mock_service(hass, "select", "select_option")
    await _backend(hass).apply_settings({"mac": MAC, "model_id": "SML001", "settings": {"motion_sensitivity": 2}})
    assert [c.data for c in selects] == [{"entity_id": "select.lct001", "option": "High"}] or \
        [c.data["option"] for c in selects] == ["High"]


async def test_create_rules_writes_automations_yaml_and_reloads(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    (tmp_path / "automations.yaml").write_text("- id: mine\n  alias: Mine\n  triggers: []\n  actions: []\n")
    reloads = async_mock_service(hass, "automation", "reload")
    backend = _backend(hass)
    prop = {"id": "hue2zha_x", "config": {"id": "hue2zha_x", "alias": "Hue → ZHA: x", "triggers": [], "actions": []}}
    out = await backend.create_rules([prop])
    assert out["created"] == ["hue2zha_x"] and len(reloads) == 1
    prop["config"]["alias"] = "Hue → ZHA: x (v2)"
    await backend.create_rules([prop])  # same id: replaced, never duplicated
    data = yaml.safe_load((tmp_path / "automations.yaml").read_text())
    assert [a["id"] for a in data] == ["mine", "hue2zha_x"] and data[1]["alias"].endswith("(v2)")


async def test_create_rules_refuses_while_helpers_are_missing(hass: HomeAssistant, tmp_path) -> None:
    """Helpers (input_number, input_boolean…) are created by the panel through the standard helper API."""
    hass.config.config_dir = str(tmp_path)
    async_mock_service(hass, "automation", "reload")
    helper = {"domain": "input_boolean", "name": "hue2zha b variation montante",
              "entity_id": "input_boolean.hue2zha_b_variation_montante", "config": {}, "value": None}
    prop = {"id": "hue2zha_x", "helpers": [helper], "config": {"id": "hue2zha_x", "alias": "x", "triggers": [], "actions": []}}
    with pytest.raises(RunError) as err:
        await _backend(hass).create_rules([prop])
    assert err.value.code == "helpers_missing" and not (tmp_path / "automations.yaml").exists()
    hass.states.async_set("input_boolean.hue2zha_b_variation_montante", "off")
    assert (await _backend(hass).create_rules([prop]))["created"] == ["hue2zha_x"]


async def test_create_rules_never_creates_a_rule_disabled_on_hue(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    async_mock_service(hass, "automation", "reload")
    on = {"id": "hue2zha_on", "config": {"id": "hue2zha_on", "alias": "on", "triggers": [], "actions": []}}
    off = {"id": "hue2zha_off", "disabled": True, "config": {"id": "hue2zha_off", "alias": "off", "triggers": [], "actions": []}}
    assert (await _backend(hass).create_rules([on, off]))["created"] == ["hue2zha_on"]
    assert [a["id"] for a in yaml.safe_load((tmp_path / "automations.yaml").read_text())] == ["hue2zha_on"]


async def test_create_rules_writes_the_scenes_first(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    scene_reloads = async_mock_service(hass, "scene", "reload")
    async_mock_service(hass, "automation", "reload")
    scene = {"id": "hue2zha_s1", "name": "Séjour Lecture", "entities": {"light.lamp_a": {"state": "on", "brightness": 200}}}
    prop = {"id": "hue2zha_x", "scenes": [scene], "config": {"id": "hue2zha_x", "alias": "x", "triggers": [],
            "actions": [{"action": "scene.turn_on", "target": {"entity_id": "scene.sejour_lecture"}}]}}
    out = await _backend(hass).create_rules([prop])
    assert out["scenes"] == ["hue2zha_s1"] and len(scene_reloads) == 1
    assert yaml.safe_load((tmp_path / "scenes.yaml").read_text()) == [scene]


async def test_restore_renames_battery_and_secondary_entities(hass: HomeAssistant) -> None:
    entry = _zha(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, connections={(dr.CONNECTION_ZIGBEE, MAC)},
                                                 manufacturer="Signify Netherlands B.V.", model="RDM005")
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "zha", "b", device_id=dev.id, config_entry=entry, original_device_class="battery",
                            suggested_object_id="signify_netherlands_b_v_rdm005_battery")
    reg.async_get_or_create("sensor", "zha", "r", device_id=dev.id, config_entry=entry,
                            suggested_object_id="signify_netherlands_b_v_rdm005_rssi")
    reg.async_get_or_create("sensor", "zha", "l", device_id=dev.id, config_entry=entry,
                            suggested_object_id="signify_netherlands_b_v_rdm005_lqi")
    item = {"mac": MAC, "ha": {"name": "bouton bureau", "area": None,
                               "entity_ids": ["event.bouton_bureau_button_1", "sensor.bouton_bureau_battery",
                                              "sensor.bouton_bureau_zigbee_connectivity"]}}
    result = await _backend(hass).restore(item)
    ids = {e.entity_id for e in er.async_entries_for_device(reg, dev.id, True)}
    assert ids == {"sensor.bouton_bureau_battery", "sensor.bouton_bureau_rssi", "sensor.bouton_bureau_lqi"}
    assert set(result["hue_only"]) == {"event.bouton_bureau_button_1", "sensor.bouton_bureau_zigbee_connectivity"}
    assert result["manual"] == []


async def test_rules_use_the_current_entity_ids_of_lights_left_on_hue(hass: HomeAssistant) -> None:
    """Scenes target the final entity ids: a Hue light renamed since the backup keeps working."""
    hue = MockConfigEntry(domain="hue", title="Hue")
    hue.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("light", "hue", "light-k", config_entry=hue, suggested_object_id="cuisine_renamed")
    backup = {"bridges": [{"entry_id": "e", "resources": [
        {"id": "light-k", "type": "light", "owner": {"rid": "dev-k", "rtype": "device"}}]}],
        "ha": {"devices": {"dev-k": {"device_id": "hd", "entities": [
            {"platform": "hue", "unique_id": "light-k", "entity_id": "light.cuisine"}]}}}}
    b = HABackend(hass, bridges={}, backup=backup)
    ctx = b.rules_context(set(), {"items": {}})
    assert ctx["light_entities"]["light-k"] == "light.cuisine_renamed"


async def test_rules_find_the_hue_device_of_a_tap_without_entities(hass: HomeAssistant) -> None:
    """A Green Power Tap has no entity in the backup: its Home Assistant device comes from the registry
    (Hue identifiers are the v2 device ids), else its hue_event trigger had no device."""
    hue = MockConfigEntry(domain="hue", title="Hue")
    hue.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=hue.entry_id, identifiers={("hue", "dev-tap")})
    backup = {"bridges": [{"entry_id": "e", "resources": [{"id": "dev-tap", "type": "device", "services": []}]}], "ha": {"devices": {}}}
    ctx = HABackend(hass, bridges={}, backup=backup).rules_context(set(), {"items": {}})
    assert ctx["hue_device_ids"]["dev-tap"] == dev.id
