"""Hue "leaving home" behavior: not converted. hue_leftovers lists it, with this reason, among what stays on the
bridge, to be removed in the Hue app once the migration is over."""

from __future__ import annotations

from .registry import Unsupported

LEAVING_HOME_SCRIPT = "0194752a-2d53-4f92-8209-dfdc52745af3"

UNSUPPORTED = Unsupported(LEAVING_HOME_SCRIPT, "leaving_home_unsupported")
