"""The two recipes of CONTRIBUTING.md (add a device family, add a behavior), followed with a made-up family and a
made-up behavior script. Both are built here: no file is added to the package.

A recipe that cannot be followed with the package as it is fails here, so the docstrings of devices/__init__.py
and behaviors/__init__.py and the recipes of CONTRIBUTING.md keep telling the truth.

What this cannot exercise: the edit of FAMILIES (devices/__init__.py) and of the REGISTRY list
(behaviors/__init__.py), which are edits of the package itself. The test builds the same registry from the
shipped entries plus the made-up one, the way those two lines do, and makes the real `rules.generate` use it.
"""

from __future__ import annotations

from datetime import datetime
from types import ModuleType

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_fire_time_changed, async_mock_service

from custom_components.hue2zha import behaviors, devices, rules
from custom_components.hue2zha.behaviors.draft import Draft
from custom_components.hue2zha.behaviors.home import Home
from custom_components.hue2zha.behaviors.registry import Converter, Unsupported
from custom_components.hue2zha.behaviors.registry import Registry as BehaviorRegistry
from custom_components.hue2zha.devices import (
    FAMILIES,
    Icons,
    Pairing,
    Profile,
    Registry,
    RegistryError,
    Remote,
)

from .hue_factory import HueHome
from .test_rules_types import _ctx

# --- a made-up device family (recipe: "Ajouter une famille d'appareils") --------------------------------

FOOT_SWITCH = Profile(
    name="foot_switch",
    kind="remote",
    category="foot_switch",
    models=frozenset({"FSW001"}),
    prefixes=("FSW",),
    pairing=Pairing("reset_button_battery", ("manufacturer_reset",)),
    foreign_pairing=Pairing("manufacturer_reset"),
    icons=Icons(hue="foot-switch", mdi="mdi:shoe-print", models={"FSW001": "foot-switch-pro"}),
    remote=Remote(buttons={1: "turn_on", 2: "turn_off"}, double_press=True),
)


def _family_module() -> ModuleType:
    """What devices/foot_switch.py would be: a module with a PROFILE."""
    module = ModuleType("custom_components.hue2zha.devices.foot_switch")
    module.PROFILE = FOOT_SWITCH
    return module


def _registry() -> Registry:
    """What devices/__init__.py does with FAMILIES once the new module is listed in it."""
    return Registry(module.PROFILE for module in (*FAMILIES, _family_module()))


def _remote(model: str, manufacturer: str = "Signify Netherlands B.V.") -> dict:
    """A normalized device (normalize.py) with a button service: the bridge says nothing else about it."""
    return {"model_id": model, "archetype": None, "role": "end_device", "services": ["button"],
            "manufacturer": manufacturer}


def test_the_made_up_family_resolves_its_device() -> None:
    registry = _registry()
    profile = registry.profile_for(_remote("FSW001"))
    assert profile is FOOT_SWITCH
    assert profile.category == "foot_switch"


def test_the_made_up_family_gives_pairing_icon_and_triggers() -> None:
    registry = _registry()
    assert registry.pairing("foot_switch", hue=True) == Pairing("reset_button_battery", ("manufacturer_reset",))
    assert registry.pairing("foot_switch", hue=False) == Pairing("manufacturer_reset")
    assert registry.hue_icon_name("FSW001", None, "foot_switch") == "foot-switch-pro"  # the exact model wins
    assert registry.hue_icon_name("FSW099", None, "foot_switch") == "foot-switch"  # the category icon
    assert registry.mdi_icon(None, "foot_switch") == "mdi:shoe-print"
    assert "foot-switch" in registry.all_hue_names()  # what scripts/check_hue_icon_names.py checks
    assert registry.zha_subtypes("FSW001") == {1: "turn_on", 2: "turn_off"}
    assert registry.supports_double_press("FSW001")
    assert not registry.off_button_toggles("FSW001")
    assert not registry.zha_trigger_to_check("FSW001")


def test_an_unknown_model_of_the_prefix_is_in_the_family_without_triggers() -> None:
    registry = _registry()
    assert registry.profile_for(_remote("FSW099")) is FOOT_SWITCH  # claimed by the prefix
    assert registry.zha_subtypes("FSW099") is None  # no subtype is known for a model matched by prefix alone
    assert registry.zha_trigger_to_check("FSW099")


def test_the_shipped_families_answer_as_before() -> None:
    """A new family changes nothing for the devices already known (the golden files say the same on the
    shipped registry)."""
    registry = _registry()
    for model in ("ROM001", "RDM005", "RWL021", "RDM099", "XYZ123"):
        assert registry.profile_for(_remote(model)) is devices.REGISTRY.profile_for(_remote(model)), model
    assert registry.zha_subtypes_table() == {**devices.REGISTRY.zha_subtypes_table(), "FSW001": {1: "turn_on", 2: "turn_off"}}


def test_the_registry_refuses_a_family_that_claims_a_shipped_model() -> None:
    """Step 3 of the recipe: a model already claimed by another family of the same kind is refused."""
    clash = Profile(name="clash", kind="remote", category="foot_switch", models=frozenset({"ROM001"}),
                    pairing=Pairing("reset_button_battery"))
    with pytest.raises(RegistryError):
        Registry([*(m.PROFILE for m in FAMILIES), clash])


# --- a made-up behavior script (recipe: "Ajouter un comportement Hue") ----------------------------------

SCRIPT = "00000000-feed-4000-8000-000000000001"  # the behavior_script id found in a bridge backup
UNSUPPORTED_SCRIPT = "00000000-feed-4000-8000-000000000002"


def convert(home: Home, b: dict) -> dict | None:
    """The body of the recipe: turn the lights of `where` on at 07:00."""
    d = Draft(home)
    lights = home.where_lights((b.get("configuration") or {}).get("where"))
    entities = home.entities(lights)
    if not entities:
        return None  # no migrated light: nothing to generate
    triggers = [{"trigger": "time", "at": "07:00:00", "id": "go"}]
    branches = [{"conditions": [{"condition": "trigger", "id": "go"}],
                 "sequence": [{"action": "light.turn_on", "target": {"entity_id": entities}}]}]
    return d.proposal(b, None, home.owners(lights), triggers, branches, set(), False, mode="single")


CONVERTER = Converter(SCRIPT, "made-up", convert)


def _behavior_registry() -> BehaviorRegistry:
    """What behaviors/__init__.py does with its list once the new module is imported and listed in it."""
    return BehaviorRegistry(converters=[*behaviors.REGISTRY.converters.values(), CONVERTER],
                            unsupported=[*(Unsupported(s, r) for s, r in behaviors.REGISTRY.unsupported.items()),
                                 Unsupported(UNSUPPORTED_SCRIPT, "made_up_unsupported")])


def _home() -> tuple[list[dict], dict]:
    h = HueHome()
    lamp = h.light("Lamp", "Salon")
    h.raw_behavior("Made up", SCRIPT, {"where": h.where(h.room("Salon"))})
    return h.resources, _ctx(h, [lamp], [lamp])


def test_dispatch_reaches_the_made_up_converter_for_its_script_id(monkeypatch) -> None:
    registry = _behavior_registry()
    resources, ctx = _home()
    behavior = next(r for r in resources if r["type"] == "behavior_instance")
    assert registry.converter_for(behavior) is CONVERTER
    assert behaviors.converter_for(behavior) is None  # the shipped registry does not know it
    monkeypatch.setattr(rules, "converter_for", registry.converter_for)  # the one line registry wiring changes
    [proposal] = rules.generate(resources, ctx)
    assert proposal["id"] == f"hue2zha_{behavior['id']}"
    assert proposal["config"]["triggers"] == [{"trigger": "time", "at": "07:00:00", "id": "go"}]
    assert proposal["config"]["actions"][0]["choose"][0]["sequence"][0]["target"] == {"entity_id": ["light.lamp"]}
    assert rules.generate(resources, {"migrated": set()}) == []  # None: no migrated device, no proposal


def test_shipped_converters_keep_their_scripts() -> None:
    registry = _behavior_registry()
    for script, name in ((rules.BUTTON_SCRIPT, "button"), (rules.MOTION_SCRIPT, "motion"), (rules.WAKE_UP_SCRIPT, "wake-up")):
        assert registry.converters[script].name == name
    assert registry.converter_for({"script_id": UNSUPPORTED_SCRIPT}) is None
    assert registry.unsupported_reason({"script_id": UNSUPPORTED_SCRIPT}) == "made_up_unsupported"
    assert registry.unsupported_reason({"script_id": rules.LEAVING_HOME_SCRIPT}) == "leaving_home_unsupported"


def test_a_script_id_declared_twice_is_refused() -> None:
    with pytest.raises(ValueError, match="twice"):
        BehaviorRegistry(converters=[CONVERTER, Converter(SCRIPT, "again", convert)], unsupported=[])
    with pytest.raises(ValueError, match="reason"):
        BehaviorRegistry(converters=[], unsupported=[Unsupported(UNSUPPORTED_SCRIPT, "")])


@pytest.mark.parametrize("expected_lingering_timers", [True])  # the time trigger of the automation stays armed
async def test_the_generated_automation_runs_in_home_assistant(hass: HomeAssistant, freezer, monkeypatch) -> None:
    """Step 3 of the recipe: load `proposal["config"]` in Home Assistant, move the clock, read what was called."""
    monkeypatch.setattr(rules, "converter_for", _behavior_registry().converter_for)
    resources, ctx = _home()
    [proposal] = rules.generate(resources, ctx)
    await hass.config.async_set_time_zone("Europe/Paris")
    paris = dt_util.get_time_zone("Europe/Paris")
    freezer.move_to(datetime(2026, 12, 2, 6, 59, 59, tzinfo=paris))
    turn_on = async_mock_service(hass, "light", "turn_on")
    assert await async_setup_component(hass, "automation", {"automation": [proposal["config"]]})
    await hass.async_block_till_done()
    assert turn_on == []
    freezer.move_to(datetime(2026, 12, 2, 7, 0, 1, tzinfo=paris))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert [dict(c.data) for c in turn_on] == [{"entity_id": ["light.lamp"]}]
