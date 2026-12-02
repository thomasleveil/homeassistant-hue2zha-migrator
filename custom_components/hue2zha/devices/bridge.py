"""Hue bridges (BSB001 v1, BSB002 v2). Never migrated (build_plan skips the "bridge" role): the profile is
here for their icons.
"""

from __future__ import annotations

from .profile import Icons, Profile

PROFILE = Profile(
    name="bridge",
    kind="other",
    category="sensor_other",
    models=frozenset({"BSB001", "BSB002"}),
    icons=Icons(models={"BSB001": "bridge-v1", "BSB002": "bridge-v2"}, archetypes={"bridge_v2": "bridge-v2"},
                archetypes_mdi={"bridge_v2": "mdi:bridge"}),
)
