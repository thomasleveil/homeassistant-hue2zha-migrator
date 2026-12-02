"""Fallback: any remote (button or rotary service) no family claims, Hue or not.

A Hue remote of an unknown model is still reset with the button by its battery.
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile

PROFILE = Profile(
    name="other_remote",
    kind="remote",
    category="switch",
    pairing=Pairing("reset_button_battery"),
    icons=Icons(mdi="mdi:light-switch"),
)
