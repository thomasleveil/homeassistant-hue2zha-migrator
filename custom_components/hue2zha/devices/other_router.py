"""Fallback: a device that routes (mains powered) with no light, motion or button service."""

from __future__ import annotations

from .profile import Icons, Profile

PROFILE = Profile(name="other_router", kind="router", category="router_other", icons=Icons(mdi="mdi:power-plug"))
