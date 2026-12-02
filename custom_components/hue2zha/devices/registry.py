"""Registry of the device family profiles: every lookup the rest of hue2zha makes on a device (pure).

Built once from the profiles; any inconsistency between them (two fallbacks for a kind, two families
claiming the same model, two families of a category disagreeing on its pairing or icon...) raises at import.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from .profile import KINDS, MANUFACTURER_RESET, GreenPowerSwitch, Pairing, Profile, device_kind

DEFAULT_MDI = "mdi:help-circle-outline"


class RegistryError(ValueError):
    """Profiles that contradict each other."""


def _merge(target: dict, items: Mapping, what: str) -> None:
    for key, value in items.items():
        if target.setdefault(key, value) != value:
            raise RegistryError(f"{what} {key!r}: {target[key]!r} != {value!r}")


def _set_once(target: dict, key, value, what: str) -> None:
    if value is not None and target.setdefault(key, value) != value:
        raise RegistryError(f"{what} {key!r}: {target[key]!r} != {value!r}")


def _overlapping(prefixes: list[str]) -> list[tuple[str, str]]:
    return [(a, b) for i, a in enumerate(prefixes) for b in prefixes[i + 1:] if a.startswith(b) or b.startswith(a)]


class Registry:
    def __init__(self, profiles: Iterable[Profile]) -> None:
        self.profiles: tuple[Profile, ...] = tuple(profiles)
        self._check_claims()
        # per category: pairing (Hue, other manufacturers), category icons
        self._pairing: dict[str, tuple[Pairing, Pairing]] = {}
        self.category_hue: dict[str, str] = {}
        self.category_mdi: dict[str, str] = {}
        # icon tables, all families together
        self.model_hue: dict[str, str] = {}
        self.archetype_hue: dict[str, str] = {}
        self.archetype_mdi: dict[str, str] = {}
        self.prefix_hue: dict[str, str] = {}
        self._sensitivity_by_model: dict[str, tuple[str, ...]] = {}
        self._sensitivity: dict[str, tuple[str, ...]] = {}
        self._subtypes: dict[str, dict[int, str]] = {}
        for p in self.profiles:
            _set_once(self._pairing, p.category, (p.pairing, p.foreign_pairing), "pairing of category")
            _set_once(self.category_hue, p.category, p.icons.hue, "hue icon of category")
            _set_once(self.category_mdi, p.category, p.icons.mdi, "mdi icon of category")
            _merge(self.model_hue, p.icons.models, "hue icon of model")
            _merge(self.archetype_hue, p.icons.archetypes, "hue icon of archetype")
            _merge(self.archetype_mdi, p.icons.archetypes_mdi, "mdi icon of archetype")
            _merge(self.prefix_hue, p.icons.prefixes, "hue icon of prefix")
            if p.motion_sensitivity:
                _set_once(self._sensitivity, "default", p.motion_sensitivity.options, "motion sensitivity")
                _merge(self._sensitivity_by_model, p.motion_sensitivity.by_model, "motion sensitivity of model")
            if p.remote:
                _merge(self._subtypes, {m: dict(p.remote.buttons) for m in p.models}, "ZHA subtypes of model")
        if overlap := _overlapping(list(self.prefix_hue)):
            raise RegistryError(f"overlapping icon prefixes {overlap}")  # their order would matter
        if "default" not in self._sensitivity:
            raise RegistryError("no family declares the motion sensitivity scale")

    def _check_claims(self) -> None:
        names = [p.name for p in self.profiles]
        if len(set(names)) != len(names):
            raise RegistryError(f"duplicate profile names in {names}")
        for kind in KINDS:
            mine = [p for p in self.profiles if p.kind == kind]
            fallbacks = [p.name for p in mine if p.fallback]
            if len(fallbacks) != 1:
                raise RegistryError(f"kind {kind!r} needs exactly one fallback profile, has {fallbacks}")
            for i, a in enumerate(mine):
                for b in mine[i + 1:]:
                    if a.models & b.models or a.archetypes & b.archetypes or _overlapping([*a.prefixes, *b.prefixes]):
                        raise RegistryError(f"{a.name} and {b.name} claim the same devices")
        for p in self.profiles:
            if p.kind not in KINDS:
                raise RegistryError(f"{p.name}: unknown kind {p.kind!r}")
            if any(m != m.upper() for m in [*p.models, *p.prefixes]):
                raise RegistryError(f"{p.name}: model ids and prefixes must be upper case")

    # --- devices ---------------------------------------------------------------------------------------
    def claims(self, dev: Mapping) -> list[tuple[int, Profile]]:
        """Every profile claiming the device, strongest first."""
        kind = device_kind(dev)
        model = (dev.get("model_id") or "").upper()
        found = [(s, p) for p in self.profiles if p.kind == kind and (s := p.claim(model, dev.get("archetype"))) is not None]
        return sorted(found, key=lambda c: -c[0])

    def profile_for(self, dev: Mapping) -> Profile:
        """The family of a normalized device: the strongest claim (the fallback of its kind at worst)."""
        claims = self.claims(dev)
        if len(claims) > 1 and claims[0][0] == claims[1][0]:
            raise RegistryError(f"{claims[0][1].name} and {claims[1][1].name} both claim {dev.get('model_id')!r}")
        return claims[0][1]

    def pairing(self, category: str, *, hue: bool) -> Pairing:
        """Pairing of a plan category; manufacturer reset for a category no family declares."""
        hue_pairing, foreign = self._pairing.get(category, (MANUFACTURER_RESET, MANUFACTURER_RESET))
        return hue_pairing if hue else foreign

    # --- icons -----------------------------------------------------------------------------------------
    def hue_icon_name(self, model_id: str | None, archetype: str | None, category: str) -> str | None:
        model = (model_id or "").upper()
        if model in self.model_hue:
            return self.model_hue[model]
        if archetype in self.archetype_hue:
            return self.archetype_hue[archetype]
        for prefix, name in self.prefix_hue.items():
            if model.startswith(prefix):
                return name
        return self.category_hue.get(category)

    def mdi_icon(self, archetype: str | None, category: str) -> str:
        return self.archetype_mdi.get(archetype or "") or self.category_mdi.get(category, DEFAULT_MDI)

    def all_hue_names(self) -> set[str]:
        return {*self.model_hue.values(), *self.archetype_hue.values(), *self.prefix_hue.values(),
                *self.category_hue.values()}

    # --- settings --------------------------------------------------------------------------------------
    def motion_sensitivity_options(self, model_id: str | None) -> tuple[str, ...]:
        """ZHA select options of a motion sensor, indexed by the Hue sensitivity value."""
        return self._sensitivity_by_model.get((model_id or "").upper()) or self._sensitivity["default"]

    # --- remotes ---------------------------------------------------------------------------------------
    def remote_profile(self, model_id: str | None) -> Profile | None:
        """Remote family of a model id alone (exact model, then prefix), None for an unknown remote."""
        model = (model_id or "").upper()
        found = sorted(((s, p) for p in self.profiles if p.kind == "remote" and (s := p.model_claim(model))),
                       key=lambda c: -c[0])
        return found[0][1] if found else None

    def zha_subtypes(self, model_id: str | None) -> dict[int, str] | None:
        """{Hue control_id: ZHA device trigger subtype} of a remote model, None when unknown."""
        subtypes = self._subtypes.get((model_id or "").upper())
        return dict(subtypes) if subtypes is not None else None

    def zha_subtypes_table(self) -> dict[str, dict[int, str]]:
        return {m: dict(s) for m, s in self._subtypes.items()}

    def supports_double_press(self, model_id: str | None) -> bool:
        profile = self.remote_profile(model_id)
        return bool(profile and profile.remote and profile.remote.double_press)

    def off_button_toggles(self, model_id: str | None) -> bool:
        profile = self.remote_profile(model_id)
        return bool(profile and profile.remote and profile.remote.off_toggle)

    def green_power_switch(self, model_id: str | None) -> GreenPowerSwitch | None:
        """What ZHA makes of a Green Power switch of this model (exact model id); None: not handled."""
        model = (model_id or "").upper()
        return next((p.green_power for p in self.profiles
                     if p.kind == "green_power" and p.green_power and model in p.models), None)

    def zha_trigger_to_check(self, model_id: str | None) -> bool:
        """The ZHA triggers of this remote are unknown or not validated on a real device yet."""
        model = (model_id or "").upper()
        profile = self.remote_profile(model)
        return self.zha_subtypes(model) is None or bool(profile and profile.remote and model in profile.remote.to_check)
