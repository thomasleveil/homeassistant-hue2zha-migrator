"""Green Power switches other than the Hue Tap (Friends of Hue switches...): not handled by hue2zha.

ZHA may take some of them (Home Assistant 2026.11.0 and later), but hue2zha knows neither their pairing
gesture nor what ZHA makes of them: they stay on the bridge. The Hue Tap has its own family (hue_tap.py).
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile

NOT_SUPPORTED = Pairing("not_supported")

PROFILE = Profile(
    name="green_power",
    kind="green_power",
    category="green_power",
    pairing=NOT_SUPPORTED,
    foreign_pairing=NOT_SUPPORTED,
    icons=Icons(hue="tap", mdi="mdi:light-switch"),
)
