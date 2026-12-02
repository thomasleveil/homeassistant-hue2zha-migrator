"""Hue tap dial switch (RDM002): four buttons and a rotary dial.

Same plan category as the smart button. Its ZHA trigger subtypes are not known yet (no `remote`): the rules
fall back on button_<control_id> and flag the trigger for checking.
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile

PROFILE = Profile(
    name="tap_dial",
    kind="remote",
    category="button",
    models=frozenset({"RDM002"}),
    pairing=Pairing("reset_button_battery"),
    icons=Icons(models={"RDM002": "tap-dial"}),
)
