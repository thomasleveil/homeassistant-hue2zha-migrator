"""Fallback: a device that does not route (battery end device) with no light, motion or button service,
e.g. a contact or temperature sensor.
"""

from __future__ import annotations

from .profile import Icons, Profile

PROFILE = Profile(name="other_sensor", kind="other", category="sensor_other", icons=Icons(mdi="mdi:battery"))
