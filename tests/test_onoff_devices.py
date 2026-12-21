"""An on/off plug or relay is a `light` on the Hue bridge but a `switch` in ZHA: the generated automations and
scenes must reference the entity ZHA really creates (`switch.steckdose`, not `light.steckdose`) and drive it with
actions a switch accepts (no brightness, no transition, no `light.*` service)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.hue2zha.backend import HABackend
from custom_components.hue2zha.rules import generate, slug

from .hue_factory import HueHome
from .test_rules_types import _ctx

pytestmark = pytest.mark.parametrize("expected_lingering_timers", [True])

LAMP, PLUG, MOTION = "light.lampe", "switch.steckdose", "binary_sensor.capteur_motion"


def _home() -> tuple[HueHome, dict, dict, dict]:
    h = HueHome()
    lamp = h.light("Lampe", "Salon")
    plug = h.plug("Steckdose", "Salon")
    sensor = h.motion("capteur", "Salon")
    return h, lamp, plug, sensor


def _ctx_with_plug(h, lamp, plug, migrated, **kw) -> dict:
    ctx = _ctx(h, [lamp, plug], migrated, **kw)
    ctx["light_entities"][h.svc(plug, "light")[0]["id"]] = PLUG  # what ZHA creates for the plug
    return ctx


def _actions(node) -> list[dict]:
    """Every service call of a generated config, nested in choose / if / repeat / sequence."""
    found: list[dict] = []
    if isinstance(node, dict):
        if "action" in node:
            found.append(node)
        for v in node.values():
            found += _actions(v)
    elif isinstance(node, list):
        for v in node:
            found += _actions(v)
    return found


def _targets(action: dict) -> list[str]:
    ids = action.get("target", {}).get("entity_id", [])
    return [ids] if isinstance(ids, str) else list(ids)


def _motion_rule() -> dict:
    h, lamp, plug, sensor = _home()
    scene = h.scene("Tag", "Salon", [(lamp, {"brightness": 80.0, "mirek": 346}), (plug, {})])
    h.motion_behavior("capteur Salon", sensor, [h.room("Salon")], slots=[(0, 0, scene, 4)])
    sensors = {sensor["id"]: {"motion": MOTION}}
    return generate(h.resources, _ctx_with_plug(h, lamp, plug, [lamp, plug, sensor], sensors=sensors))[0]


def test_a_scene_asks_a_plug_for_its_state_only() -> None:
    p = _motion_rule()
    (scene,) = p["scenes"]
    assert scene["entities"][PLUG] == {"state": "on"}
    assert scene["entities"][LAMP]["brightness"] == 204


def test_no_light_service_targets_a_switch() -> None:
    p = _motion_rule()
    calls = _actions(p["config"])
    assert calls
    for call in calls:
        if call["action"].startswith("light."):
            assert PLUG not in _targets(call), call
    off = [c for c in calls if c["action"] == "homeassistant.turn_off"]
    assert off and all(_targets(c) == [PLUG] and "data" not in c for c in off)
    assert any(c["action"] == "light.turn_off" and _targets(c) == [LAMP] for c in calls)


def test_a_plug_alone_is_switched_with_homeassistant_actions_and_never_dimmed() -> None:
    h, lamp, plug, _ = _home()
    dim = h.dimmer("Dimmer", "Salon")
    scene = h.scene("Tag", "Salon", [(plug, {})])
    h.accessory("Dimmer Salon", dim, {
        1: {"on_short_release": {"recall_single": [h.recall(scene)]}},
        2: {"on_repeat": {"action": "dim_up"}},
        3: {"on_repeat": {"action": "dim_down"}},
        4: {"on_short_release": {"action": "all_off"}}}, where=h.where(h.room("Salon")))
    ctx = _ctx_with_plug(h, lamp, plug, [plug, dim], zha={dim["id"]: "zha-dim"})
    del ctx["light_entities"][h.svc(lamp, "light")[0]["id"]]
    (p,) = generate(h.resources, ctx)
    calls = _actions(p["config"])
    assert not [c for c in calls if c["action"].startswith("light.")]
    assert any(c["action"] == "homeassistant.turn_off" and _targets(c) == [PLUG] for c in calls)


async def _run(hass: HomeAssistant, freezer):
    await hass.config.async_set_time_zone("Europe/Paris")
    freezer.move_to(datetime.fromisoformat("2026-12-01T10:00:00").replace(tzinfo=dt_util.get_time_zone("Europe/Paris")))
    p = _motion_rule()
    owner = next(x["entity_id"] for x in p["helpers"] if x["domain"] == "input_boolean")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {owner.split(".")[1]: {}}})
    assert await async_setup_component(hass, "homeassistant", {})
    hass.states.async_set("sun.sun", "below_horizon", {"next_setting": "2026-12-01T16:00:00+00:00"})
    hass.states.async_set(MOTION, "off")
    hass.states.async_set(LAMP, "off")
    hass.states.async_set(PLUG, "off")
    scenes = {f"scene.{slug(sc['name'])}": sc["entities"] for sc in p["scenes"]}
    calls: list[ServiceCall] = []

    def ids(call: ServiceCall) -> list[str]:
        v = call.data["entity_id"]
        return [v] if isinstance(v, str) else list(v)

    def setter(domain: str, state: str):
        async def handler(call: ServiceCall) -> None:
            calls.append(call)
            for eid in ids(call):
                if eid.startswith(f"{domain}."):  # a domain's service never reaches an entity of another one
                    hass.states.async_set(eid, state, {})
        return handler

    async def scene_on(call: ServiceCall) -> None:
        for sid in ids(call):
            for eid, st in scenes[sid].items():
                hass.states.async_set(eid, st.get("state", "on"), {})

    for domain in ("light", "switch"):
        for name, state in (("turn_on", "on"), ("turn_off", "off")):
            hass.services.async_register(domain, name, setter(domain, state), schema=None)
    hass.services.async_register("scene", "turn_on", scene_on)
    assert await async_setup_component(hass, "automation", {"automation": [p["config"]]})
    await hass.async_block_till_done()
    return calls


async def test_the_motion_automation_lights_and_switches_off_a_lamp_and_a_plug(hass: HomeAssistant, freezer) -> None:
    calls = await _run(hass, freezer)
    hass.states.async_set(MOTION, "on")
    await hass.async_block_till_done()
    assert hass.states.get(LAMP).state == "on" and hass.states.get(PLUG).state == "on"
    freezer.tick(timedelta(seconds=10))
    hass.states.async_set(MOTION, "off")
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=4, seconds=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(LAMP).state == "off" and hass.states.get(PLUG).state == "off"
    assert not [c for c in calls if c.domain == "switch" and set(c.data) - {"entity_id"}]  # a switch takes no data


# --- the entity ZHA creates is the one the rules use ---------------------------------------------------

async def test_rules_use_the_switch_zha_creates_for_a_plug(hass: HomeAssistant) -> None:
    zha = MockConfigEntry(domain="zha", title="ZHA")
    zha.add_to_hass(hass)
    mac = "00:17:88:01:aa:00:00:21"
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=zha.entry_id,
                                                 connections={(dr.CONNECTION_ZIGBEE, mac)}, name="Steckdose")
    reg = er.async_get(hass)
    reg.async_get_or_create("switch", "zha", f"{mac}-1", device_id=dev.id, config_entry=zha,
                            suggested_object_id="steckdose")
    reg.async_get_or_create("switch", "zha", f"{mac}-led", device_id=dev.id, config_entry=zha,
                            suggested_object_id="steckdose_led", entity_category=EntityCategory.CONFIG)
    backup = {"bridges": [{"entry_id": "e", "resources": [
        {"id": "light-p", "type": "light", "owner": {"rid": "dev-p", "rtype": "device"}}]}],
        "ha": {"devices": {"dev-p": {"device_id": "hd", "entities": [
            {"platform": "hue", "unique_id": "light-p", "entity_id": "light.steckdose"}]}}}}
    item = {"hue_device_id": "dev-p", "mac": mac, "ha": {"entity_ids": ["light.steckdose"]}}
    ctx = HABackend(hass, bridges={}, backup=backup).rules_context({"dev-p"}, {"items": {"p": item}})
    assert ctx["light_entities"]["light-p"] == "switch.steckdose"
