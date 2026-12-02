"""Lights, Hue or not: every device with a light service (bulbs, strips, fixtures) that is not a plug.

Deleting a Hue light from its bridge resets it, so it rejoins ZHA by itself; other brands need their
manufacturer reset, with Touchlink from a dimmer as the fallback.
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile

PROFILE = Profile(
    name="light",
    kind="light",
    category="light",
    pairing=Pairing("hue_delete_resets", ("touchlink_dimmer", "manufacturer_reset")),
    foreign_pairing=Pairing("manufacturer_reset", ("touchlink_dimmer",)),
    icons=Icons(
        hue="bulb-classic",
        mdi="mdi:lightbulb",
        archetypes={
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
        },
        archetypes_mdi={
            "hue_lightstrip": "mdi:led-strip-variant",
            "hue_lightstrip_tv": "mdi:led-strip-variant",
            "candle_bulb": "mdi:candle",
            "spot_bulb": "mdi:spotlight-beam",
        },
    ),
)
