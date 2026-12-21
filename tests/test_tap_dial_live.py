"""A generated tap dial automation, run in a test Home Assistant (lights and scenes simulated).

The ZHA device triggers need a ZHA device: the trigger under test is swapped for an event trigger with the same
id, so the branch it runs is the generated one, unchanged."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component

from custom_components.hue2zha.rules import generate, slug

from .test_rules_types import _ctx
from .test_tap_dial import _living_room

LAMPS = ("light.a", "light.b")


async def _home(hass: HomeAssistant, states: dict[str, int | None], trigger_ids: tuple[str, ...]) -> dict:
    h, a, b, dial, rule = _living_room()
    p = next(p for p in generate(h.resources, _ctx(h, [a, b], [a, b, dial], zha={dial["id"]: "zha-dial"}))
             if p["behavior_id"] == rule["id"])
    cfg = p["config"]
    cfg["triggers"] = [{"trigger": "event", "event_type": f"test_{t['id']}", "id": t["id"]}
                       for t in cfg["triggers"] if t["id"] in trigger_ids]
    for eid, bri in states.items():
        hass.states.async_set(eid, "off" if bri is None else "on", {} if bri is None else {"brightness": bri})
    scenes = {f"scene.{slug(sc['name'])}": sc["entities"] for sc in p["scenes"]}

    def _ids(call: ServiceCall) -> list[str]:
        ids = call.data.get("entity_id")
        return [ids] if isinstance(ids, str) else list(ids)

    async def turn_on(call: ServiceCall) -> None:
        for eid in _ids(call):
            old = hass.states.get(eid)
            cur = (old.attributes.get("brightness") if old and old.state == "on" else None)
            if "brightness_step_pct" in call.data:
                bri = min(255, round((cur or 0) + call.data["brightness_step_pct"] * 2.55))
            else:
                bri = call.data.get("brightness", cur or 128)  # without data: back to its last state
            hass.states.async_set(eid, "on", {"brightness": bri})

    async def turn_off(call: ServiceCall) -> None:
        for eid in _ids(call):
            hass.states.async_set(eid, "off", {})

    async def scene_on(call: ServiceCall) -> None:
        for sid in _ids(call):
            for eid, st in scenes[sid].items():
                hass.states.async_set(eid, st.get("state", "on"), {"brightness": st.get("brightness", 255)})

    hass.services.async_register("light", "turn_on", turn_on)
    hass.services.async_register("light", "turn_off", turn_off)
    hass.services.async_register("scene", "turn_on", scene_on)
    assert await async_setup_component(hass, "automation", {"automation": [cfg]})
    await hass.async_block_till_done()
    return scenes


async def _fire(hass: HomeAssistant, trigger_id: str) -> None:
    hass.bus.async_fire(f"test_{trigger_id}")
    await hass.async_block_till_done()


def _bri(hass: HomeAssistant) -> list[int | None]:
    return [(s.attributes.get("brightness") if (s := hass.states.get(e)).state == "on" else None) for e in LAMPS]


async def test_a_short_press_recalls_the_scene_of_its_button(hass: HomeAssistant) -> None:
    scenes = await _home(hass, {"light.a": None, "light.b": None}, ("b2_short",))
    await _fire(hass, "b2_short")
    (scene_2,) = [v for k, v in scenes.items() if k.endswith("_scene_2")]
    assert _bri(hass) == [scene_2["light.a"]["brightness"], scene_2["light.b"]["brightness"]]


async def test_a_long_press_switches_off(hass: HomeAssistant) -> None:
    await _home(hass, {"light.a": 100, "light.b": 50}, ("b3_hold",))
    await _fire(hass, "b3_hold")
    assert _bri(hass) == [None, None]
