"""Hue wall switch module (RDM001, RDM004): two inputs wired behind wall switches.

Same plan category as the smart button. RDM004 has no icon of its own: it shows the smart button's (RDM).
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile, Remote

PROFILE = Profile(
    name="wall_switch_module",
    kind="remote",
    category="button",
    models=frozenset({"RDM001", "RDM004"}),
    pairing=Pairing("reset_button_battery"),
    icons=Icons(models={"RDM001": "wall-switch-module"}),
    remote=Remote(buttons={1: "turn_on", 2: "right"}),
)
