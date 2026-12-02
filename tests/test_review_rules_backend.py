"""Review of 2026-12-02, create_rules / ha_snapshot against a real automation integration (no mocked reload):
an automation Home Assistant rejects is never reported created, a turned-off automation is never a conflict
nor adopted, Update never rewrites a blueprint automation."""

from __future__ import annotations

import yaml
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hue2zha.audit import audit_rules
from custom_components.hue2zha.backend import HABackend

REMOTE = "zha-remote-1"
HAND_MADE = f"""- id: hand_b1
  alias: bouton (à la main)
  triggers:
  - trigger: event
    event_type: zha_event
    event_data:
      device_id: {REMOTE}
  actions: []
"""
BLUEPRINT = f"""- id: bp_b1
  alias: variateur (blueprint)
  use_blueprint:
    path: hue2zha_test/remote.yaml
    input:
      remote: {REMOTE}
"""


def _prop(pid: str = "hue2zha_b1", triggers: list | None = None) -> dict:
    trig = triggers if triggers is not None else [{"trigger": "event", "event_type": "zha_event",
                                                    "event_data": {"device_id": REMOTE}}]
    return {"id": pid, "helpers": [], "scenes": [],
            "config": {"id": pid, "alias": f"Hue → ZHA: {pid}", "triggers": trig,
                       "actions": [{"action": "input_boolean.turn_on", "target": {"entity_id": "input_boolean.x"}}]}}


async def _home(hass: HomeAssistant, tmp_path, automations: str = "") -> HABackend:
    hass.config.config_dir = str(tmp_path)
    (tmp_path / "configuration.yaml").write_text("automation: !include automations.yaml\n")
    (tmp_path / "automations.yaml").write_text(automations or "[]\n")
    bp = tmp_path / "blueprints" / "automation" / "hue2zha_test"
    bp.mkdir(parents=True)
    (bp / "remote.yaml").write_text(
        "blueprint:\n  name: remote\n  domain: automation\n  input:\n    remote: {}\n"
        "triggers:\n- trigger: event\n  event_type: zha_event\n  event_data:\n    device_id: !input remote\nactions: []\n")
    assert await async_setup_component(hass, "automation", {"automation": yaml.safe_load(automations or "[]") or []})
    await hass.async_block_till_done()
    b = HABackend(hass, bridges={}, backup=None)
    b.settle = 0
    return b


async def test_d8_an_automation_rejected_at_reload_is_not_created(hass: HomeAssistant, tmp_path) -> None:
    backend = await _home(hass, tmp_path)
    good = _prop("hue2zha_good")
    bad = _prop("hue2zha_bad", [{"trigger": "no_such_trigger_platform"}])
    out = await backend.create_rules([good, bad])
    assert hass.states.get("automation.hue_zha_hue2zha_good") is not None
    assert out["created"] == ["hue2zha_good"] and out["not_loaded"] == ["hue2zha_bad"]


async def test_d6_snapshot_carries_enabled_and_audit_after_replace_is_identical(hass: HomeAssistant, tmp_path) -> None:
    backend = await _home(hass, tmp_path, HAND_MADE)
    out = await backend.create_rules([_prop()], modes={"hue2zha_b1": "replace"})
    assert out["created"] == ["hue2zha_b1"] and out["disabled"] == ["automation.bouton_a_la_main"]
    snap = await backend.ha_snapshot()
    assert snap["automation_enabled"] == {"hand_b1": False, "hue2zha_b1": True}
    row = audit_rules([_prop()], snap)["hue2zha_b1"]
    assert row["status"] == "identical"


async def test_d6_adopt_never_records_a_disabled_automation(hass: HomeAssistant, tmp_path) -> None:
    backend = await _home(hass, tmp_path, HAND_MADE)
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.bouton_a_la_main"}, blocking=True)
    out = await backend.create_rules([_prop()], modes={"hue2zha_b1": "adopt"})
    assert "hand_b1" not in out["adopted"].values()


async def test_d5_update_never_rewrites_a_blueprint_automation(hass: HomeAssistant, tmp_path) -> None:
    backend = await _home(hass, tmp_path, BLUEPRINT)
    before = (tmp_path / "automations.yaml").read_text()
    out = await backend.create_rules([_prop()], modes={"hue2zha_b1": "update"})
    assert (tmp_path / "automations.yaml").read_text() == before
    assert out["created"] == [] and out["conflicts"] == ["hue2zha_b1"]
