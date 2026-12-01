"""Per-device settings restored from the backup: Hue power-on behavior (powerup) → ZCL start-up
attributes, motion sensitivity → ZHA select. Pure mapping + the real backend against mocked actions."""

from __future__ import annotations

from custom_components.hue2zha.settings import motion_sensitivity_option, powerup_writes

PREVIOUS = {"preset": "powerfail", "configured": True, "on": {"mode": "previous"},
            "dimming": {"mode": "previous"}, "color": {"mode": "previous"}}


def test_powerfail_preset_is_previous_everywhere() -> None:
    writes, notes = powerup_writes(PREVIOUS)
    by = {(w["cluster_id"], w["attribute"]): w["value"] for w in writes}
    assert by == {(0x0006, 0x4003): 0xFF, (0x0008, 0x4000): 0xFF, (0x0300, 0x4010): 0xFFFF}
    assert notes == []


def test_safety_preset_on_full_warm_white() -> None:
    writes, _ = powerup_writes({"preset": "safety", "on": {"mode": "on", "on": {"on": True}},
                                "dimming": {"mode": "dimming", "dimming": {"brightness": 100.0}},
                                "color": {"mode": "color_temperature", "color_temperature": {"mirek": 366}}})
    by = {(w["cluster_id"], w["attribute"]): w["value"] for w in writes}
    assert by == {(0x0006, 0x4003): 1, (0x0008, 0x4000): 254, (0x0300, 0x4010): 366}


def test_custom_color_xy_cannot_be_a_start_up_value() -> None:
    writes, notes = powerup_writes({"preset": "custom", "on": {"mode": "on", "on": {"on": False}},
                                    "color": {"mode": "color", "color": {"xy": {"x": 0.5, "y": 0.4}}}})
    assert {(w["cluster_id"], w["attribute"]): w["value"] for w in writes} == {(0x0006, 0x4003): 0}
    assert notes == ["powerup_color_xy_unsupported"]


def test_light_without_powerup_writes_nothing() -> None:
    assert powerup_writes(None) == ([], [])


def test_motion_sensitivity() -> None:
    assert motion_sensitivity_option("SML001", 2) == "High"
    assert motion_sensitivity_option("SML002", 0) == "Lowest"  # Hue v2 sensors: 5 levels
    assert motion_sensitivity_option("SML002", 3) == "High"
    assert motion_sensitivity_option("SML001", None) is None


def test_plan_keeps_the_settings_of_each_device() -> None:
    from custom_components.hue2zha.normalize import normalize
    from custom_components.hue2zha.plan import build_plan

    from .hue_factory import HueHome

    h = HueHome()
    h.light("Lamp", "Room", powerup=PREVIOUS)
    h.motion("Sensor", "Room")
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    items = {i["name"]: i for i in plan["items"].values()}
    assert items["Lamp"]["settings"]["powerup"] == PREVIOUS
    assert items["Sensor"]["settings"]["motion_sensitivity"] == 2
