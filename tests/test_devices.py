"""Registry of the device family profiles (custom_components/hue2zha/devices)."""

from __future__ import annotations

import itertools
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.hue2zha import devices, rules
from custom_components.hue2zha.devices import (
    FAMILIES,
    REGISTRY,
    Pairing,
    Profile,
    Registry,
    RegistryError,
    Remote,
    device_kind,
)

from .test_devices_golden import ARCHETYPES, MANUFACTURERS, MODELS, ROLES, SERVICES

PACKAGE = Path(devices.__file__).parent
PROFILES = [m.PROFILE for m in FAMILIES]
KIND_SAMPLE = {  # (role, services) of a device of each kind
    "green_power": ("green_power", ["button"]),
    "motion": ("end_device", ["motion", "temperature", "light_level"]),
    "light": ("router", ["light"]),
    "remote": ("end_device", ["button"]),
    "router": ("router", []),
    "other": ("end_device", ["temperature"]),
}


def _dev(model, archetype=None, *, kind=None, role="end_device", services=(), manufacturer="Signify"):
    if kind:
        role, services = KIND_SAMPLE[kind]
    return {"model_id": model, "archetype": archetype, "role": role, "services": list(services),
            "manufacturer": manufacturer}


def _sample(p: Profile) -> dict:
    """A device only this profile should claim."""
    model = min(p.models) if p.models else f"{p.prefixes[0]}999" if p.prefixes else "ZZZ999"
    archetype = min(p.archetypes) if p.archetypes else "unknown_archetype"
    return _dev(model, archetype, kind=p.kind)


def test_every_module_of_the_package_is_a_registered_family() -> None:
    modules = {f.stem for f in PACKAGE.glob("*.py")} - {"__init__", "profile", "registry"}
    assert {m.__name__.rsplit(".", 1)[1] for m in FAMILIES} == modules
    assert all(isinstance(m.PROFILE, Profile) for m in FAMILIES)
    assert REGISTRY.profiles == tuple(PROFILES)


@pytest.mark.parametrize("profile", PROFILES, ids=lambda p: p.name)
def test_every_profile_is_reachable(profile: Profile) -> None:
    assert REGISTRY.profile_for(_sample(profile)) is profile


def test_no_two_profiles_claim_the_same_device() -> None:
    """Over every model / archetype / role / service mix: one strongest claim, never a tie."""
    models = [*MODELS, *(m for p in PROFILES for m in p.models), *(f"{x}9" for p in PROFILES for x in p.prefixes)]
    for model, archetype, role, services in itertools.product(models, ARCHETYPES, ROLES, SERVICES.values()):
        claims = REGISTRY.claims(_dev(model, archetype, role=role, services=services))
        assert claims, (model, archetype, role, services)
        assert len(claims) == 1 or claims[0][0] > claims[1][0], (model, archetype, role, services, claims)


@pytest.mark.parametrize(("dev", "family", "category"), [
    (_dev("TRADFRI remote control", kind="remote", manufacturer="IKEA of Sweden"), "other_remote", "switch"),
    (_dev("RWL099", kind="remote"), "dimmer_switch", "dimmer"),  # unknown RWL: still a dimmer
    (_dev("RDM099", kind="remote"), "smart_button", "button"),  # unknown RDM: taken as a smart button
    (_dev("LCT001", "plug", kind="light"), "plug", "plug"),  # the archetype decides
    (_dev("LOM002", "classic_bulb", kind="light"), "light", "light"),  # not the LOM model id
    (_dev("XYZ123", None, kind="light", manufacturer="IKEA of Sweden"), "light", "light"),
    (_dev("SML001", kind="motion"), "motion_sensor", "motion_sensor"),
    (_dev("SML001", role="router", services=["light"]), "light", "light"),  # services decide first
    (_dev("ZGPSWITCH", kind="green_power"), "hue_tap", "hue_tap"),
    (_dev("RWL021", kind="green_power"), "green_power", "green_power"),  # green power whatever the model
    (_dev("XYZ123", kind="router"), "other_router", "router_other"),
    (_dev("XYZ123", kind="other"), "other_sensor", "sensor_other"),
    (_dev("BSB002", "bridge_v2", role="bridge", services=["bridge"]), "bridge", "sensor_other"),
    (_dev(None, None, role="non_zigbee"), "other_sensor", "sensor_other"),
])
def test_unknown_and_edge_devices_fall_back_as_before(dev: dict, family: str, category: str) -> None:
    profile = REGISTRY.profile_for(dev)
    assert (profile.name, profile.category) == (family, category)


def test_device_kind_reads_role_before_services() -> None:
    assert device_kind({"role": "green_power", "services": ["motion", "light"]}) == "green_power"
    assert device_kind({"role": "router", "services": ["light", "motion"]}) == "motion"
    assert device_kind({"role": "end_device", "services": ["relative_rotary"]}) == "remote"
    assert device_kind({"role": "bridge", "services": None}) == "other"


def test_pairing_of_foreign_devices() -> None:
    assert REGISTRY.pairing("light", hue=False) == Pairing("manufacturer_reset", ("touchlink_dimmer",))
    assert REGISTRY.pairing("dimmer", hue=False) == Pairing("manufacturer_reset")
    assert REGISTRY.pairing("green_power", hue=False) == Pairing("not_supported")
    assert REGISTRY.pairing("no_such_category", hue=True) == Pairing("manufacturer_reset")


def test_needs_gesture() -> None:
    gesture = {p.name: p.needs_gesture for p in PROFILES}
    assert gesture == {
        "light": False, "plug": False, "green_power": False,  # deleted from the bridge / not migrated
        "hue_tap": True,  # the button of the ZHA channel, held 10 s
        "dimmer_switch": True, "smart_button": True, "wall_switch_module": True, "tap_dial": True,
        "motion_sensor": True, "other_remote": True, "bridge": True, "other_router": True, "other_sensor": True,
    }


# --- remotes: the values rules.py held at 0.8.0, now declared by the families and read by behaviors/button.py;
# since 0.9.1 the tap dial (RDM002) is in, with the subtypes of zha-quirks' philips/rdm002.py ---
ZHA_SUBTYPES = {
    **{m: {1: "turn_on"} for m in ("ROM001", "RDM003", "RDM005")},
    **{m: {1: "turn_on", 2: "dim_up", 3: "dim_down", 4: "turn_off"} for m in ("RWL020", "RWL021", "RWL022")},
    **{m: {1: "turn_on", 2: "right"} for m in ("RDM001", "RDM004")},
    "RDM002": {1: "button_1", 2: "button_2", 3: "button_3", 4: "button_4"},
}
# zha-quirks computes the multi-press (two releases within 300 ms: one remote_button_double_press and no short
# press) in the cluster every Philips remote shares, so every family of these declares it; 0.8.0 knew the RWL only
DOUBLE_PRESS = ("RWL", "ROM", "RDM")

def test_zha_subtypes_are_those_of_the_rules() -> None:
    assert REGISTRY.zha_subtypes_table() == ZHA_SUBTYPES == rules.ZHA_SUBTYPES
    for model in [*MODELS, *ZHA_SUBTYPES]:
        assert REGISTRY.zha_subtypes(model) == ZHA_SUBTYPES.get((model or "").upper())


def test_double_press_and_trigger_check_follow_the_rules() -> None:
    """Double press: every Philips remote (see DOUBLE_PRESS). Off toggle: the RWL only, as in the 0.8.0
    rules (`rwl = model.startswith("RWL")`). Trigger to check: unknown subtypes, or a model not validated on
    a real device (RWL022, RDM002)."""
    for model in [*MODELS, *ZHA_SUBTYPES, "RWL", "RWL999", "ROM", "ZGPSWITCH", "FOH001"]:
        upper = (model or "").upper()
        assert REGISTRY.supports_double_press(model) == upper.startswith(DOUBLE_PRESS), model
        assert REGISTRY.off_button_toggles(model) == upper.startswith("RWL"), model
        assert REGISTRY.zha_trigger_to_check(model) == (ZHA_SUBTYPES.get(upper) is None
                                                        or upper in ("RWL022", "RDM002")), model


def test_remote_subtypes_belong_to_exact_models() -> None:
    for p in PROFILES:
        if p.remote:
            assert p.kind == "remote" and p.models, p.name


# --- the registry refuses contradictory profiles ------------------------------------------------------

def _with(*extra: Profile) -> Registry:
    return Registry([*PROFILES, *extra])


@pytest.mark.parametrize("extra", [
    replace(devices.smart_button.PROFILE, name="clone"),  # same models, same kind
    Profile(name="rwl_again", kind="remote", category="dimmer", prefixes=("RWL0",),
            pairing=Pairing("reset_button_battery")),  # overlapping prefix
    Profile(name="second_fallback", kind="router", category="router_other"),
    Profile(name="bad_pairing", kind="remote", category="button", models=frozenset({"RDM777"})),
    Profile(name="bad_icon", kind="remote", category="dimmer", models=frozenset({"RWX001"}),
            pairing=Pairing("reset_button_battery"), icons=devices.Icons(hue="button")),
    Profile(name="lower", kind="remote", category="switch", models=frozenset({"abc"}),
            pairing=Pairing("reset_button_battery")),
])
def test_registry_refuses_contradictions(extra: Profile) -> None:
    with pytest.raises(RegistryError):
        _with(extra)


def test_registry_refuses_same_model_with_other_subtypes() -> None:
    clash = Profile(name="clash", kind="other", category="sensor_other", models=frozenset({"ROM001"}),
                    remote=Remote(buttons={1: "turn_off"}))  # another kind: only the subtypes contradict
    with pytest.raises(RegistryError, match="ZHA subtypes"):
        _with(clash)


def test_registry_refuses_a_kind_without_fallback() -> None:
    with pytest.raises(RegistryError, match="fallback"):
        Registry([p for p in PROFILES if p.name != "other_remote"])


def test_a_new_family_needs_one_module_only() -> None:
    """What a contributor adds: a profile; the registry serves it without any other edit."""
    tap_dial = Profile(name="tap_dial_v2", kind="remote", category="button", models=frozenset({"RDM009"}),
                       pairing=Pairing("reset_button_battery"), icons=devices.Icons(models={"RDM009": "tap-dial"}),
                       remote=Remote(buttons={1: "button_1", 2: "button_2"}))
    reg = _with(tap_dial)
    assert reg.profile_for(_dev("RDM009", kind="remote")) is tap_dial
    assert reg.hue_icon_name("RDM009", None, "button") == "tap-dial"
    assert reg.zha_subtypes("RDM009") == {1: "button_1", 2: "button_2"}
    assert reg.profile_for(_dev("RDM005", kind="remote")).name == "smart_button"


def test_manufacturer_only_selects_the_pairing() -> None:
    for manu in MANUFACTURERS:
        assert REGISTRY.profile_for(_dev("RWL021", kind="remote", manufacturer=manu)).name == "dimmer_switch"


def test_package_is_pure() -> None:
    """devices/ imports alone, without Home Assistant (scripts/check_hue_icon_names.py relies on it)."""
    code = ("import sys; sys.path.insert(0, 'custom_components/hue2zha'); import devices; "
            "assert 'homeassistant' not in sys.modules, 'homeassistant imported'; "
            "print(len(devices.all_hue_names()))")
    out = subprocess.run([sys.executable, "-c", code], cwd=PACKAGE.parents[2], capture_output=True, text=True,
                         check=False, timeout=60)
    assert out.returncode == 0, out.stderr
    assert int(out.stdout) == len(REGISTRY.all_hue_names())
