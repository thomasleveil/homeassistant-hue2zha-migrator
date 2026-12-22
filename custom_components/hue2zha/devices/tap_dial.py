"""Hue tap dial switch (RDM002): four buttons and a rotary dial.

Same plan category as the smart button. Its four buttons are the ZHA subtypes button_1 to button_4 and
report a double press like every Philips remote (zha-quirks philips/rdm002.py). Read in the source, not
validated on a real tap dial: the triggers stay flagged for checking. The dial is converted by
behaviors/button.py (`rotary` key of the rule): triggers `dim_up` / `dim_down`; on a real RDM002 (2026-12-21) the
dial's ZHA event was seen both ways and a rule on `dim_up` ran.
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile, Remote

PROFILE = Profile(
    name="tap_dial",
    kind="remote",
    category="button",
    models=frozenset({"RDM002"}),
    pairing=Pairing("reset_button_battery"),
    icons=Icons(models={"RDM002": "tap-dial"}),
    remote=Remote(buttons={1: "button_1", 2: "button_2", 3: "button_3", 4: "button_4"}, double_press=True,
                  to_check=frozenset({"RDM002"})),
)
