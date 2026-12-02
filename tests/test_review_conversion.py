"""Review of 2026-12-02, conversion layer: each test proves one defect of the generated rules.

Timing defects (motion rules) run the generated automation in a test Home Assistant with the clock moved by
hand, as test_motion_live.py does; the audit defects are pure."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify as ha_slugify
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.hue2zha.audit import adapt, audit_rules
from custom_components.hue2zha.rules import generate, slug

from .hue_factory import HueHome
from .test_rules_types import _ctx

LAMP, LAMP2 = "light.wc", "light.wc2"


def _wc(n_sensors: int = 1, n_lamps: int = 1) -> dict:
    """WC rule: 08:00 slot off after 4 min, 23:00 slot off after 2 min; one sensor or a group of them."""
    h = HueHome()
    lamps = [h.light("WC" if i == 0 else f"WC{i + 1}", "Toilette") for i in range(n_lamps)]
    sens = [h.motion(f"capteur {i}", "Toilette") for i in range(n_sensors)]
    day = h.scene("Lecture", "Toilette", [(w, {"brightness": 80.0, "mirek": 346}) for w in lamps])
    night = h.scene("Veilleuse", "Toilette", [(w, {"brightness": 1.0, "mirek": 454}) for w in lamps])
    src = ({"rid": sens[0]["id"], "rtype": "device"} if n_sensors == 1 else
           {"rid": h.service_group("grp", sens)["id"], "rtype": "service_group"})
    h.raw_behavior("capteur WC", "bba79770-19f1-11ec-9621-0242ac130002", {
        "source": src,
        "when": {"timeslots": [
            {"on_motion": {"recall_single": [h.recall(day)]},
             "on_no_motion": {"after": {"minutes": 4}, "recall_single": [{"action": "all_off"}]},
             "start_time": {"time": {"hour": 8, "minute": 0}, "type": "time"}},
            {"on_motion": {"recall_single": [h.recall(night)]},
             "on_no_motion": {"after": {"minutes": 2}, "recall_single": [{"action": "all_off"}]},
             "start_time": {"time": {"hour": 23, "minute": 0}, "type": "time"}}]},
        "where": h.where(h.room("Toilette"))})
    sensors = {s["id"]: {"motion": f"binary_sensor.m{i}", "illuminance": f"sensor.l{i}"} for i, s in enumerate(sens)}
    return generate(h.resources, _ctx(h, lamps, [*lamps, *sens], sensors=sensors))[0]


async def _home(hass: HomeAssistant, freezer, at: str, *, sensors: int = 1, lamps: int = 1) -> tuple[dict, str]:
    await hass.config.async_set_time_zone("Europe/Paris")
    freezer.move_to(datetime.fromisoformat(at).replace(tzinfo=dt_util.get_time_zone("Europe/Paris")))
    p = _wc(sensors, lamps)
    owner = next(h["entity_id"] for h in p["helpers"] if h["domain"] == "input_boolean")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {owner.split(".")[1]: {}}})
    for i in range(sensors):
        hass.states.async_set(f"binary_sensor.m{i}", "off")
        hass.states.async_set(f"sensor.l{i}", "5")
    for i in range(lamps):
        hass.states.async_set(LAMP if i == 0 else f"light.wc{i + 1}", "off")
    hass.states.async_set("sun.sun", "below_horizon", {"next_setting": "2026-12-01T16:00:00+00:00"})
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
                if hass.states.get(eid).state != "unavailable":  # a lamp cut at the wall stays unreachable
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


async def _set(hass: HomeAssistant, eid: str, value: str) -> None:
    hass.states.async_set(eid, value)
    await hass.async_block_till_done()


def _bri(hass, eid: str = LAMP) -> int | None:
    st = hass.states.get(eid)
    return st.attributes.get("brightness") if st.state == "on" else None


# --- 1. slot boundary: the delay is the one of the slot current when the lights should go off ------------

@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_d1_off_at_the_slot_change_when_the_new_slot_delay_is_already_over(hass: HomeAssistant, freezer) -> None:
    """Motion ends 22:57 (slot 08:00, 4 min); at 23:00 the slot is 23:00 (2 min) and 3 min have passed: off."""
    _, owner = await _home(hass, freezer, "2026-12-01T22:56:50")
    await _set(hass, "binary_sensor.m0", "on")
    await _tick(hass, freezer, 10)
    await _set(hass, "binary_sensor.m0", "off")  # 22:57:00
    assert hass.states.get(LAMP).state == "on"
    await _tick(hass, freezer, 150)  # 22:59:30: still the 4 min slot, 2.5 min without motion
    assert hass.states.get(LAMP).state == "on"
    await _tick(hass, freezer, 31)  # 23:00:01
    assert hass.states.get(LAMP).state == "off" and hass.states.get(owner).state == "off"


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_d1_pre_extinction_at_the_slot_change(hass: HomeAssistant, freezer) -> None:
    """Motion ends 22:58:20; at 23:00 the 2 min slot is 30 s from its off: half brightness now, off at 23:00:20."""
    await _home(hass, freezer, "2026-12-01T22:58:10")
    await _set(hass, "binary_sensor.m0", "on")
    await _tick(hass, freezer, 10)
    await _set(hass, "binary_sensor.m0", "off")  # 22:58:20
    full = _bri(hass)
    for _ in range(10):  # until 22:59:59: the 08:00 slot (4 min) is far from its off, nothing changes
        await _tick(hass, freezer, 9.9)
        assert _bri(hass) == full, dt_util.now()
    await _tick(hass, freezer, 2)  # 23:00:01
    assert _bri(hass) == max(full // 2, 3)
    await _tick(hass, freezer, 20)  # 23:00:21
    assert hass.states.get(LAMP).state == "off"


# --- 2. grouped sensors: every sensor without motion for the whole delay -----------------------------------

@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_d2_grouped_sensors_wait_for_the_last_motion_on_any_of_them(hass: HomeAssistant, freezer) -> None:
    await _home(hass, freezer, "2026-12-01T10:00:00", sensors=2)
    await _set(hass, "binary_sensor.m0", "on")
    await _tick(hass, freezer, 5)
    await _set(hass, "binary_sensor.m0", "off")  # t0: sensor 0 quiet from now
    full = _bri(hass)
    await _tick(hass, freezer, 200)
    await _set(hass, "binary_sensor.m1", "on")  # t0+200 s: someone is still there, sensor 1
    await _tick(hass, freezer, 5)
    await _set(hass, "binary_sensor.m1", "off")  # t0+205 s
    await _tick(hass, freezer, 40)  # t0+245 s: sensor 0 quiet for 4 min, sensor 1 for 40 s only
    assert _bri(hass) == full  # neither dimmed nor off
    await _tick(hass, freezer, 4 * 60 - 40 - 29)  # 211 s after the last motion: pre-extinction
    assert _bri(hass) == max(full // 2, 3)
    await _tick(hass, freezer, 30)  # 4 min 1 s after the last motion
    assert hass.states.get(LAMP).state == "off"


# --- 3. a lamp cut at the wall (unavailable) is not "on" ---------------------------------------------------

@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_d3_an_unavailable_lamp_does_not_block_the_motion_rule(hass: HomeAssistant, freezer) -> None:
    _, owner = await _home(hass, freezer, "2026-12-01T10:00:00", lamps=2)
    await _set(hass, LAMP2, "unavailable")
    await _set(hass, "binary_sensor.m0", "on")
    assert hass.states.get(LAMP).state == "on" and hass.states.get(owner).state == "on"


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_d3_flag_reset_when_the_last_lit_lamp_goes_off_and_the_other_is_unavailable(hass: HomeAssistant, freezer) -> None:
    _, owner = await _home(hass, freezer, "2026-12-01T10:00:00", lamps=2)
    await _set(hass, "binary_sensor.m0", "on")
    await _set(hass, "binary_sensor.m0", "off")
    assert hass.states.get(owner).state == "on"
    await _set(hass, LAMP2, "unavailable")  # cut at the wall
    await _set(hass, LAMP, "off")  # switched off by hand
    assert hass.states.get(owner).state == "off"  # the next motion may switch them on again


# --- 4. hand-made motion automations are visible to the audit ----------------------------------------------

MOTION_GEN = {
    "id": "hue2zha_wc", "behavior": "capteur WC", "disabled": False, "devices": ["hue-s"],
    "config": {"id": "hue2zha_wc", "alias": "Hue → ZHA: capteur WC",
               "triggers": [{"trigger": "state", "entity_id": "binary_sensor.capteur_wc_motion", "to": "on", "id": "motion"},
                            {"trigger": "state", "entity_id": "binary_sensor.capteur_wc_motion", "to": "off",
                             "for": {"minutes": 4}, "id": "no_motion_4"}],
               "actions": [{"choose": [{"conditions": [{"condition": "trigger", "id": "motion"}],
                                        "sequence": [{"action": "scene.turn_on", "target": {"entity_id": "scene.hue2zha_toilette_lecture"}}]},
                                       {"conditions": [{"condition": "trigger", "id": "no_motion_4"}],
                                        "sequence": [{"action": "light.turn_off", "target": {"entity_id": ["light.wc"]}}]}]}]},
    "helpers": [], "scenes": [{"id": "hue2zha_toilette_lecture", "name": "hue2zha – Toilette Lecture",
                               "entities": {"light.wc": {"state": "on", "brightness": 203}}}],
}


def _ha(automations=(), scenes=(), states=(), enabled=None) -> dict:
    out = {"automations": list(automations), "scenes": list(scenes), "states": set(states),
           "automation_entities": {a["id"]: f"automation.{a['id']}" for a in automations}}
    if enabled is not None:
        out["automation_enabled"] = enabled
    return out


def test_d4_hand_made_motion_automation_on_the_same_sensor_and_lights_is_a_conflict() -> None:
    hand = {"id": "wc_hand", "alias": "WC (à la main)",
            "triggers": [{"trigger": "state", "entity_id": ["binary_sensor.capteur_wc_motion"], "to": "on"}],
            "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.wc"}}]}
    row = audit_rules([MOTION_GEN], _ha([hand]))["hue2zha_wc"]
    assert row["status"] == "conflict"
    assert [(a["id"], a["by"]) for a in row["automations"]] == [("wc_hand", "entity")]


def test_d4_legacy_single_trigger_dict_is_read() -> None:
    legacy = {"id": "wc_legacy", "alias": "WC legacy",
              "trigger": {"platform": "state", "entity_id": "binary_sensor.capteur_wc_motion", "to": "on"},
              "action": [{"service": "light.turn_on", "entity_id": "light.wc"}]}
    remote = {"id": "btn_legacy", "alias": "button legacy",
              "trigger": {"platform": "device", "domain": "zha", "device_id": "zha-b", "type": "remote_button_short_press"},
              "action": []}
    gen_btn = {"id": "hue2zha_b", "config": {"id": "hue2zha_b", "triggers": [
        {"trigger": "device", "domain": "zha", "device_id": "zha-b", "type": "remote_button_short_press"}], "actions": []}}
    rows = audit_rules([MOTION_GEN, gen_btn], _ha([legacy, remote]))
    assert rows["hue2zha_wc"]["status"] == "conflict" and [a["id"] for a in rows["hue2zha_wc"]["automations"]] == ["wc_legacy"]
    assert rows["hue2zha_b"]["status"] == "conflict" and [a["id"] for a in rows["hue2zha_b"]["automations"]] == ["btn_legacy"]


def test_d4_an_automation_that_only_watches_the_sensor_is_not_a_conflict() -> None:
    notify = {"id": "wc_notify", "alias": "notification",
              "triggers": [{"trigger": "state", "entity_id": "binary_sensor.capteur_wc_motion", "to": "on"}],
              "actions": [{"action": "notify.mobile_app", "data": {"message": "mouvement WC"}}]}
    row = audit_rules([MOTION_GEN], _ha([notify]))["hue2zha_wc"]
    assert row["status"] == "missing" and row["automations"] == []


# --- 5. Update never rewrites a blueprint automation, never leaves two enabled silently --------------------

BTN = {"id": "hue2zha_b1", "disabled": False, "helpers": [], "scenes": [],
       "config": {"id": "hue2zha_b1", "alias": "Hue → ZHA: b1",
                  "triggers": [{"trigger": "device", "domain": "zha", "device_id": "zha-b1", "type": "remote_button_short_press"}],
                  "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.x"}}]}}
BLUEPRINT = {"id": "bp_b1", "alias": "blueprint", "use_blueprint": {"path": "x.yaml", "input": {"remote": "zha-b1"}}}
HAND = {"id": "hand_b1", "alias": "à la main",
        "triggers": [{"trigger": "device", "domain": "zha", "device_id": "zha-b1", "type": "remote_button_short_press"}],
        "actions": []}


def test_d5_update_is_not_offered_on_a_blueprint_automation() -> None:
    ha = _ha([BLUEPRINT])
    row = audit_rules([BTN], ha)["hue2zha_b1"]
    assert row["status"] == "conflict" and "update" not in row["actions"] and row["update_blocked"] == "blueprint"
    assert "use_blueprint" not in adapt(BTN, row, ha, "update")["config"]  # whatever is written is ours


def test_d5_update_with_our_own_and_a_hand_made_one_does_not_leave_two() -> None:
    ha = _ha([BTN["config"], HAND])
    row = audit_rules([BTN], ha)["hue2zha_b1"]
    assert row["status"] == "conflict" and "update" not in row["actions"] and row["update_blocked"] == "several"


def test_d5_update_with_a_hand_made_one_and_a_blueprint_rewrites_neither_silently() -> None:
    row = audit_rules([BTN], _ha([HAND, BLUEPRINT]))["hue2zha_b1"]
    assert "update" not in row["actions"] and row["update_blocked"] == "several"


# --- 6. a turned-off automation is listed, never a conflict ------------------------------------------------

def test_d6_a_disabled_hand_made_automation_is_not_a_conflict() -> None:
    ha = _ha([BTN["config"], HAND], enabled={"hue2zha_b1": True, "hand_b1": False})
    row = audit_rules([BTN], ha)["hue2zha_b1"]
    assert row["status"] == "identical" and row["duplicate"] is False
    assert {a["id"]: a["enabled"] for a in row["automations"]} == {"hue2zha_b1": True, "hand_b1": False}


# --- 7. helper / scene ids are Home Assistant's own slugs --------------------------------------------------

@pytest.mark.parametrize("name", [
    "hue2zha chambre sœur index scene", "hue2zha Straße dernier appui court", "hue2zha Søren øst fenetre cycle",
    "hue2zha – Séjour+Cuisine Lecture", "hue2zha Œil-de-bœuf allumé par le capteur", "hue2zha Æble ½ variation",
    "hue2zha ŁÓDŹ ﬁn", "hue2zha 日本 lampe", "hue2zha  double  espace__", "—", "",
])
def test_d7_slug_is_home_assistant_slugify(name: str) -> None:
    assert slug(name) == ha_slugify(name)
