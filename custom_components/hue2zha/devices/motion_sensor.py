"""Motion sensors: any device with a motion service, Hue or not (Hue: SML001 indoor v1, SML002 / SML004
outdoor, SML003 indoor v2).

A Hue sensor is paired with the reset button on its back. Sensitivity: Hue v1 sensors (SML001) have 3 levels
(0..2), Hue v2 sensors 5 (0..4); option names are those of the ZHA select.
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile, Sensitivity

V1_SENSITIVITY = ("Low", "Medium", "High")
V2_SENSITIVITY = ("Lowest", "Low", "Medium", "High", "Highest")

PROFILE = Profile(
    name="motion_sensor",
    kind="motion",
    category="motion_sensor",
    pairing=Pairing("reset_button_back"),
    icons=Icons(hue="motion-sensor", mdi="mdi:motion-sensor",
                models={"SML002": "outdoor-motion-sensor", "SML004": "outdoor-motion-sensor"},
                prefixes={"SML": "motion-sensor"}),
    motion_sensitivity=Sensitivity(options=V2_SENSITIVITY, by_model={"SML001": V1_SENSITIVITY}),
)
