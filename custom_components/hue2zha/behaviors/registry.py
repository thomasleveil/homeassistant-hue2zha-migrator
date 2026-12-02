"""Converters keyed by Hue behavior script id, and the scripts declared unsupported with their reason.

Dispatch goes to the first converter, in the order of the list, that handles the behavior. A converter handles
the behaviors of its script id, unless it recognizes them by the shape of their configuration instead: real
bridges and exports carry other script ids for the same configurations (e.g. the grouped motion sensors of
tests/test_rules_types.py, the CLIP v2 fixture).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .home import Home

UNSUPPORTED_DEFAULT = "behavior_unsupported"


@dataclass(frozen=True)
class Converter:
    script_id: str  # Hue behavior_script id
    name: str
    convert: Callable[[Home, dict], dict | None]  # (home, behavior_instance) -> proposal, or None: nothing to do
    recognizes: Callable[[dict], bool] | None = None  # behavior_instance -> handled; default: same script id

    def handles(self, behavior: dict) -> bool:
        if self.recognizes is not None:
            return self.recognizes(behavior)
        return behavior.get("script_id") == self.script_id


@dataclass(frozen=True)
class Unsupported:
    script_id: str
    reason: str  # listed by hue_leftovers


class Registry:
    def __init__(self, converters: Iterable[Converter], unsupported: Iterable[Unsupported]) -> None:
        self.converters: dict[str, Converter] = {}  # by script id, in dispatch order
        self.unsupported: dict[str, str] = {}
        for c in converters:
            self._check_new(c.script_id)
            self.converters[c.script_id] = c
        for u in unsupported:
            self._check_new(u.script_id)
            if not u.reason:
                raise ValueError(f"Hue behavior script {u.script_id}: the reason is required")
            self.unsupported[u.script_id] = u.reason

    def _check_new(self, script_id: str) -> None:
        if not script_id:
            raise ValueError("a Hue behavior script id is required")
        if script_id in self.converters or script_id in self.unsupported:
            raise ValueError(f"Hue behavior script {script_id} is declared twice")

    def converter_for(self, behavior: dict) -> Converter | None:
        return next((c for c in self.converters.values() if c.handles(behavior)), None)

    def unsupported_reason(self, behavior: dict) -> str:
        return self.unsupported.get(behavior.get("script_id") or "", UNSUPPORTED_DEFAULT)
