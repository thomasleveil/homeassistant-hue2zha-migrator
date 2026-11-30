"""Errors reported to the panel with a stable code (translated by the panel)."""

from __future__ import annotations


class Hue2ZhaError(Exception):
    code = "error"


class NoHueError(Hue2ZhaError):
    code = "no_hue"


class BridgeUnreachableError(Hue2ZhaError):
    code = "bridge_unreachable"


class NoZhaError(Hue2ZhaError):
    code = "no_zha"
