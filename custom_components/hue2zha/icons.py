"""Icon of a plan item: a `hue:` icon (optional hass-hue-icons iconset) and a standard `mdi:` fallback.

The names live in the device family profiles (devices/): exact model id first, then product archetype, then
model prefix, then the plan category (see devices.registry).

hass-hue-icons (https://github.com/arallsopp/hass-hue-icons) is licensed CC BY-NC-SA 4.0: only the
icon *names* are referenced here; no SVG or JS of that project is shipped. Names checked against
its dist/hass-hue-icons.js v1.2.53 (scripts/check_hue_icon_names.py re-checks them).
"""

from __future__ import annotations

from .devices import REGISTRY


def hue_icon_name(model_id: str | None, archetype: str | None, category: str) -> str | None:
    return REGISTRY.hue_icon_name(model_id, archetype, category)


def icon_for(model_id: str | None, archetype: str | None, category: str) -> dict[str, str | None]:
    """{"hue": "hue:<name>" or None, "mdi": "mdi:<name>"}; the panel picks hue when the iconset is loaded."""
    name = hue_icon_name(model_id, archetype, category)
    return {"hue": f"hue:{name}" if name else None, "mdi": REGISTRY.mdi_icon(archetype, category)}


def all_hue_names() -> set[str]:
    return REGISTRY.all_hue_names()
