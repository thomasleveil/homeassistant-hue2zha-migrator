"""Icons of plan items: hass-hue-icons names (optional iconset) with mdi fallback."""

from __future__ import annotations

import pytest

from custom_components.hue2zha.icons import all_hue_names, icon_for
from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import build_plan

from .hue_factory import HueHome

# Every name below was checked against hass-hue-icons dist/hass-hue-icons.js v1.2.53
# (names only; the project is CC BY-NC-SA and nothing of it is shipped here).
VERIFIED_HUE_ICONS = {
    "bloom", "bridge-v1", "bridge-v2", "bulb-candle", "bulb-classic", "bulb-filament", "bulb-flood",
    "bulb-golfball-e14", "bulb-spot", "bulb-sultan", "button", "ceiling-round", "ceiling-square",
    "dimmer-switch", "double-spot", "floor-lantern", "floor-shade", "go", "gradient-tube-long", "iris",
    "lightstrip", "lightstrip-tv", "motion-sensor", "outdoor-motion-sensor", "pendant-long",
    "pendant-round", "play-bar", "plug", "recessed-ceiling", "recessed-floor", "signe", "single-spot",
    "table-shade", "table-wash", "tap", "tap-dial", "wall-lantern", "wall-shade", "wall-spot",
    "wall-switch-module",
}


@pytest.mark.parametrize(("model", "archetype", "category", "hue", "mdi"), [
    ("LCT001", "sultan_bulb", "light", "hue:bulb-sultan", "mdi:lightbulb"),
    ("LWB006", "classic_bulb", "light", "hue:bulb-classic", "mdi:lightbulb"),
    ("LCL006", "hue_lightstrip", "light", "hue:lightstrip", "mdi:led-strip-variant"),
    ("LOM002", "plug", "plug", "hue:plug", "mdi:power-socket-eu"),
    ("SML001", "unknown_archetype", "motion_sensor", "hue:motion-sensor", "mdi:motion-sensor"),
    ("SML002", "unknown_archetype", "motion_sensor", "hue:outdoor-motion-sensor", "mdi:motion-sensor"),
    ("RWL021", "unknown_archetype", "dimmer", "hue:dimmer-switch", "mdi:remote"),
    ("ROM001", "unknown_archetype", "button", "hue:button", "mdi:gesture-tap-button"),
    ("RDM005", "unknown_archetype", "button", "hue:button", "mdi:gesture-tap-button"),
    ("RDM002", "unknown_archetype", "switch", "hue:tap-dial", "mdi:light-switch"),
    ("RDM001", "unknown_archetype", "switch", "hue:wall-switch-module", "mdi:light-switch"),
    ("ZGPSWITCH", "unknown_archetype", "green_power", "hue:tap", "mdi:light-switch"),
    ("BSB002", "bridge_v2", "router_other", "hue:bridge-v2", "mdi:bridge"),
    ("XYZ123", "unknown_archetype", "light", "hue:bulb-classic", "mdi:lightbulb"),  # other brand bulb
    ("XYZ123", None, "sensor_other", None, "mdi:battery"),
])
def test_icon_mapping(model, archetype, category, hue, mdi) -> None:
    assert icon_for(model, archetype, category) == {"hue": hue, "mdi": mdi}


def test_only_verified_hue_names_are_used() -> None:
    assert all_hue_names() <= VERIFIED_HUE_ICONS


def test_plan_items_carry_their_icon() -> None:
    h = HueHome()
    h.light("Lamp", "Room")
    h.plug("Plug", "Room")
    h.dimmer("Dimmer", "Room")
    h.motion("Motion", "Room")
    h.tap("Tap", "Room")
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    icons = {i["name"]: i["icon"] for i in plan["items"].values()}
    assert icons == {
        "Lamp": {"hue": "hue:bulb-sultan", "mdi": "mdi:lightbulb"},
        "Plug": {"hue": "hue:plug", "mdi": "mdi:power-socket-eu"},
        "Dimmer": {"hue": "hue:dimmer-switch", "mdi": "mdi:remote"},
        "Motion": {"hue": "hue:motion-sensor", "mdi": "mdi:motion-sensor"},
        "Tap": {"hue": "hue:tap", "mdi": "mdi:light-switch"},
    }
