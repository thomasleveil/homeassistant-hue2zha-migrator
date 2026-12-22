"""Helper names are English, whatever the language of Home Assistant, and an install migrated by 0.9.3 or
earlier, whose helpers carry French labels ("allumé par le capteur", "dernier appui court", "moins"...), keeps
them: the audit maps each generated helper to its old entity id when only the old one exists."""

from __future__ import annotations

import re

from custom_components.hue2zha.audit import audit_rules
from custom_components.hue2zha.rules import generate

from .test_behaviors_golden import HOMES, _bare

LABEL = re.compile(r" (index scene|index cycle|on by sensor|last short press|last long press|dim window|cycle window"
                   r"|dimming up|last press (on|off|plus|minus|right|b\d+))$")
FRENCH = ("allumé", "capteur", "appui", "fenetre", "variation", "montante", "moins", "droite")


def _proposals():
    for name, build in HOMES.items():
        resources, contexts = build()
        for ctx_name, ctx in {"empty": {}, "bare": _bare(resources), **contexts}.items():
            for p in generate(resources, ctx):
                yield f"{name}/{ctx_name}", p


def _old_config(p: dict) -> dict:
    """The automation as 0.9.3 wrote it: the same, with the old helper entity ids."""
    import json
    text = json.dumps(p["config"], ensure_ascii=False)
    for h in p["helpers"]:
        if h.get("legacy_entity_id"):
            text = re.sub(rf"\b{re.escape(h['entity_id'])}\b", h["legacy_entity_id"], text)
    return json.loads(text)


def test_every_helper_label_is_english() -> None:
    names = {h["name"] for _, p in _proposals() for h in p["helpers"]}
    assert names
    wrong = sorted(n for n in names if not LABEL.search(n))
    assert not wrong, wrong


def test_a_renamed_helper_names_its_entity_id_of_0_9_3() -> None:
    """The label part of the old name was French; the base (the remote's or the rule's name) is unchanged."""
    seen = {}
    for _, p in _proposals():
        for h in p["helpers"]:
            if "legacy_entity_id" in h:
                seen[h["entity_id"]] = h["legacy_entity_id"]
    assert seen["input_boolean.hue2zha_hall_rule_on_by_sensor"] == "input_boolean.hue2zha_hall_rule_allume_par_le_capteur"
    assert seen["input_datetime.hue2zha_button_last_short_press"] == "input_datetime.hue2zha_button_dernier_appui_court"
    assert seen["input_datetime.hue2zha_button_last_long_press"] == "input_datetime.hue2zha_button_dernier_appui_long"
    assert seen["input_number.hue2zha_button_dim_window"] == "input_number.hue2zha_button_fenetre_variation"
    assert seen["input_boolean.hue2zha_button_dimming_up"] == "input_boolean.hue2zha_button_variation_montante"
    # a per-button base keeps its tag ("plus" is English too)
    assert seen["input_number.hue2zha_dimmer_salon_plus_dim_window"] == "input_number.hue2zha_dimmer_salon_plus_fenetre_variation"
    assert seen["input_number.hue2zha_sejour_cuisine_cycle_window"] == "input_number.hue2zha_sejour_cuisine_fenetre_cycle"
    assert seen["input_datetime.hue2zha_dimmer_cuisine_last_press_on"] == "input_datetime.hue2zha_dimmer_cuisine_dernier_appui_on"
    for new, old in seen.items():
        assert new != old and new.split(".")[0] == old.split(".")[0]
        assert not any(w in new for w in FRENCH), new
    # a helper whose name did not change (index scene, index cycle) has no old id
    for _, p in _proposals():
        for h in p["helpers"]:
            if h["name"].endswith((" index scene", " index cycle")):
                assert "legacy_entity_id" not in h, h


def test_an_install_of_0_9_3_keeps_its_helpers_and_its_automations() -> None:
    """Old automation in HA, old helpers in HA, new ones absent: identical, nothing missing, nothing to create."""
    checked = 0
    for where, p in _proposals():
        if p.get("disabled") or not any("legacy_entity_id" in h for h in p["helpers"]):
            continue
        old_ids = {h.get("legacy_entity_id", h["entity_id"]) for h in p["helpers"]}
        ha = {"automations": [_old_config(p)], "scenes": p["scenes"], "states": old_ids,
              "automation_entities": {p["id"]: f"automation.{p['id']}"}, "automation_enabled": {p["id"]: True}}
        row = audit_rules([p], ha)[p["id"]]
        assert row["helpers"]["missing"] == [], (where, row["helpers"])
        assert row["status"] == "identical", (where, row["config_diff"])
        assert set(row["helpers"]["mapped"].values()) <= old_ids
        checked += 1
    assert checked


def test_new_helpers_win_over_old_ones_when_both_exist() -> None:
    """Helpers created by hand under the new name: no mapping, the automation uses them."""
    for _, p in _proposals():
        if p.get("disabled") or not any("legacy_entity_id" in h for h in p["helpers"]):
            continue
        both = {h["entity_id"] for h in p["helpers"]} | {h["legacy_entity_id"] for h in p["helpers"] if "legacy_entity_id" in h}
        ha = {"automations": [], "scenes": [], "states": both, "automation_entities": {}, "automation_enabled": {}}
        row = audit_rules([p], ha)[p["id"]]
        assert row["helpers"]["mapped"] == {} and row["helpers"]["missing"] == []
        return
    raise AssertionError("no proposal with a renamed helper")


def test_the_helper_yaml_shown_to_the_user_has_no_legacy_key() -> None:
    for _, p in _proposals():
        assert "legacy_entity_id" not in p["yaml"]
