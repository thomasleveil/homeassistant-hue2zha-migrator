"""t480u: the generated motion automation run in a test Home Assistant (lights and scenes simulated, time
moved by hand): off after the slot's delay, a pre-extinction 30 s before (half brightness, floor 3) only for
the lights the sensor switched on, and a motion during the pre-extinction recalls the slot's scene."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.hue2zha.rules import generate, slug

from .hue_factory import HueHome
from .test_rules_types import _ctx

# the "no motion for N min" timers of the automation still pending when a test ends
pytestmark = pytest.mark.parametrize("expected_lingering_timers", [True])

MOTION, LUX, LAMP = "binary_sensor.capteur_wc_motion", "sensor.capteur_wc_illuminance", "light.wc"


def _wc_rule() -> dict:
    h = HueHome()
    w = h.light("WC", "Toilette")
    sensor = h.motion("capteur WC", "Toilette")
    day = h.scene("Lecture", "Toilette", [(w, {"brightness": 80.0, "mirek": 346})])
    night = h.scene("Veilleuse", "Toilette", [(w, {"brightness": 1.0, "mirek": 454})])
    h.raw_behavior("capteur WC", "bba79770-19f1-11ec-9621-0242ac130002", {
        "settings": {"daylight_sensitivity": {"dark_threshold": 13678, "offset": 7000}},
        "source": {"rid": sensor["id"], "rtype": "device"},
        "when": {"timeslots": [
            {"on_motion": {"recall_single": [h.recall(day)]},
             "on_no_motion": {"after": {"minutes": 4}, "recall_single": [{"action": "all_off"}]},
             "start_time": {"time": {"hour": 8, "minute": 0}, "type": "time"}},
            {"on_motion": {"recall_single": [h.recall(night)]},
             "on_no_motion": {"after": {"minutes": 2}, "recall_single": [{"action": "all_off"}]},
             "start_time": {"time": {"hour": 23, "minute": 0}, "type": "time"}}]},
        "where": h.where(h.room("Toilette"))})
    sensors = {sensor["id"]: {"motion": MOTION, "illuminance": LUX}}
    return generate(h.resources, _ctx(h, [w], [w, sensor], sensors=sensors))[0]


async def _home(hass: HomeAssistant, freezer, at: str) -> tuple[dict, str]:
    await hass.config.async_set_time_zone("Europe/Paris")
    freezer.move_to(datetime.fromisoformat(at).replace(tzinfo=dt_util.get_time_zone("Europe/Paris")))
    p = _wc_rule()
    owner = next(h["entity_id"] for h in p["helpers"] if h["domain"] == "input_boolean")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {owner.split(".")[1]: {}}})
    hass.states.async_set(MOTION, "off")
    hass.states.async_set(LUX, "5")
    hass.states.async_set(LAMP, "off")
    scenes = {f"scene.{slug(sc['name'])}": sc["entities"] for sc in p["scenes"]}

    def _ids(call: ServiceCall) -> list[str]:
        ids = call.data.get("entity_id")
        return [ids] if isinstance(ids, str) else list(ids)

    async def turn_on(call: ServiceCall) -> None:
        for eid in _ids(call):
            old = hass.states.get(eid)
            bri = call.data.get("brightness", (old.attributes.get("brightness") if old and old.state == "on" else None) or 255)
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
    assert await async_setup_component(hass, "automation", {"automation": [p["config"]]})
    await hass.async_block_till_done()
    return p, owner


async def _tick(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


async def _motion(hass: HomeAssistant, freezer, seconds: float = 10) -> None:
    hass.states.async_set(MOTION, "on")
    await hass.async_block_till_done()
    await _tick(hass, freezer, seconds)
    hass.states.async_set(MOTION, "off")
    await hass.async_block_till_done()


def _bri(hass) -> int | None:
    st = hass.states.get(LAMP)
    return st.attributes.get("brightness") if st.state == "on" else None


async def test_pre_extinction_30_s_before_the_off_then_off(hass: HomeAssistant, freezer) -> None:
    _, owner = await _home(hass, freezer, "2026-12-01T10:00:00")
    await _motion(hass, freezer)
    full = _bri(hass)
    assert full and hass.states.get(owner).state == "on"
    await _tick(hass, freezer, 4 * 60 - 31)
    assert _bri(hass) == full  # not yet
    await _tick(hass, freezer, 2)
    assert _bri(hass) == max(full // 2, 3)  # pre-extinction: half, 30 s before
    await _tick(hass, freezer, 30)
    assert hass.states.get(LAMP).state == "off" and hass.states.get(owner).state == "off"


async def test_a_motion_during_the_pre_extinction_recalls_the_slot_scene(hass: HomeAssistant, freezer) -> None:
    _, owner = await _home(hass, freezer, "2026-12-01T10:00:00")
    await _motion(hass, freezer)
    full = _bri(hass)
    await _tick(hass, freezer, 4 * 60 - 20)
    assert _bri(hass) == max(full // 2, 3)
    await _motion(hass, freezer, 5)  # someone comes back while the lights are dimmed
    assert _bri(hass) == full and hass.states.get(owner).state == "on"
    await _tick(hass, freezer, 4 * 60 + 2)
    assert hass.states.get(LAMP).state == "off"


async def test_a_motion_while_lit_by_the_sensor_does_not_recall_the_scene(hass: HomeAssistant, freezer) -> None:
    """Outside the pre-extinction, the brightness changed by hand is kept (no scene recalled at each motion)."""
    await _home(hass, freezer, "2026-12-01T10:00:00")
    await _motion(hass, freezer)
    hass.states.async_set(LAMP, "on", {"brightness": 40})
    await _tick(hass, freezer, 60)
    await _motion(hass, freezer)
    assert _bri(hass) == 40


async def test_the_floor_is_3_at_night(hass: HomeAssistant, freezer) -> None:
    await _home(hass, freezer, "2026-12-01T23:30:00")
    await _motion(hass, freezer)
    hass.states.async_set(LAMP, "on", {"brightness": 4})
    await _tick(hass, freezer, 2 * 60 - 25)
    assert _bri(hass) == 3
    await _tick(hass, freezer, 30)
    assert hass.states.get(LAMP).state == "off"


async def test_lights_switched_on_by_hand_are_left_alone(hass: HomeAssistant, freezer) -> None:
    _, owner = await _home(hass, freezer, "2026-12-01T10:00:00")
    hass.states.async_set(LAMP, "on", {"brightness": 200})
    await hass.async_block_till_done()
    await _motion(hass, freezer)
    await _tick(hass, freezer, 5 * 60)
    assert _bri(hass) == 200 and hass.states.get(owner).state == "off"


@pytest.fixture(autouse=True)
def _sun(hass: HomeAssistant) -> None:
    hass.states.async_set("sun.sun", "below_horizon", {"next_setting": "2026-12-01T16:00:00+00:00"})


# --- a light of the room that does not exist (not migrated yet, renamed, removed) must not break the rule ------

GHOST = "light.deckenlampe_kuche"  # in the generated rule, never in the state machine


def _two_lights_rule() -> dict:
    h = HueHome()
    w, ghost = h.light("WC", "Toilette"), h.light("Deckenlampe Kuche", "Toilette")
    sensor = h.motion("capteur WC", "Toilette")
    day = h.scene("Lecture", "Toilette", [(w, {"brightness": 80.0, "mirek": 346}), (ghost, {"brightness": 80.0, "mirek": 346})])
    h.raw_behavior("capteur WC", "bba79770-19f1-11ec-9621-0242ac130002", {
        "source": {"rid": sensor["id"], "rtype": "device"},
        "when": {"timeslots": [
            {"on_motion": {"recall_single": [h.recall(day)]},
             "on_no_motion": {"after": {"minutes": 4}, "recall_single": [{"action": "all_off"}]},
             "start_time": {"time": {"hour": 8, "minute": 0}, "type": "time"}}]},
        "where": h.where(h.room("Toilette"))})
    sensors = {sensor["id"]: {"motion": MOTION, "illuminance": LUX}}
    return generate(h.resources, _ctx(h, [w, ghost], [w, ghost, sensor], sensors=sensors))[0]


def _state_conditions(node) -> list[dict]:
    found: list[dict] = []
    if isinstance(node, dict):
        if node.get("condition") == "state":
            found.append(node)
        for v in node.values():
            found += _state_conditions(v)
    elif isinstance(node, list):
        for v in node:
            found += _state_conditions(v)
    return found


def _off_toggle_rule() -> dict:
    """An RWL021 whose Off toggles (all off -> on again) with no scene slot to recall: a check on the lights."""
    h = HueHome()
    a, b = h.light("A", "Toilette"), h.light("B", "Toilette")
    dim = h.dimmer("Dimmer", "Toilette")
    h.accessory("Dimmer Toilette", dim, {4: {"on_short_release": {"action": "all_off"}}}, where=h.where(h.room("Toilette")))
    return generate(h.resources, _ctx(h, [a, b], [a, b, dim], zha={dim["id"]: "zha-dim"}))[0]


@pytest.mark.parametrize("rule", [_two_lights_rule, _off_toggle_rule])
def test_no_state_condition_of_the_rule_lists_light_entities(rule) -> None:
    """HA raises ConditionError (unknown entity) for a state condition over an entity that does not exist."""
    conditions = _state_conditions(rule()["config"]["actions"])
    for cond in conditions:
        ids = cond["entity_id"]
        assert isinstance(ids, str) and not ids.startswith("light."), cond


async def test_a_missing_light_does_not_stop_the_sensor_from_switching_the_others_on(hass: HomeAssistant, freezer) -> None:
    await hass.config.async_set_time_zone("Europe/Paris")
    freezer.move_to(datetime.fromisoformat("2026-12-01T10:00:00").replace(tzinfo=dt_util.get_time_zone("Europe/Paris")))
    p = _two_lights_rule()
    owner = next(h["entity_id"] for h in p["helpers"] if h["domain"] == "input_boolean")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {owner.split(".")[1]: {}}})
    hass.states.async_set(MOTION, "off")
    hass.states.async_set(LUX, "5")
    hass.states.async_set(LAMP, "off")  # GHOST has no state: the entity does not exist
    scenes = {f"scene.{slug(sc['name'])}": sc["entities"] for sc in p["scenes"]}

    async def scene_on(call: ServiceCall) -> None:
        for sid in [call.data["entity_id"]] if isinstance(call.data["entity_id"], str) else call.data["entity_id"]:
            for eid in scenes[sid]:
                if hass.states.get(eid) is not None:  # a scene does not create the entities it lists
                    hass.states.async_set(eid, "on", {"brightness": 200})

    hass.services.async_register("scene", "turn_on", scene_on)
    assert await async_setup_component(hass, "automation", {"automation": [p["config"]]})
    await hass.async_block_till_done()
    hass.states.async_set(MOTION, "on")
    await hass.async_block_till_done()
    assert hass.states.get(LAMP).state == "on"
