"""End-to-end tests of hue2zha.dump in a real (test) Home Assistant instance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.components.zha.helpers import get_zha_gateway
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from zigpy.profiles import zha
from zigpy.zcl.clusters import general, lighting, measurement

from .conftest import FAKE_API_KEY
from .zha_fixtures import SIG_EP_INPUT, SIG_EP_OUTPUT, SIG_EP_PROFILE, SIG_EP_TYPE

ROUTER_NODE_DESC = b"\x01@\x8e\x02\x10RR\x00\x00\x00R\x00\x00"  # router, mains powered
END_DEVICE_NODE_DESC = b"\x02@\x807\x10\x7fd\x00\x00*d\x00\x00"  # end device, battery

COLOR_LIGHT = {1: {SIG_EP_PROFILE: zha.PROFILE_ID, SIG_EP_TYPE: zha.DeviceType.COLOR_DIMMABLE_LIGHT,
                   SIG_EP_INPUT: [general.Basic.cluster_id, general.OnOff.cluster_id,
                                  general.LevelControl.cluster_id, lighting.Color.cluster_id],
                   SIG_EP_OUTPUT: [general.Ota.cluster_id]}}
DIMMER = {1: {SIG_EP_PROFILE: zha.PROFILE_ID, SIG_EP_TYPE: zha.DeviceType.DIMMER_SWITCH,
              SIG_EP_INPUT: [general.Basic.cluster_id, general.PowerConfiguration.cluster_id],
              SIG_EP_OUTPUT: [general.OnOff.cluster_id, general.LevelControl.cluster_id]}}
PLUG = {1: {SIG_EP_PROFILE: zha.PROFILE_ID, SIG_EP_TYPE: zha.DeviceType.SMART_PLUG,
            SIG_EP_INPUT: [general.Basic.cluster_id, general.OnOff.cluster_id,
                           measurement.TemperatureMeasurement.cluster_id],
            SIG_EP_OUTPUT: []}}

MAC_LAMP_SALON = "00:17:88:01:aa:00:00:01"
MAC_DIMMER = "00:17:88:01:aa:00:00:04"
IEEE_FOREIGN_PLUG = "70:b3:d5:00:00:00:00:01"
IEEE_COORDINATOR = "00:15:8d:00:02:32:4f:32"  # set by the vendored zigpy_app_controller fixture


async def _add_zha_device(hass, zigpy_device_mock, endpoints, ieee, manufacturer, model, node_desc, nwk):
    gateway = get_zha_gateway(hass)
    dev = zigpy_device_mock(endpoints, ieee=ieee, manufacturer=manufacturer, model=model,
                            node_descriptor=node_desc, nwk=nwk)
    gateway.get_or_create_device(dev)
    await gateway.async_device_initialized(dev)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture
async def home(hass: HomeAssistant, tmp_path: Path, setup_hue, setup_zha, zigpy_device_mock):
    """Hue bridge with 7 devices; ZHA already holding 2 of them (same IEEE) plus a foreign plug."""
    hass.config.config_dir = str(tmp_path)
    await setup_hue()
    await setup_zha()
    await _add_zha_device(hass, zigpy_device_mock, COLOR_LIGHT, MAC_LAMP_SALON,
                          "Signify Netherlands B.V.", "LCT001", ROUTER_NODE_DESC, 0x1A01)
    await _add_zha_device(hass, zigpy_device_mock, DIMMER, MAC_DIMMER,
                          "Signify Netherlands B.V.", "RWL021", END_DEVICE_NODE_DESC, 0x1A04)
    await _add_zha_device(hass, zigpy_device_mock, PLUG, IEEE_FOREIGN_PLUG,
                          "_TZ3000_fake", "TS011F", ROUTER_NODE_DESC, 0x1A10)
    assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    await hass.async_block_till_done()
    return tmp_path / "hue2zha"


async def _dump(hass: HomeAssistant) -> dict:
    return await hass.services.async_call("hue2zha", "dump", {}, blocking=True, return_response=True)


async def test_dump_writes_files_without_secret(hass: HomeAssistant, home: Path, fake_bridge) -> None:
    response = await _dump(hass)

    assert response["output_dir"] == str(home)
    names = {"hue_dump_raw.json", "hue_dump.json", "zha_devices.json", "report.md"}
    assert names <= {p.name for p in home.iterdir()}
    for name in names:
        assert FAKE_API_KEY not in (home / name).read_text(encoding="utf-8")
    assert FAKE_API_KEY not in json.dumps(response, default=str)
    assert {m for m, _ in fake_bridge.calls} == {"get"}, fake_bridge.calls


async def test_device_roles_and_mac_join(hass: HomeAssistant, home: Path) -> None:
    await _dump(hass)
    devices = {d["name"]: d for d in json.loads((home / "hue_dump.json").read_text())["devices"]}

    assert {n: d["role"] for n, d in devices.items()} == {
        "Hue Bridge": "bridge",
        "Plafond salon": "router", "Lampe chambre": "router", "Prise TV": "router",
        "Interrupteur salon": "end_device", "Capteur couloir": "end_device",
        "Tap chambre": "green_power",
        "Ampoule HS": "router", "Smart button chambre": "end_device",
    }
    assert devices["Tap chambre"]["mac"] is None
    assert devices["Tap chambre"]["zgp_source_id"] == "00:00:00:00:00:aa:00:01"
    assert devices["Tap chambre"]["zigbee_status"] == "unidirectional_incoming"  # Green Power is one-way
    assert devices["Interrupteur salon"]["battery"]["battery_level"] == 87
    assert devices["Plafond salon"]["room"] == "Salon"
    # Lamp outside any Hue room with a broken Zigbee link (seen on the real bridge as "unavailable").
    assert devices["Ampoule HS"]["room"] is None
    assert devices["Ampoule HS"]["zigbee_status"] == "connectivity_issue"
    assert devices["Smart button chambre"]["battery"]["battery_state"] == "critical"

    # Every Hue device with a MAC is found in the HA device registry of the Hue integration.
    for name, dev in devices.items():
        assert (dev["ha_hue"] is not None) == (dev["mac"] is not None), name
    assert devices["Plafond salon"]["ha_hue"]["ha_area"] == "Salon"
    assert any(e.startswith("light.") for e in devices["Plafond salon"]["ha_hue"]["entity_ids"])

    # MAC (Hue) == IEEE (ZHA): only the two devices also present in ZHA are joined.
    assert {n for n, d in devices.items() if d["ha_zha"]} == {"Plafond salon", "Interrupteur salon"}


async def test_zha_devices_listed_by_ieee(hass: HomeAssistant, home: Path) -> None:
    await _dump(hass)
    zha_devices = {d["ieee"]: d for d in json.loads((home / "zha_devices.json").read_text())}

    assert zha_devices[MAC_LAMP_SALON]["in_hue_bridge"] is True
    assert zha_devices[MAC_DIMMER]["in_hue_bridge"] is True
    assert zha_devices[IEEE_FOREIGN_PLUG]["in_hue_bridge"] is False
    assert "Router" in zha_devices[MAC_LAMP_SALON]["device_type"]
    assert "EndDevice" in zha_devices[MAC_DIMMER]["device_type"]
    # The coordinator is listed but flagged, so the migration never treats it as a device to move.
    assert zha_devices[IEEE_COORDINATOR]["is_coordinator"] is True
    assert not any(d["is_coordinator"] for ieee, d in zha_devices.items() if ieee != IEEE_COORDINATOR)


SALON = [{"type": "room", "name": "Salon"}]
CHAMBRE = [{"type": "room", "name": "Chambre"}]
LECTURE = {"recall": {"type": "scene", "name": "Lecture", "group": "Salon"}}
TROPICAL = {"recall": {"type": "scene", "name": "Crépuscule tropical", "group": "Chambre"}}
VEILLEUSE = {"recall": {"type": "scene", "name": "Veilleuse", "group": "Chambre"}}


async def test_scenes(hass: HomeAssistant, home: Path) -> None:
    await _dump(hass)
    scenes = {s["name"]: s for s in json.loads((home / "hue_dump.json").read_text())["scenes"]}

    assert scenes["Lecture"]["group_name"] == "Salon"
    assert scenes["Lecture"]["actions"][0]["mirek"] == 300
    # Same rule as HA: dynamic only when palette.color has more than one colour.
    assert scenes["Lecture"]["dynamic"] is False
    assert scenes["Crépuscule tropical"]["dynamic"] is True
    assert "Lumière naturelle" not in scenes  # smart_scene: time-based, not a light-state scene


async def test_switch_buttons(hass: HomeAssistant, home: Path) -> None:
    await _dump(hass)
    switches = {s["name"]: s for s in json.loads((home / "hue_dump.json").read_text())["switches"]}

    dimmer = switches["Interrupteur salon"]
    assert dimmer["behavior"]["name"] == "Hue dimmer switch salon"
    assert dimmer["behavior"]["where"] == SALON
    b = {x["control_id"]: x for x in dimmer["buttons"]}
    assert b[1]["where"] == SALON  # inherited from the behavior
    assert b[1]["events"] == {
        "on_long_press": {"type": "do_nothing"},
        "on_short_release": {"type": "time_based", "with_off": False, "slots": [
            {"start": "07:00", "actions": [LECTURE]}, {"start": "23:00", "actions": [LECTURE]}]},
    }
    assert b[2]["events"] == {"on_repeat": {"type": "dim_up"}}
    assert b[3]["events"] == {"on_repeat": {"type": "dim_down"}}
    assert b[4]["events"]["on_short_release"] == {"type": "all_off"}

    t = {x["control_id"]: x for x in switches["Tap chambre"]["buttons"]}
    assert t[1]["where"] == CHAMBRE and t[1]["events"] == {"on_short_release": {"type": "all_off"}}
    assert t[2]["events"]["on_short_release"] == {"type": "recall", "with_off": True, "actions": [TROPICAL]}
    assert t[3]["events"]["on_short_release"] == {
        "type": "scene_cycle", "with_off": False, "slots": [[TROPICAL], [VEILLEUSE]]}
    assert t[4]["events"]["on_short_release"] == {"type": "recall", "with_off": False, "actions": ["last_on"]}

    assert switches["Smart button chambre"]["behavior"] is None
    assert switches["Smart button chambre"]["buttons"] == []


async def test_motion_behaviors_and_automations(hass: HomeAssistant, home: Path) -> None:
    await _dump(hass)
    dump = json.loads((home / "hue_dump.json").read_text())
    devices = {d["name"]: d for d in dump["devices"]}
    assert devices["Capteur couloir"]["motion_sensitivity"] == 2

    (motion,) = dump["motion_behaviors"]
    assert motion["source"] == {"type": "device", "name": "Capteur couloir"}
    assert motion["where"] == [{"type": "room", "name": "Couloir"}]
    assert motion["dark_threshold"] == 13000
    assert motion["timeslots"][0] == {
        "start": "08:00", "on_motion": {"type": "recall", "actions": [LECTURE]},
        "off_after_minutes": 3, "on_no_motion": {"type": "recall", "actions": ["all_off"]}}
    assert motion["timeslots"][1]["start"] == "23:00"

    (wake,) = dump["automations"]
    assert wake["name"] == "Réveil" and wake["script"] == "Basic wake up routine"
    assert wake["enabled"] is False
    assert wake["where"] == CHAMBRE
    assert wake["time"] == "07:30"
    assert wake["days"] == ["monday", "tuesday", "wednesday", "thursday", "friday"]
    # Neither motion nor automation behaviors are attached to a switch.
    assert {sw["behavior"]["name"] for sw in dump["switches"] if sw["behavior"]} == {
        "Hue dimmer switch salon", "Tap chambre"}


async def test_summary(hass: HomeAssistant, home: Path) -> None:
    response = await _dump(hass)
    assert response["devices_with_mac"] == 8
    assert response["mac_matched_in_ha_hue_registry"] == 8
    assert sorted(response["already_in_zha"]) == ["Interrupteur salon", "Plafond salon"]
    assert response["green_power"] == ["Tap chambre"]
    assert response["non_zigbee"] == []
    assert response["zha_devices"] == 3  # coordinator excluded
    assert response["switches_with_behavior"] == 2
    report = (home / "report.md").read_text()
    assert "Plafond salon" in report and "time_based" in report


async def test_behaviors_fetched_when_missing_from_full_state(
    hass: HomeAssistant, home: Path, fake_bridge
) -> None:
    fake_bridge.omit_from_full_state = {"behavior_instance", "behavior_script"}
    fake_bridge.calls.clear()
    await _dump(hass)

    assert ("get", "clip/v2/resource/behavior_instance") in fake_bridge.calls
    raw = json.loads((home / "hue_dump_raw.json").read_text())
    assert sum(r["type"] == "behavior_instance" for r in raw["data"]) == 4


async def test_dump_without_hue_entry_fails(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    with pytest.raises(HomeAssistantError):
        await _dump(hass)


async def test_dump_can_return_full_data(hass: HomeAssistant, home: Path) -> None:
    """return_dump=true returns the normalised dump in the response (to fetch it without file access)."""
    response = await hass.services.async_call(
        "hue2zha", "dump", {"return_dump": True}, blocking=True, return_response=True
    )
    assert {d["name"] for d in response["dump"]["devices"]} >= {"Plafond salon", "Tap chambre"}
    assert response["dump"]["switches"] and response["zha"]
    assert FAKE_API_KEY not in json.dumps(response, default=str)
    plain = await _dump(hass)
    assert "dump" not in plain
