"""Hue smart button (ROM001, RDM003, RDM005): one button.

Any other ROM or RDM model that no more precise family claims (wall switch module, tap dial) is taken as a
smart button. ZHA reports a double press, as for every Philips remote (zha-quirks computes it in the cluster
they share; read in its source, not validated on a real smart button yet).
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
    remote=Remote(buttons={1: "turn_on"}, double_press=True),
)
