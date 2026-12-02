"""Hue device families: what hue2zha knows about each kind of device, one module per family (pure).

A family module declares a `PROFILE` (see profile.Profile): which devices it claims, their plan category,
pairing method, icons, settings (motion sensitivity scale) and, for remotes, their ZHA triggers. The
registry answers every lookup from them (plan._category, plan._pairing, icons.icon_for,
settings.motion_sensitivity_option, the remote triggers).

How a device finds its family: device_kind() reads the role and services (green power, motion, light,
remote, router, other); among the profiles of that kind, the strongest claim wins: exact model id, then model
prefix, then product archetype, then the one fallback profile of the kind (other_remote, other_router...).

Adding a family:
1. Copy the closest module (e.g. smart_button.py) to a new one named after the family, and edit its
   PROFILE: name, kind, category, models / prefixes / archetypes, pairing, icons, and `remote` for a remote.
2. Import it below and add it to FAMILIES (tests/test_devices.py fails for a module left out).
3. Run `uv run pytest tests/test_devices.py`: the registry refuses a model or prefix already claimed by
   another family of the same kind, and a category whose families disagree on pairing or icon. The tests
   spell some tables out, so they fail until the new family is in them: `test_needs_gesture` lists every
   family, and for a remote `ZHA_SUBTYPES` lists its models (it is compared with `rules.ZHA_SUBTYPES`).
   `test_double_press_and_trigger_check_follow_the_rules` expects a double press for the Philips remotes
   (RWL, ROM, RDM) and an Off toggle for the RWL only: a remote of another make needs that test updated.
4. If the family changes what an existing device gets, tests/test_devices_golden.py fails: that is a
   behaviour change, regenerate the golden file (`uv run python -m tests.test_devices_golden`) only on
   purpose. Check the `hue:` icon names against hass-hue-icons with `uv run python
   scripts/check_hue_icon_names.py` (network).
"""

from __future__ import annotations

from types import ModuleType

from . import (
    bridge,
    dimmer_switch,
    green_power,
    hue_tap,
    light,
    motion_sensor,
    other_remote,
    other_router,
    other_sensor,
    plug,
    smart_button,
    tap_dial,
    wall_switch_module,
)
from .profile import (
    MANUAL_PAIRING,
    GreenPowerSwitch,
    Icons,
    Kind,
    Pairing,
    Profile,
    Remote,
    Sensitivity,
    device_kind,
    green_power_ieee,
    is_hue,
)
from .registry import Registry, RegistryError

FAMILIES: tuple[ModuleType, ...] = (
    light, plug, dimmer_switch, smart_button, wall_switch_module, tap_dial, motion_sensor, hue_tap, green_power, bridge,
    other_remote, other_router, other_sensor,
)

REGISTRY = Registry(module.PROFILE for module in FAMILIES)


def all_hue_names() -> set[str]:
    """Every hass-hue-icons name in use (scripts/check_hue_icon_names.py imports this package alone)."""
    return REGISTRY.all_hue_names()


__all__ = [
    "FAMILIES", "MANUAL_PAIRING", "REGISTRY", "GreenPowerSwitch", "Icons", "Kind", "Pairing", "Profile", "Registry",
    "RegistryError", "Remote", "Sensitivity", "all_hue_names", "device_kind", "green_power_ieee", "is_hue",
]
