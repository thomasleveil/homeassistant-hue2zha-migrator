"""Real backend in a test Home Assistant (mocked actions, no radio): join detected from the registries
(no polling), settings written through ZHA actions, automations written to automations.yaml."""

from __future__ import annotations

import asyncio

import pytest
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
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


def _written(out: dict) -> list[str]:
    """Automations written to automations.yaml. These tests mock `automation.reload`, so nothing is ever
    loaded: they used to read `created`, which reported a write as a success without checking the load
    (the load check has its own test against the real automation integration, test_review_rules_backend)."""
    return out["created"] + out["not_loaded"]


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
    assert _written(out) == ["hue2zha_x"] and len(reloads) == 1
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
    assert _written(await _backend(hass).create_rules([prop])) == ["hue2zha_x"]


async def test_create_rules_never_creates_a_rule_disabled_on_hue(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    async_mock_service(hass, "automation", "reload")
    on = {"id": "hue2zha_on", "config": {"id": "hue2zha_on", "alias": "on", "triggers": [], "actions": []}}
    off = {"id": "hue2zha_off", "disabled": True, "config": {"id": "hue2zha_off", "alias": "off", "triggers": [], "actions": []}}
    assert _written(await _backend(hass).create_rules([on, off])) == ["hue2zha_on"]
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


# --- adoption: never a second automation on a remote that already has one ------------------------------

ZHA_REMOTE = "zha-remote-1"
HAND_MADE = """- id: hue2zha_bouton_bureau
  alias: bouton bureau (à la main)
  triggers:
  - trigger: device
    domain: zha
    device_id: zha-remote-1
    type: remote_button_short_press
  actions:
  - action: input_number.set_value
    target:
      entity_id: input_number.hue2zha_bouton_bureau_index_scene
    data:
      value: 1
"""
SCENES = """- id: hue2zha_sejour_lecture
  name: hue2zha – Séjour Lecture
  entities:
    light.canape: {state: 'on', brightness: 200}
    light.corner: {state: 'on', brightness: 120}
"""


def _remote_prop() -> dict:
    return {"id": "hue2zha_b1", "devices": ["hue-b"],
            "helpers": [{"entity_id": "input_number.hue2zha_sejour_index_scene"}],
            "scenes": [{"id": "hue2zha_sejour_lecture", "name": "hue2zha – Séjour Lecture",
                        "entities": {"light.canape": {"state": "on", "brightness": 200}}}],
            "config": {"id": "hue2zha_b1", "alias": "Hue → ZHA: bouton",
                       "triggers": [{"trigger": "device", "domain": "zha", "device_id": ZHA_REMOTE, "type": "remote_button_short_press"}],
                       "actions": [{"action": "input_number.set_value", "target": {"entity_id": "input_number.hue2zha_sejour_index_scene"}, "data": {"value": 1}}]}}


def _adoption_home(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    (tmp_path / "automations.yaml").write_text(HAND_MADE)
    (tmp_path / "scenes.yaml").write_text(SCENES)
    hass.states.async_set("input_number.hue2zha_bouton_bureau_index_scene", "0")
    async_mock_service(hass, "automation", "reload")
    async_mock_service(hass, "scene", "reload")
    return async_mock_service(hass, "automation", "turn_off")


async def test_conflict_without_a_choice_writes_nothing(hass: HomeAssistant, tmp_path) -> None:
    _adoption_home(hass, tmp_path)
    before = (tmp_path / "automations.yaml").read_text()
    out = await _backend(hass).create_rules([_remote_prop()])
    assert out["created"] == [] and out["conflicts"] == ["hue2zha_b1"]
    assert (tmp_path / "automations.yaml").read_text() == before


async def test_keep_writes_nothing_and_reports_it(hass: HomeAssistant, tmp_path) -> None:
    """t478u: the batch default for a hand-made automation that differs: keep it, write nothing."""
    turn_off = _adoption_home(hass, tmp_path)
    before = (tmp_path / "automations.yaml").read_text(), (tmp_path / "scenes.yaml").read_text()
    out = await _backend(hass).create_rules([_remote_prop()], modes={"hue2zha_b1": "keep"})
    assert out["kept"] == ["hue2zha_b1"] and out["created"] == [] and out["conflicts"] == [] and out["disabled"] == []
    assert ((tmp_path / "automations.yaml").read_text(), (tmp_path / "scenes.yaml").read_text()) == before
    assert not turn_off


async def test_adopt_keeps_the_hand_made_automation_untouched(hass: HomeAssistant, tmp_path) -> None:
    _adoption_home(hass, tmp_path)
    before = (tmp_path / "automations.yaml").read_text(), (tmp_path / "scenes.yaml").read_text()
    out = await _backend(hass).create_rules([_remote_prop()], modes={"hue2zha_b1": "adopt"})
    assert out["adopted"] == {"hue2zha_b1": "hue2zha_bouton_bureau"} and out["created"] == []
    assert ((tmp_path / "automations.yaml").read_text(), (tmp_path / "scenes.yaml").read_text()) == before


async def test_update_rewrites_the_hand_made_one_with_its_helpers_and_keeps_the_corner(hass: HomeAssistant, tmp_path) -> None:
    _adoption_home(hass, tmp_path)
    out = await _backend(hass).create_rules([_remote_prop()], modes={"hue2zha_b1": "update"})
    autos = yaml.safe_load((tmp_path / "automations.yaml").read_text())
    assert [a["id"] for a in autos] == ["hue2zha_bouton_bureau"] and _written(out) == ["hue2zha_bouton_bureau"]
    assert autos[0]["actions"][0]["target"]["entity_id"] == "input_number.hue2zha_bouton_bureau_index_scene"
    scenes = yaml.safe_load((tmp_path / "scenes.yaml").read_text())
    assert set(scenes[0]["entities"]) == {"light.canape", "light.corner"}
    again = await _backend(hass).create_rules([_remote_prop()], modes={"hue2zha_b1": "update"})
    assert yaml.safe_load((tmp_path / "automations.yaml").read_text()) == autos  # idempotent
    assert _written(again) == ["hue2zha_bouton_bureau"]


async def test_replace_disables_the_hand_made_one(hass: HomeAssistant, tmp_path) -> None:
    turn_off = _adoption_home(hass, tmp_path)
    hass.states.async_set("input_number.hue2zha_sejour_index_scene", "0")
    out = await _backend(hass).create_rules([_remote_prop()], modes={"hue2zha_b1": "replace"})
    autos = yaml.safe_load((tmp_path / "automations.yaml").read_text())
    assert [a["id"] for a in autos] == ["hue2zha_bouton_bureau", "hue2zha_b1"]
    assert out["disabled"] == ["automation.hue2zha_bouton_bureau"]
    assert [c.data["entity_id"] for c in turn_off] == ["automation.hue2zha_bouton_bureau"]
    assert set(yaml.safe_load((tmp_path / "scenes.yaml").read_text())[0]["entities"]) == {"light.canape"}


async def test_audit_of_a_backup_without_any_hue_bridge(hass: HomeAssistant, tmp_path) -> None:
    """Backup as the only source: devices found in ZHA (name, area, start-up settings read from the ZHA
    config entities, no Zigbee read), automations to create."""
    from .hue_factory import HueHome

    hass.config.config_dir = str(tmp_path)
    h = HueHome()
    lamp = h.light("Lamp A", "Séjour")
    btn = h.button("Button", "Séjour")
    day = h.scene("Day", "Séjour", [(lamp, {"brightness": 100.0, "mirek": 250})])
    h.button_behavior("Smart button", btn, [h.room("Séjour")], slots=[(7, 0, [day])])
    mac_lamp, mac_btn = (h.svc(d, "zigbee_connectivity")[0]["mac_address"] for d in (lamp, btn))
    backup = {"meta": {"format": "hue2zha-backup/1", "created_at": "2026-01-01T00:00:00+00:00"},
              "bridges": [{"entry_id": "gone", "title": "Hue", "resources": h.resources}],
              "ha": {"devices": {mac_lamp: {"device_id": "old", "name": "Lamp A", "area": "Séjour", "entity_ids": ["light.lamp_a"]},
                                 mac_btn: {"device_id": "old2", "name": "Button", "area": "Séjour", "entity_ids": []}},
                     "areas": ["Séjour"]}}
    entry = _zha(hass)
    salon = ar.async_get(hass).async_create("Salon")
    dev = _join(hass, entry, mac_lamp, entities=(("light", "light", None), ("select", "suo", "start_up_on_off"),
                                                 ("number", "sucl", "start_up_current_level"),
                                                 ("number", "suct", "start_up_color_temperature")))
    dr.async_get(hass).async_update_device(dev.id, name_by_user="Lamp A", area_id=salon.id)
    ent = {e.translation_key: e.entity_id for e in er.async_entries_for_device(er.async_get(hass), dev.id)}
    hass.states.async_set(ent["start_up_on_off"], "On")
    hass.states.async_set(ent["start_up_current_level"], "254")
    hass.states.async_set(ent["start_up_color_temperature"], "300")
    _join(hass, entry, mac_btn, entities=(("sensor", "battery", None),))
    audit = await HABackend(hass, bridges={}, backup=backup).audit_backup()
    rows = {d["mac"]: d for d in audit["devices"]}
    row = rows[mac_lamp]
    assert row["where"] == "zha" and row["name"]["status"] == "identical"
    assert row["area"] == {"backup": "Séjour", "ha": "Salon", "status": "different"}
    settings = {s["name"]: s for s in row["settings"]}
    assert settings["start_up_on_off"]["status"] == "identical"
    assert settings["start_up_current_level"]["status"] == "identical"
    assert settings["start_up_color_temperature"] == {"name": "start_up_color_temperature", "backup": 366, "ha": 300,
                                                      "status": "different", "entity_id": ent["start_up_color_temperature"]}
    assert row["status"] == "different" and rows[mac_btn]["where"] == "zha"
    rules = {r["behavior"]: r for r in audit["rules"]}
    assert rules["Smart button"]["audit"]["status"] == "missing"
    assert audit["summary"]["rules"] == {"missing": 1}


# --- t480u: on/off, brightness and colour read on the Hue entity before the DELETE, put back on the ZHA one ----

async def test_light_state_is_read_on_the_hue_entity(hass: HomeAssistant) -> None:
    hass.states.async_set("light.couloir_nuit", "on", {"brightness": 140, "color_mode": "color_temp", "color_temp_kelvin": 2700,
                                                       "xy_color": [0.46, 0.41]})
    hass.states.async_set("light.toilettes", "off", {"brightness": None})
    hass.states.async_set("light.lost", "unavailable", {})
    b = _backend(hass)
    item = lambda eid: {"mac": MAC, "ha": {"entity_ids": ["sensor.x_zigbee_connectivity", eid]}}
    assert await b.light_state(item("light.couloir_nuit")) == {"on": True, "brightness": 140, "color_temp_kelvin": 2700}
    assert await b.light_state(item("light.toilettes")) == {"on": False}
    assert await b.light_state(item("light.lost")) is None
    assert await b.light_state({"mac": MAC, "ha": {"entity_ids": ["binary_sensor.capteur_motion"]}}) is None
    hass.states.async_set("light.hs", "on", {"brightness": 90, "color_mode": "xy", "xy_color": [0.56, 0.4]})
    assert await b.light_state(item("light.hs")) == {"on": True, "brightness": 90, "xy_color": [0.56, 0.4]}


async def test_light_state_is_put_back_on_the_zha_light(hass: HomeAssistant) -> None:
    entry = _zha(hass)
    _join(hass, entry)
    eid = er.async_get(hass).async_get_entity_id("light", "zha", f"{MAC}-light")
    on, off = async_mock_service(hass, "light", "turn_on"), async_mock_service(hass, "light", "turn_off")
    b = _backend(hass)
    out = await b.restore_light({"mac": MAC, "pre_state": {"on": False}})
    assert [c.data["entity_id"] for c in off] == [eid] and not on and out == {"entity_id": eid, "applied": {"on": False}}
    await b.restore_light({"mac": MAC, "pre_state": {"on": True, "brightness": 140, "color_temp_kelvin": 2700}})
    assert on[-1].data == {"entity_id": eid, "brightness": 140, "color_temp_kelvin": 2700}
    assert (await b.restore_light({"mac": MAC, "pre_state": None})) == {"skipped": "state_unknown"}
    assert (await b.restore_light({"mac": "00:00:00:00:00:00:00:09", "pre_state": {"on": True}})) == {"skipped": "no_zha_light"}
