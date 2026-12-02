"""Backup (what Hue did) vs current Home Assistant (what exists now): identical / different / missing /
conflicting with an automation made by hand; the actions (adopt / update / replace / create) never double
an automation and never drop silently what the user added to a scene. Pure."""

from __future__ import annotations

from custom_components.hue2zha.audit import adapt, audit_rules, extra_in_ha

ZHA = "zha-bouton"
GEN = {
    "id": "hue2zha_b1", "behavior": "Smart button", "disabled": False, "devices": ["hue-b"],
    "config": {"id": "hue2zha_b1", "alias": "Hue → ZHA: Smart button",
               "triggers": [{"trigger": "device", "domain": "zha", "device_id": ZHA, "type": "remote_button_short_press"}],
               "actions": [{"action": "input_number.set_value", "target": {"entity_id": "input_number.hue2zha_sejour_cuisine_index_scene"}},
                           {"action": "scene.turn_on", "target": {"entity_id": "scene.hue2zha_sejour_cuisine_lecture"}}]},
    "helpers": [{"entity_id": "input_number.hue2zha_sejour_cuisine_index_scene"},
                {"entity_id": "input_number.hue2zha_sejour_cuisine_fenetre_cycle"},
                {"entity_id": "input_datetime.hue2zha_bouton_bureau_dernier_appui_court"}],
    "scenes": [{"id": "hue2zha_sejour_cuisine_lecture", "name": "hue2zha – Séjour+Cuisine Lecture",
                "entities": {"light.canape": {"state": "on", "brightness": 203, "color_temp_kelvin": 2890}}}],
}
MANUAL = {"id": "hue2zha_bouton_bureau", "alias": "hue2zha – bouton bureau",
          "triggers": [{"trigger": "device", "domain": "zha", "device_id": ZHA, "type": "remote_button_short_press"}],
          "actions": [{"action": "input_number.set_value", "target": {"entity_id": "input_number.hue2zha_bouton_bureau_index_scene"}},
                      {"variables": {"w": "{{ states('input_number.hue2zha_bouton_bureau_fenetre_cycle') }}"}}]}
BLUEPRINT = {"id": "hue2zha_variateur_bureau", "alias": "variateur",
             "use_blueprint": {"path": "x.yaml", "input": {"remote": ZHA}}}
SCENE_WITH_CORNER = {"id": "hue2zha_sejour_cuisine_lecture", "name": "hue2zha – Séjour+Cuisine Lecture",
                     "entities": {"light.canape": {"state": "on", "brightness": 203, "color_temp_kelvin": 2890, "friendly_name": "Canapé"},
                                  "light.bureau_lampe_corner": {"state": "on", "brightness": 150}}}


def _ha(automations=(), scenes=(), states=()) -> dict:
    return {"automations": list(automations), "scenes": list(scenes), "states": set(states),
            "automation_entities": {a["id"]: f"automation.{a['id']}" for a in automations}}


def test_nothing_in_ha_is_missing_and_offers_create() -> None:
    row = audit_rules([GEN], _ha())["hue2zha_b1"]
    assert row["status"] == "missing" and row["actions"] == ["create"] and row["automations"] == []
    assert row["scenes"][0]["status"] == "missing"
    assert row["helpers"]["missing"] == [h["entity_id"] for h in GEN["helpers"]]


def test_automations_made_by_hand_on_the_same_remote_are_a_conflict_not_a_double() -> None:
    row = audit_rules([GEN], _ha([MANUAL, BLUEPRINT], [SCENE_WITH_CORNER]))["hue2zha_b1"]
    # used to offer "update" here (review defect 5: it rewrote one of two enabled automations, both kept firing)
    assert row["status"] == "conflict" and row["actions"] == ["adopt", "replace"] and row["update_blocked"] == "several"
    assert [a["id"] for a in row["automations"]] == ["hue2zha_bouton_bureau", "hue2zha_variateur_bureau"]
    assert row["duplicate"] is True  # two automations already fire on this remote
    # the helpers made by hand stand for the generated ones (same role: index, cycle window)
    assert row["helpers"]["mapped"] == {"input_number.hue2zha_sejour_cuisine_index_scene": "input_number.hue2zha_bouton_bureau_index_scene",
                                        "input_number.hue2zha_sejour_cuisine_fenetre_cycle": "input_number.hue2zha_bouton_bureau_fenetre_cycle"}
    scene = row["scenes"][0]
    assert scene["status"] == "different" and scene["added_by_user"] == ["light.bureau_lampe_corner"]
    assert scene["changed"] == {} and scene["removed"] == []  # friendly_name is not a difference


def test_update_keeps_the_hand_made_id_helpers_and_scene_additions() -> None:
    ha = _ha([MANUAL], [SCENE_WITH_CORNER])
    row = audit_rules([GEN], ha)["hue2zha_b1"]
    q = adapt(GEN, row, ha, "update")
    assert q["config"]["id"] == "hue2zha_bouton_bureau"  # one automation on this remote, not two
    assert "input_number.hue2zha_bouton_bureau_index_scene" in str(q["config"]) and "sejour_cuisine_index" not in str(q["config"])
    assert [h["entity_id"] for h in q["helpers"]] == ["input_datetime.hue2zha_bouton_bureau_dernier_appui_court"]
    assert set(q["scenes"][0]["entities"]) == {"light.canape", "light.bureau_lampe_corner"}
    assert q["disable"] == []
    assert row["config_diff"]  # what Update would change, shown before


def test_replace_disables_the_others_and_says_what_leaves_the_scene() -> None:
    ha = _ha([MANUAL, BLUEPRINT], [SCENE_WITH_CORNER])
    row = audit_rules([GEN], ha)["hue2zha_b1"]
    q = adapt(GEN, row, ha, "replace")
    assert q["config"]["id"] == "hue2zha_b1"
    assert q["disable"] == ["automation.hue2zha_bouton_bureau", "automation.hue2zha_variateur_bureau"]
    assert set(q["scenes"][0]["entities"]) == {"light.canape"}
    assert row["scenes"][0]["removed_on_replace"] == ["light.bureau_lampe_corner"]


def test_already_created_identical_then_different() -> None:
    ha = _ha([GEN["config"]], [GEN["scenes"][0]], states=[h["entity_id"] for h in GEN["helpers"]])
    row = audit_rules([GEN], ha)["hue2zha_b1"]
    assert row["status"] == "identical" and row["actions"] == [] and row["duplicate"] is False
    changed = {**GEN["scenes"][0], "entities": {"light.canape": {"state": "on", "brightness": 100, "color_temp_kelvin": 2890}}}
    row = audit_rules([GEN], _ha([GEN["config"]], [changed]))["hue2zha_b1"]
    assert row["status"] == "different" and row["actions"] == ["update"]
    assert row["scenes"][0]["changed"] == {"light.canape": {"ha": {"brightness": 100}, "backup": {"brightness": 203}}}


def test_disabled_hue_rules_are_listed_never_offered() -> None:
    row = audit_rules([GEN | {"disabled": True}], _ha())["hue2zha_b1"]
    assert row["status"] == "disabled" and row["actions"] == []


def test_hue2zha_objects_in_ha_that_the_backup_does_not_produce() -> None:
    ha = _ha([MANUAL, {"id": "other", "alias": "x", "triggers": []}], [SCENE_WITH_CORNER, {"id": "hue2zha_old", "name": "old", "entities": {}}])
    extra = extra_in_ha([GEN], ha)
    assert extra == {"automations": [], "scenes": ["hue2zha_old"]}  # the manual one is matched (same remote)


def test_a_zha_event_automation_keyed_by_ieee_is_on_the_same_remote() -> None:
    by_ieee = {"id": "mine", "alias": "zha_event by ieee",
               "triggers": [{"trigger": "event", "event_type": "zha_event", "event_data": {"device_ieee": "00:17:88:01:0b:00:00:01"}}]}
    ha = _ha([by_ieee]) | {"device_aliases": {"00:17:88:01:0b:00:00:01": ZHA}}
    row = audit_rules([GEN], ha)["hue2zha_b1"]
    assert row["status"] == "conflict" and [a["id"] for a in row["automations"]] == ["mine"]
