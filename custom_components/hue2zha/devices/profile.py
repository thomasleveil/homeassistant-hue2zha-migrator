"""What a device family profile declares, and the generic reading of a normalized device (pure)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

# Pairing methods that need the user at the device (reset button, battery, manufacturer procedure, the Hue
# Tap's channel button).
MANUAL_PAIRING = frozenset({"reset_button_back", "reset_button_battery", "manufacturer_reset", "green_power_channel"})
HUE_MANUFACTURERS = ("Signify", "Philips")

# What the bridge itself tells about a device, before any model id is read. See device_kind().
type Kind = Literal["green_power", "motion", "light", "remote", "router", "other"]
KINDS: tuple[Kind, ...] = ("green_power", "motion", "light", "remote", "router", "other")


def is_hue(manufacturer: str | None) -> bool:
    """A Signify / Philips device (Hue knowledge applies to it), from its manufacturer_name."""
    return any(k in (manufacturer or "") for k in HUE_MANUFACTURERS)


def device_kind(dev: Mapping) -> Kind:
    """Kind of a normalized device from its role and services, first rule that applies.

    A green power device (no IEEE) is green power whatever its services; a motion service wins over a light
    service, a light service over buttons; the rest splits on whether the device routes.
    """
    if dev["role"] == "green_power":
        return "green_power"
    services = dev.get("services") or []
    if "motion" in services:
        return "motion"
    if "light" in services:
        return "light"
    if "button" in services or "relative_rotary" in services:
        return "remote"
    return "router" if dev["role"] == "router" else "other"


@dataclass(frozen=True)
class Pairing:
    """How a device is brought to ZHA: the method shown first, then the fallbacks to try."""

    method: str
    fallback: tuple[str, ...] = ()

    @property
    def gesture(self) -> bool:
        """The user must act on the device (press a reset button, run the manufacturer procedure)."""
        return self.method in MANUAL_PAIRING

    def as_dict(self) -> dict:
        """Plan form: a new dict and list on each call (plan items store and copy it)."""
        return {"method": self.method, "fallback": list(self.fallback)}


MANUFACTURER_RESET = Pairing("manufacturer_reset")


@dataclass(frozen=True, kw_only=True)
class Icons:
    """hass-hue-icons names (without "hue:") and mdi icons of a family.

    The first that applies wins: `models` (exact), then any family's `archetypes`, then `prefixes`, then the
    category icon `hue`. The mdi icon: `archetypes_mdi`, then the category icon `mdi`. `hue` / `mdi` left
    None defer to another family of the same category; profiles of a category must not disagree.
    """

    hue: str | None = None
    mdi: str | None = None
    models: Mapping[str, str] = field(default_factory=dict)
    archetypes: Mapping[str, str] = field(default_factory=dict)
    archetypes_mdi: Mapping[str, str] = field(default_factory=dict)
    prefixes: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Sensitivity:
    """Motion sensitivity: ZHA select option for each Hue sensitivity value (0..len-1)."""

    options: tuple[str, ...]
    by_model: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Remote:
    """ZHA device triggers of a remote (zha-quirks Philips remotes).

    `buttons` (Hue control_id -> ZHA trigger subtype) holds for the family's exact `models` only: a model
    matched by prefix alone has no known subtypes. `double_press`: ZHA reports remote_button_double_press
    for every model of the family (zha-quirks does for every Philips remote: two releases within 300 ms
    give that event and no short press). `off_toggle`: an "all off" Off button switches back on (last scene) when
    everything is off, as observed on the real remote. `to_check`: models whose ZHA triggers are not
    validated yet.
    """

    buttons: Mapping[int, str]
    double_press: bool = False
    off_toggle: bool = False
    to_check: frozenset[str] = frozenset()


# The Hue bridge writes a Green Power source id as an 8-byte address: four zero bytes, then the 32-bit SrcID
# (shape observed on a real bridge, 2026-11-30, tests/fixtures/make_hue_fixture.py). zigpy registers a SrcID
# Green Power device under synthetic_ieee(src_id): the SrcID's 4 bytes then 4 zero bytes, little endian
# (zigpy/zgp/util.py), which EUI64 prints most significant byte first and ZHA puts in the device registry:
# "00:00:00:00:" + the SrcID. Both are the same string when the bridge prints the SrcID most significant byte
# first, as it prints IEEE addresses. Only a real Tap confirms that byte order; a SrcID read the other way
# round lands outside the Hue Tap quirk's range, which keeps such a Tap out (GreenPowerSwitch.covers).
_SOURCE_ID = re.compile(r"00:00:00:00(?::[0-9a-f]{2}){4}")


def green_power_ieee(source_id: str | None) -> str | None:
    """The ZHA address (IEEE, lower case) of a Green Power device from the bridge's source id; None when the
    source id is not an 8-byte address with four zero bytes first."""
    value = (source_id or "").strip().lower()
    return value if _SOURCE_ID.fullmatch(value) else None


def source_id_number(source_id: str | None) -> int | None:
    """The 32-bit Green Power SrcID of a bridge source id (None: not one)."""
    ieee = green_power_ieee(source_id)
    return int(ieee.replace(":", ""), 16) if ieee else None


@dataclass(frozen=True, kw_only=True)
class GreenPowerSwitch:
    """A Green Power switch ZHA takes through a zha-quirks Green Power quirk.

    `source_ids`: the SrcID range the quirk applies to (inclusive). `channels`: the Zigbee channels the switch
    can be set to. `entities`: Hue control_id -> unique id suffix of its ZHA event entity. `event_type`: the
    one event type those entities fire. `to_check`: not validated on a real device.
    """

    source_ids: tuple[int, int]
    channels: frozenset[int]
    entities: Mapping[int, str]
    event_type: str
    to_check: bool = True

    def covers(self, source_id: str | None) -> bool:
        """The quirk applies to a device of this source id (ZHA gives it its event entities)."""
        number = source_id_number(source_id)
        return number is not None and self.source_ids[0] <= number <= self.source_ids[1]


@dataclass(frozen=True, kw_only=True)
class Profile:
    """One device family. Model ids and prefixes are upper case (model ids are compared upper-cased).

    A profile claims a device of its `kind` when the model id is one of `models` (strongest), starts with one
    of `prefixes`, or the archetype is one of `archetypes` (weakest). A profile with none of the three is the
    fallback of its kind: it claims what no other profile of that kind claims.
    """

    name: str
    kind: Kind
    category: str
    models: frozenset[str] = frozenset()
    prefixes: tuple[str, ...] = ()
    archetypes: frozenset[str] = frozenset()
    pairing: Pairing = MANUFACTURER_RESET  # a Signify / Philips device
    foreign_pairing: Pairing = MANUFACTURER_RESET  # a device of this shape from another manufacturer
    icons: Icons = field(default_factory=Icons)
    motion_sensitivity: Sensitivity | None = None
    remote: Remote | None = None
    green_power: GreenPowerSwitch | None = None  # a Green Power switch ZHA takes (exact `models` only)

    @property
    def fallback(self) -> bool:
        return not (self.models or self.prefixes or self.archetypes)

    @property
    def needs_gesture(self) -> bool:
        """A Hue device of this family needs the user at the device to pair."""
        return self.pairing.gesture

    def pairing_for(self, hue: bool) -> Pairing:
        return self.pairing if hue else self.foreign_pairing

    def model_claim(self, model: str) -> int | None:
        """3 for an exact model id, 2 for a prefix, None otherwise (model already upper case)."""
        if model in self.models:
            return 3
        if model.startswith(self.prefixes):  # False for an empty tuple
            return 2
        return None

    def claim(self, model: str, archetype: str | None) -> int | None:
        """Strength of this profile's claim on a device of its kind, None when it does not claim it."""
        strength = self.model_claim(model)
        if strength is not None:
            return strength
        if archetype in self.archetypes:
            return 1
        return 0 if self.fallback else None
