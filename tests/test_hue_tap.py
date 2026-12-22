"""The Hue Tap (ZGPSWITCH, Zigbee Green Power) migrated to ZHA, on the user's choice only.

ZHA takes Green Power devices since Home Assistant 2026.11.0 and zha-quirks 2.4.1 ships a Hue Tap quirk
(philips/hue_tap.py: four event entities button_1 to button_4, press only, source ids 0x00400000 to
0x004FFFFF). Nothing here is validated on a real Tap: the Tap is excluded by default, the user includes it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import async_mock_service
from zigpy.zgp.util import synthetic_ieee

from custom_components.hue2zha import devices
from custom_components.hue2zha.backend import HABackend
from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import (
    PlanError,
    build_plan,
    execution_order,
    only_room,
    set_flags,
    set_room,
)
from custom_components.hue2zha.rules import generate

from .fakes import FakeHomeAssistant, FakeHue, FakeZha
from .hue_factory import HueHome
from .test_runner import MockBackend, _runner

REAL = {"dry_run": False, "confirm": "MIGRATE"}
I18N = Path(__file__).parent.parent / "custom_components" / "hue2zha" / "frontend" / "i18n"


def _plan(h: HueHome) -> dict:
    plan = build_plan([{"entry_id": "b1", "title": "Bridge", "norm": normalize(h.resources), "ha": {}}])
    plan["backup_id"] = "backup"
    return plan


def _item(plan: dict, dev: dict) -> dict:
    return plan["items"][f"b1:{dev['id']}"]


def _source(dev: dict, h: HueHome) -> str:
    return h.svc(dev, "zgp_connectivity")[0]["source_id"]


# --- 1. in the plan, excluded by default, selectable ------------------------------------------------------

def test_a_tap_is_in_the_plan_excluded_by_default_and_the_user_can_include_it() -> None:
    h = HueHome()
    lamp = h.light("Lamp", "Salon")
    tap = h.tap("Tap", "Salon")
    plan = _plan(h)
    item = _item(plan, tap)
    assert item["category"] == "hue_tap"
    assert item["excluded"] and item["state"] == "skipped" and item["exclusion_reason"] == "hue_tap_opt_in"
    assert item["pairing"]["method"] == "green_power_channel" and item["needs_user_action"]
    assert execution_order(plan) == [_item(plan, lamp)["id"]]  # nothing changed: exactly as before

    set_flags(plan, item["id"], excluded=False)
    assert item["state"] == "pending" and not item["excluded"] and item["exclusion_reason"] is None
    assert execution_order(plan) == [_item(plan, lamp)["id"], item["id"]]  # battery-less: last of its room


def test_selecting_a_whole_room_does_not_include_the_tap() -> None:
    """Opt-in means one deliberate choice on the Tap itself: "all the room" and "only this room" leave it out."""
    h = HueHome()
    h.light("Lamp", "Salon")
    tap = h.tap("Tap", "Salon")
    plan = _plan(h)
    set_room(plan, "Salon", included=False)
    set_room(plan, "Salon", included=True)
    assert _item(plan, tap)["excluded"]
    only_room(plan, "Salon")
    assert _item(plan, tap)["excluded"] and _item(plan, tap)["exclusion_reason"] == "hue_tap_opt_in"


def test_a_tap_excluded_again_keeps_its_opt_in_reason() -> None:
    h = HueHome()
    h.light("Lamp", "Salon")
    tap = h.tap("Tap", "Salon")
    plan = _plan(h)
    set_flags(plan, _item(plan, tap)["id"], excluded=False)
    set_flags(plan, _item(plan, tap)["id"], excluded=True)
    assert _item(plan, tap)["exclusion_reason"] == "hue_tap_opt_in"
    set_room(plan, "Salon", included=True)
    assert _item(plan, tap)["excluded"]


def test_a_tap_whose_source_id_the_quirk_does_not_cover_stays_out() -> None:
    """Outside 0x00400000-0x004FFFFF the ZHA Hue Tap quirk does not apply (no button entities), and a source
    id read in the wrong byte order lands there too: it cannot be included."""
    h = HueHome()
    tap = h.tap("Tap", "Salon", source_id="00:00:00:00:00:aa:00:01")
    plan = _plan(h)
    item = _item(plan, tap)
    assert item["excluded"] and item["exclusion_reason"] == "hue_tap_unrecognized"
    with pytest.raises(PlanError):
        set_flags(plan, item["id"], excluded=False)
    assert item["excluded"] and item["state"] == "skipped"


# --- 6. other Green Power switches ---------------------------------------------------------------------

def test_other_green_power_switches_are_not_handled_and_cannot_be_included() -> None:
    h = HueHome()
    sw = h.gp_switch("Friends of Hue", "Salon")
    plan = _plan(h)
    item = _item(plan, sw)
    assert item["category"] == "green_power" and item["pairing"]["method"] == "not_supported"
    assert item["excluded"] and item["exclusion_reason"] == "green_power_not_handled"
    with pytest.raises(PlanError):
        set_flags(plan, item["id"], excluded=False)
    assert item["excluded"]


# --- 4. the Tap is recognized in ZHA ------------------------------------------------------------------

def test_the_zha_address_of_a_tap_is_zigpys_synthetic_ieee_of_its_source_id() -> None:
    """zigpy registers a SrcID Green Power device under synthetic_ieee(src_id) (zigpy/zgp/util.py) and ZHA
    puts str(ieee) in the device registry connections; the bridge writes the source id as 8 bytes, the
    four zero bytes first."""
    h = HueHome()
    tap = h.tap("Tap", "Salon", source_id="00:00:00:00:00:4A:BC:DE")
    item = _item(_plan(h), tap)
    assert item["mac"] == str(synthetic_ieee(0x004ABCDE)) == "00:00:00:00:00:4a:bc:de"
    assert devices.green_power_ieee("00:00:00:00:00:4A:BC:DE") == str(synthetic_ieee(0x004ABCDE))
    for bad in (None, "", "00:17:88:01:aa:00:00:01", "00:00:00:00:00:4a:bc", "00:00:00:00:00:4a:bc:zz"):
        assert devices.green_power_ieee(bad) is None


async def test_the_tap_join_is_detected_on_that_address() -> None:
    h = HueHome()
    tap = h.tap("Tap", "Salon")
    plan = _plan(h)
    item = _item(plan, tap)
    ha = FakeHomeAssistant()
    zha = FakeZha(ha)
    backend = HABackend.from_ports(hue=FakeHue(), zha=zha, ha=ha, backup=None)
    backend.settle = 0
    assert not await backend.wait_joined(item, 0.01)
    zha.join(str(synthetic_ieee(int(_source(tap, h).replace(":", ""), 16))), ("event.tap_button_1",))
    assert await backend.wait_joined(item, 0.01)


# --- 2. the channel, checked before anything is deleted -------------------------------------------------

def _tap_plan() -> tuple[dict, dict]:
    h = HueHome()
    tap = h.tap("Tap", "Salon")
    plan = _plan(h)
    set_flags(plan, _item(plan, tap)["id"], excluded=False)
    return plan, _item(plan, tap)


@pytest.mark.parametrize(("channel", "code"), [(12, "zgp_channel_wrong"), (26, "zgp_channel_wrong"),
                                               (None, "zgp_channel_unknown")])
async def test_a_tap_is_not_deleted_from_the_bridge_unless_zha_runs_on_a_green_power_channel(channel, code) -> None:
    plan, item = _tap_plan()
    backend = MockBackend()
    backend.channel = channel
    runner, _ = _runner(plan, backend)
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert ("delete", "Tap") not in backend.calls and ("permit", "Tap") not in backend.calls
    assert item["state"] == "failed" and item["failed_step"] == "remove_from_hue"
    assert item.get("error_code") == code and not item.get("removed_from_hue")


@pytest.mark.parametrize("channel", [11, 15, 20, 25])
async def test_on_a_green_power_channel_the_tap_is_deleted_and_its_gesture_awaited(channel) -> None:
    plan, item = _tap_plan()
    backend = MockBackend()
    backend.channel = channel
    runner, _ = _runner(plan, backend)
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert ("delete", "Tap") in backend.calls
    assert item["state"] == "restored"


def test_the_hue_tap_family_declares_the_channels_and_the_quirk() -> None:
    gp = devices.REGISTRY.green_power_switch("ZGPSWITCH")
    assert gp is not None and gp.channels == frozenset({11, 15, 20, 25})
    assert gp.covers("00:00:00:00:00:40:00:00") and gp.covers("00:00:00:00:00:4f:ff:ff")
    assert not gp.covers("00:00:00:00:00:50:00:00") and not gp.covers("00:00:00:00:00:3f:ff:ff")
    assert dict(gp.entities) == {1: "button_1", 2: "button_2", 3: "button_3", 4: "button_4"}
    assert devices.REGISTRY.green_power_switch("FOHSWITCH") is None


# --- 5. automations of a migrated Tap: its event entities, press only --------------------------------------

def _bedroom(**buttons):
    h = HueHome()
    c1 = h.light("C1", "Chambre")
    tap = h.tap("Tap chambre", "Chambre")
    lecture = h.scene("Lecture", "Chambre", [(c1, {"brightness": 80.0, "mirek": 300})])
    room = h.where(h.room("Chambre"))
    cfg = {1: {"on_short_release": {"action": "all_off"}, "where": room},
           3: {"on_short_release": {"recall_single_extended": {"actions": [h.recall(lecture)], "with_off": {"enabled": True}}},
               "where": room}}
    cfg.update(buttons)
    h.accessory("Tap chambre", tap, cfg)
    return h, c1, tap


def _ctx(h, c1, tap, *, events=None, migrated=True):
    return {"light_entities": {h.svc(c1, "light")[0]["id"]: "light.c1"},
            "migrated": {c1["id"], tap["id"]} if migrated else {c1["id"]},
            "zha_device_ids": {tap["id"]: "zha-tap"} if migrated else {}, "hue_device_ids": {tap["id"]: "hue-tap"},
            "sensor_entities": {}, "event_entities": {tap["id"]: events} if events else {}}


EVENTS = {f"button_{i}": f"event.tap_chambre_button_{i}" for i in range(1, 5)}


def test_a_migrated_tap_fires_on_its_zha_event_entities() -> None:
    h, c1, tap = _bedroom()
    p = generate(h.resources, _ctx(h, c1, tap, events=EVENTS))[0]
    triggers = p["config"]["triggers"]
    assert triggers == [
        {"trigger": "state", "entity_id": "event.tap_chambre_button_1", "not_from": "unavailable",
         "not_to": "unavailable", "id": "b1_short"},
        {"trigger": "state", "entity_id": "event.tap_chambre_button_3", "not_from": "unavailable",
         "not_to": "unavailable", "id": "b3_short"},
    ]
    assert "zha_trigger_to_check" in p["notes"]  # read in the quirk, never seen on a real Tap
    assert "entity_id_placeholder" not in p["notes"] and "device_id_placeholder" not in p["notes"]


def test_event_entities_unknown_at_generation_get_a_placeholder_and_a_note() -> None:
    h, c1, tap = _bedroom()
    p = generate(h.resources, _ctx(h, c1, tap))[0]
    assert [t["entity_id"] for t in p["config"]["triggers"]] == ["<ZHA event entity: Tap chambre button_1>",
                                                                 "<ZHA event entity: Tap chambre button_3>"]
    assert "entity_id_placeholder" in p["notes"]


def test_hold_and_release_of_a_migrated_tap_are_reported_not_dropped_silently() -> None:
    h2 = HueHome()
    c1 = h2.light("C1", "Chambre")
    tap = h2.tap("Tap chambre", "Chambre")
    room = h2.where(h2.room("Chambre"))
    h2.accessory("Tap chambre", tap, {1: {"on_short_release": {"action": "all_off"},
                                          "on_repeat": {"action": "dim_alternate"},
                                          "on_long_release": {"action": "all_off"}, "where": room}})
    p = generate(h2.resources, _ctx(h2, c1, tap, events=EVENTS))[0]
    assert [t["id"] for t in p["config"]["triggers"]] == ["b1_short"]
    assert "tap_press_only" in p["notes"]
    assert not [hp for hp in p["helpers"] if "dimming_up" in hp["entity_id"] or "long_press" in hp["entity_id"]]
    # left on the bridge, the same rule keeps its hue_event triggers as before
    q = generate(h2.resources, _ctx(h2, c1, tap, migrated=False) | {"migrated": {c1["id"]}})[0]
    assert all(t["event_type"] == "hue_event" for t in q["config"]["triggers"]) and "tap_press_only" not in q["notes"]


async def test_the_generated_automation_runs_when_a_tap_button_fires(hass: HomeAssistant) -> None:
    h, c1, tap = _bedroom()
    p = generate(h.resources, _ctx(h, c1, tap, events=EVENTS))[0]
    off = async_mock_service(hass, "light", "turn_off")
    async_mock_service(hass, "scene", "turn_on")
    hass.states.async_set("light.c1", "on")
    hass.states.async_set("event.tap_chambre_button_1", "unknown", {"event_type": None})
    assert await async_setup_component(hass, "automation", {"automation": [p["config"]]})
    await hass.async_block_till_done()
    hass.states.async_set("event.tap_chambre_button_1", "2026-12-02T10:00:00.000+00:00", {"event_type": "press_start"})
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in off] == [["light.c1"]]
    hass.states.async_set("event.tap_chambre_button_1", "unavailable")  # the Tap removed: nothing fires
    hass.states.async_set("event.tap_chambre_button_1", "2026-12-02T10:00:00.000+00:00", {"event_type": "press_start"})
    await hass.async_block_till_done()
    assert len(off) == 1


def test_the_backend_finds_the_event_entities_of_a_migrated_tap() -> None:
    h = HueHome()
    tap = h.tap("Tap", "Salon")
    plan = _plan(h)
    item = _item(plan, tap)
    ha = FakeHomeAssistant()
    zha = FakeZha(ha)
    device = zha.join(item["mac"])
    for i in (1, 2, 3, 4):
        ha.add_entity(f"event.tap_button_{i}", device_id=device.id, unique_id=f"{item['mac']}-button_{i}")
    ha.add_entity("sensor.tap_rssi", device_id=device.id, unique_id=f"{item['mac']}-rssi")
    backend = HABackend.from_ports(hue=FakeHue(), zha=zha, ha=ha, backup={"bridges": [], "ha": {"devices": {}}})
    ctx = backend.rules_context({tap["id"]}, plan)
    assert ctx["event_entities"][tap["id"]] == {f"button_{i}": f"event.tap_button_{i}" for i in (1, 2, 3, 4)}
    assert ctx["zha_device_ids"][tap["id"]] == device.id


# --- 3. the panel says it, in English and French ---------------------------------------------------------

@pytest.mark.parametrize("lang", ["en", "fr"])
def test_the_panel_explains_the_tap_in_both_languages(lang: str) -> None:
    text = (I18N / f"{lang}.js").read_text(encoding="utf-8")
    for key in ("hue_tap_opt_in", "hue_tap_unrecognized", "green_power_not_handled", "green_power_channel",
                "tap_press_only", "entity_id_placeholder", "zgp_channel_wrong", "zgp_channel_unknown"):
        assert re.search(rf"\b{key}:", text), key
    assert re.search(r"\bhue_tap:", text)  # category
    pairing = re.search(r'green_power_channel: "([^"]*)"', text).group(1)
    for fact in ("11", "15", "20", "25", "10 s"):
        assert fact in pairing, fact
    old = re.search(r'green_power_unsupported: "([^"]*)"', text).group(1)  # plans stored by an older version
    assert "ZHA" not in old
