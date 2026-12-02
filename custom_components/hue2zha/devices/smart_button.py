"""Hue smart button (ROM001, RDM003, RDM005): one button.

Any other ROM or RDM model that no more precise family claims (wall switch module, tap dial) is taken as a
smart button.
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile, Remote

PROFILE = Profile(
    name="smart_button",
    kind="remote",
    category="button",
    models=frozenset({"ROM001", "RDM003", "RDM005"}),
    prefixes=("ROM", "RDM"),
    pairing=Pairing("reset_button_battery"),
    icons=Icons(hue="button", mdi="mdi:gesture-tap-button", prefixes={"ROM": "button", "RDM": "button"}),
    remote=Remote(buttons={1: "turn_on"}),
)
