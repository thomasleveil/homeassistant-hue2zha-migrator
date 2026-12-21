"""The Hue action `all_off` only turns lights off: the generated rule never turns them on. (It used to be written as
a toggle for the RWL Off button: pressing Off with every light of the zone off switched them all on.)"""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component

from custom_components.hue2zha.rules import generate, slug

from .hue_factory import HueHome
from .test_rules_types import _ctx

ON, UP, DOWN, OFF = 1, 2, 3, 4
TBE = "time_based_extended"


def _rule(*, with_slots: bool) -> dict:
    """An RWL021 whose Off button is `all_off` on a zone, as in a real backup; its On button has time slots (or not)."""
    h = HueHome()
    a, b = h.light("A", "Salon"), h.light("B", "Salon")
    dim = h.dimmer("Dimmer", "Salon")
    zone = h.zone("Zone", [a, b])
    day = h.scene("Tag", "Salon", [(a, {"brightness": 80.0, "mirek": 346}), (b, {"brightness": 80.0, "mirek": 346})])
    buttons: dict[int, dict] = {OFF: {"on_short_release": {"action": "all_off"}}}
    if with_slots:
        buttons[ON] = {"on_short_release": {TBE: {"slots": h.slots((0, 0, [day])), "with_off": {"enabled": False}}}}
    h.accessory("Dimmer Salon", dim, buttons, where=h.where(zone))
    return generate(h.resources, _ctx(h, [a, b], [a, b, dim], zha={dim["id"]: "zha-dim"}))[0]


async def _press_off(hass: HomeAssistant, p: dict, lit: bool) -> tuple[list[str], list[str]]:
    """Run the automation with its ZHA triggers replaced by an event; return (light.turn_on, light.turn_off) calls."""
    config = dict(p["config"]) | {"triggers": [{"trigger": "event", "event_type": "test_press", "id": "b4_short"}]}
    scenes = {f"scene.{slug(sc['name'])}": sc["entities"] for sc in p["scenes"]}
    on: list[str] = []
    off: list[str] = []

    def ids(call: ServiceCall) -> list[str]:
        v = call.data["entity_id"]
        return [v] if isinstance(v, str) else list(v)

    async def turn_on(call: ServiceCall) -> None:
        for eid in ids(call):
            on.append(eid)
            hass.states.async_set(eid, "on", {})

    async def turn_off(call: ServiceCall) -> None:
        for eid in ids(call):
            off.append(eid)
            hass.states.async_set(eid, "off", {})

    async def scene_on(call: ServiceCall) -> None:
        for sid in ids(call):
            for eid in scenes[sid]:
                on.append(eid)
                hass.states.async_set(eid, "on", {})

    for eid in ("light.a", "light.b"):
        hass.states.async_set(eid, "on" if lit else "off", {})
    for helper in p["helpers"]:
        assert await async_setup_component(hass, helper["domain"], {helper["domain"]: {helper["entity_id"].split(".")[1]: helper["config"]}})
    hass.services.async_register("light", "turn_on", turn_on)
    hass.services.async_register("light", "turn_off", turn_off)
    hass.services.async_register("scene", "turn_on", scene_on)
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    hass.bus.async_fire("test_press")
    await hass.async_block_till_done()
    return on, off


@pytest.mark.parametrize("with_slots", [False, True])
async def test_off_with_every_light_off_changes_nothing(hass: HomeAssistant, with_slots: bool) -> None:
    on, _ = await _press_off(hass, _rule(with_slots=with_slots), lit=False)
    assert on == [] and hass.states.get("light.a").state == "off" and hass.states.get("light.b").state == "off"


@pytest.mark.parametrize("with_slots", [False, True])
async def test_off_switches_the_lights_off(hass: HomeAssistant, with_slots: bool) -> None:
    on, off = await _press_off(hass, _rule(with_slots=with_slots), lit=True)
    assert on == [] and sorted(off) == ["light.a", "light.b"]


@pytest.mark.parametrize("with_slots", [False, True])
def test_the_off_branch_has_no_condition_and_no_else(with_slots: bool) -> None:
    branch = next(b for b in _rule(with_slots=with_slots)["config"]["actions"][0]["choose"]
                  if b["conditions"][0].get("id") == "b4_short")
    assert [s.get("action") for s in branch["sequence"]] == ["light.turn_off"]
