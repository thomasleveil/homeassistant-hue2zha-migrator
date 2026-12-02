"""Green power switches: the Hue Tap (ZGPSWITCH) and the Friends of Hue switches.

No IEEE address, only a green power source id: ZHA cannot take them, they stay on the bridge.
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
    icons=Icons(hue="tap", mdi="mdi:light-switch", models={"ZGPSWITCH": "tap"}),
)
