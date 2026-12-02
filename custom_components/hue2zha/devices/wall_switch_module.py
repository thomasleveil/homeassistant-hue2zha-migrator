"""Hue wall switch module (RDM001, RDM004): two inputs wired behind wall switches.

Same plan category as the smart button. RDM004 is a later revision of RDM001 (same zha-quirks class): same icon.
The left input is the ZHA subtype `turn_on` (there is no `left`); ZHA reports a double press, as for every
Philips remote (read in the zha-quirks source, not validated on a real module yet).
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile, Remote

PROFILE = Profile(
    name="wall_switch_module",
    kind="remote",
    category="button",
    models=frozenset({"RDM001", "RDM004"}),
    pairing=Pairing("reset_button_battery"),
    icons=Icons(models={"RDM001": "wall-switch-module", "RDM004": "wall-switch-module"}),
    remote=Remote(buttons={1: "turn_on", 2: "right"}, double_press=True),
)
