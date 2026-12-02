"""The behaviors package: dispatch through the registry, converters independent of each other, purity, and the
names the rules façade keeps."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from custom_components.hue2zha import behaviors, rules
from custom_components.hue2zha.behaviors import (
    REGISTRY,
    Converter,
    Registry,
    Unsupported,
    converter_for,
    unsupported_reason,
)

from .hue_factory import HueHome

BUTTON, MOTION = rules.BUTTON_SCRIPT, rules.MOTION_SCRIPT
WAKE_UP, LEAVING_HOME = rules.WAKE_UP_SCRIPT, rules.LEAVING_HOME_SCRIPT
MOTION_CFG = {"source": {"rid": "s", "rtype": "device"}, "when": {"timeslots": []}}


def _b(script_id: str, cfg: dict) -> dict:
    return {"id": "x", "type": "behavior_instance", "script_id": script_id, "configuration": cfg}


def test_registry_keyed_by_script_id_in_dispatch_order() -> None:
    assert list(REGISTRY.converters) == [BUTTON, MOTION, WAKE_UP]
    assert REGISTRY.unsupported == {LEAVING_HOME: "leaving_home_unsupported"}


@pytest.mark.parametrize(("script_id", "cfg", "expected"), [
    (BUTTON, {"buttons": {}}, "button"),
    ("other-accessory-script", {"buttons": {}}, "button"),  # recognized by shape: exports carry other ids
    (BUTTON, {"source": {}, "motion": {}}, "motion"),  # grouped motion sensors under the button script id
    ("other-motion-script", MOTION_CFG, "motion"),
    (WAKE_UP, {"when": {}}, "wake-up"),
    (WAKE_UP, {"buttons": {}, **MOTION_CFG}, "button"),  # first in the list wins
    (MOTION, {"buttons": {}, **MOTION_CFG}, "button"),
    ("other-wake-up-script", {"when": {}, "fade_in_duration": {}}, None),  # wake-up: by script id only
    (LEAVING_HOME, {"what": []}, None),
])
def test_dispatch(script_id: str, cfg: dict, expected: str | None) -> None:
    converter = converter_for(_b(script_id, cfg))
    assert (converter.name if converter else None) == expected


def test_unsupported_reason() -> None:
    assert unsupported_reason(_b(LEAVING_HOME, {})) == "leaving_home_unsupported"
    assert unsupported_reason(_b("unknown", {})) == "behavior_unsupported"
    assert unsupported_reason({"type": "behavior_instance"}) == "behavior_unsupported"


def test_a_registry_rejects_a_script_declared_twice_or_without_reason() -> None:
    conv = Converter("s1", "one", lambda home, b: None)
    with pytest.raises(ValueError, match="declared twice"):
        Registry([conv, Converter("s1", "two", lambda home, b: None)], [])
    with pytest.raises(ValueError, match="declared twice"):
        Registry([conv], [Unsupported("s1", "nope")])
    with pytest.raises(ValueError, match="reason is required"):
        Registry([], [Unsupported("s2", "")])
    with pytest.raises(ValueError, match="script id is required"):
        Registry([Converter("", "anonymous", lambda home, b: None)], [])


def test_a_new_converter_is_one_entry_of_the_list() -> None:
    seen: list[str] = []
    extra = Converter("new-script", "new", lambda home, b: seen.append(b["id"]) or None)
    registry = Registry([*REGISTRY.converters.values(), extra], [])
    assert registry.converter_for(_b("new-script", {})) is extra
    assert registry.converter_for(_b(BUTTON, {"buttons": {}})).name == "button"


def test_converters_do_not_share_state_across_behaviors() -> None:
    """A motion rule's scene cycle used to see the slots and helper base of the button rule generated before
    it (one generator object for every behavior): its output depended on the order of the resources."""
    def home(with_button: bool) -> tuple[list[dict], dict]:
        h = HueHome()
        c1 = h.light("C1", "Chambre")
        btn = h.button("Bouton", "Chambre")
        sensor = h.motion("Capteur", "Chambre")
        a = h.scene("A", "Chambre", [(c1, {"brightness": 80.0})])
        b = h.scene("B", "Chambre", [(c1, {"brightness": 30.0})])
        room = h.where(h.room("Chambre"))
        if with_button:
            h.accessory("Bouton", btn, {1: {"on_short_release": {"time_based_extended": {
                "slots": h.slots((7, 0, [a]), (20, 0, [b])), "with_off": {"enabled": False}}}, "where": room}})
        h.raw_behavior("Mouvement", MOTION, {
            "source": {"rid": sensor["id"], "rtype": "device"}, "where": room,
            "when": {"timeslots": [{"on_motion": {"scene_cycle_extended": {"slots": [[h.recall(a)], [h.recall(b)]]}},
                                    "start_time": {"time": {"hour": 0, "minute": 0}, "type": "time"}}]}})
        ctx = {"light_entities": {h.svc(c1, "light")[0]["id"]: "light.c1"},
               "migrated": {c1["id"], btn["id"], sensor["id"]},
               "sensor_entities": {sensor["id"]: {"motion": "binary_sensor.m"}}}
        return h.resources, ctx

    def motion_rule(with_button: bool) -> dict:
        p = next(p for p in rules.generate(*home(with_button)) if p["behavior"] == "Mouvement")
        return {k: v for k, v in p.items() if k not in ("id", "behavior_id", "config", "yaml", "devices", "source")}

    assert motion_rule(with_button=True) == motion_rule(with_button=False)


ALLOWED_IMPORTS = {"__future__", "collections", "dataclasses", "typing", "slugify", "yaml"}


@pytest.mark.parametrize("path", sorted(Path(behaviors.__file__).parent.glob("*.py")), ids=lambda p: p.name)
def test_the_behaviors_modules_are_pure(path: Path) -> None:
    """No Home Assistant import: python-slugify and yaml are the only third-party modules."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            tops = {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            tops = {(node.module or "").split(".")[0]}
        else:
            continue
        assert tops <= ALLOWED_IMPORTS, (path.name, tops)
        assert all(t in sys.stdlib_module_names or t in ("slugify", "yaml") for t in tops)


def test_the_rules_facade_keeps_its_names() -> None:
    """Every name the package and the tests import from rules (audit.py: slug; backend.py and manager.py:
    generate, owned_by, context_from_backup, hue_leftovers, slug), with the same values."""
    for name in rules.__all__:
        assert hasattr(rules, name), name
    assert rules.slug("hue2zha – Séjour+Cuisine Lecture") == "hue2zha_sejour_cuisine_lecture"
    assert round(rules.lux_of(13678), 1) == 23.3 and rules.lux_of(0) == 0.0
    assert "next_setting" in rules.slot_template([420, "sunset"])
    assert (rules.DIM_STEP, rules.MIN_LEVEL, rules.INDEX_MAX, rules.CYCLE_WINDOW, rules.DIM_WINDOW) == (15, 3, 19, 2, 10)
    assert (rules.PRE_OFF, rules.PRE_OFF_FLOOR) == (30, 3)
    assert rules.ZHA_SUBTYPES["RWL021"] == {1: "turn_on", 2: "dim_up", 3: "dim_down", 4: "turn_off"}
    assert rules.EVENTS["double_press"] == ("remote_button_double_press", None)
