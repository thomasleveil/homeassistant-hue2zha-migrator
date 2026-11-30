"""Icon of a plan item: a `hue:` icon (optional hass-hue-icons iconset) and a standard `mdi:` fallback.

hass-hue-icons (https://github.com/arallsopp/hass-hue-icons) is licensed CC BY-NC-SA 4.0: only the
icon *names* are referenced here; no SVG or JS of that project is shipped. Names checked against
its dist/hass-hue-icons.js v1.2.53 (scripts/check_hue_icon_names.py re-checks them).
"""

from __future__ import annotations

# Hue CLIP v2 product_archetype -> hass-hue-icons name.
ARCHETYPE_HUE = {
    "bridge_v2": "bridge-v2",
    "classic_bulb": "bulb-classic",
    "sultan_bulb": "bulb-sultan",
    "candle_bulb": "bulb-candle",
    "spot_bulb": "bulb-spot",
    "flood_bulb": "bulb-flood",
    "luster_bulb": "bulb-golfball-e14",
    "vintage_bulb": "bulb-filament",
    "hue_lightstrip": "lightstrip",
    "hue_lightstrip_tv": "lightstrip-tv",
    "hue_go": "go",
    "hue_iris": "iris",
    "hue_bloom": "bloom",
    "hue_play": "play-bar",
    "hue_signe": "signe",
    "hue_tube": "gradient-tube-long",
    "pendant_round": "pendant-round",
    "pendant_long": "pendant-long",
    "ceiling_round": "ceiling-round",
    "ceiling_square": "ceiling-square",
    "floor_shade": "floor-shade",
    "floor_lantern": "floor-lantern",
    "table_shade": "table-shade",
    "table_wash": "table-wash",
    "recessed_ceiling": "recessed-ceiling",
    "recessed_floor": "recessed-floor",
    "single_spot": "single-spot",
    "double_spot": "double-spot",
    "wall_spot": "wall-spot",
    "wall_lantern": "wall-lantern",
    "wall_shade": "wall-shade",
    "plug": "plug",
}

# Hue model_id (exact, then prefix) -> hass-hue-icons name. Accessories report "unknown_archetype".
MODEL_HUE = {
    "BSB001": "bridge-v1",
    "BSB002": "bridge-v2",
    "ZGPSWITCH": "tap",
    "RDM001": "wall-switch-module",
    "RDM002": "tap-dial",
    "SML002": "outdoor-motion-sensor",
    "SML004": "outdoor-motion-sensor",
}
MODEL_PREFIX_HUE = {
    "RWL": "dimmer-switch",
    "ROM": "button",
    "RDM": "button",  # e.g. RDM005 "Hue smart button"
    "SML": "motion-sensor",
    "LOM": "plug",
}

CATEGORY_HUE = {
    "light": "bulb-classic",
    "plug": "plug",
    "motion_sensor": "motion-sensor",
    "dimmer": "dimmer-switch",
    "button": "button",
    "green_power": "tap",
}
CATEGORY_MDI = {
    "light": "mdi:lightbulb",
    "plug": "mdi:power-socket-eu",
    "motion_sensor": "mdi:motion-sensor",
    "dimmer": "mdi:remote",
    "button": "mdi:gesture-tap-button",
    "switch": "mdi:light-switch",
    "green_power": "mdi:light-switch",
    "router_other": "mdi:power-plug",
    "sensor_other": "mdi:battery",
}
ARCHETYPE_MDI = {"hue_lightstrip": "mdi:led-strip-variant", "hue_lightstrip_tv": "mdi:led-strip-variant",
                 "bridge_v2": "mdi:bridge", "candle_bulb": "mdi:candle", "spot_bulb": "mdi:spotlight-beam"}


def hue_icon_name(model_id: str | None, archetype: str | None, category: str) -> str | None:
    model = (model_id or "").upper()
    if model in MODEL_HUE:
        return MODEL_HUE[model]
    if archetype in ARCHETYPE_HUE:
        return ARCHETYPE_HUE[archetype]
    for prefix, name in MODEL_PREFIX_HUE.items():
        if model.startswith(prefix):
            return name
    return CATEGORY_HUE.get(category)


def icon_for(model_id: str | None, archetype: str | None, category: str) -> dict[str, str | None]:
    """{"hue": "hue:<name>" or None, "mdi": "mdi:<name>"}; the panel picks hue when the iconset is loaded."""
    name = hue_icon_name(model_id, archetype, category)
    return {"hue": f"hue:{name}" if name else None,
            "mdi": ARCHETYPE_MDI.get(archetype or "") or CATEGORY_MDI.get(category, "mdi:help-circle-outline")}


def all_hue_names() -> set[str]:
    return {*ARCHETYPE_HUE.values(), *MODEL_HUE.values(), *MODEL_PREFIX_HUE.values(), *CATEGORY_HUE.values()}
