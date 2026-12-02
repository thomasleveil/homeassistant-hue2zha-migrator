"""Characterization of what the code knows about Hue device families (pure).

Captures `plan._category`, `plan._pairing`, `plan._is_hue`, `icons.icon_for`, `icons.all_hue_names` and
`settings.motion_sensitivity_option` over a wide matrix of devices into tests/golden/devices.json. The golden
file was written from the code before the device profiles existed; it must keep passing unchanged.

Regenerate (only when a behaviour change is intended): uv run python -m tests.test_devices_golden
"""

from __future__ import annotations

import itertools
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from custom_components.hue2zha.icons import all_hue_names, icon_for
from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import _category, _is_hue, _pairing, build_plan
from custom_components.hue2zha.settings import motion_sensitivity_option

from .hue_factory import HueHome

GOLDEN = Path(__file__).parent / "golden" / "devices.json"

# every model id the code and tests/hue_factory.py mention, neighbours of each family, case variants, unknowns
MODELS = [
    "BSB001", "BSB002", "ZGPSWITCH", "LCT001", "LWB006", "LCL006", "LOM001", "LOM002",
    "RWL020", "RWL021", "RWL022", "RWL023", "rwl021",
    "ROM001", "ROM002", "RDM001", "RDM002", "RDM003", "RDM004", "RDM005", "RDM006", "rdm001",
    "SML001", "SML002", "SML003", "SML004", "SML005", "sml001",
    "XYZ123", "TRADFRI remote control", "", None,
]
# every product_archetype icons.py maps, plus the archetypes Hue reports for accessories and unknowns
ARCHETYPES = [
    "bridge_v2", "classic_bulb", "sultan_bulb", "candle_bulb", "spot_bulb", "flood_bulb", "luster_bulb",
    "vintage_bulb", "hue_lightstrip", "hue_lightstrip_tv", "hue_go", "hue_iris", "hue_bloom", "hue_play",
    "hue_signe", "hue_tube", "pendant_round", "pendant_long", "ceiling_round", "ceiling_square", "floor_shade",
    "floor_lantern", "table_shade", "table_wash", "recessed_ceiling", "recessed_floor", "single_spot",
    "double_spot", "wall_spot", "wall_lantern", "wall_shade", "plug",
    "unknown_archetype", "christmas_tree", "", None,
]
# archetypes crossed with every role and service mix for the category (only "plug" changes it today)
CATEGORY_ARCHETYPES = ["classic_bulb", "plug", "unknown_archetype", None]
CATEGORIES = ["light", "plug", "motion_sensor", "dimmer", "button", "switch", "green_power", "router_other",
              "sensor_other", "unknown_category"]
SERVICES = {
    "none": [],
    "light": ["light"],
    "motion": ["motion"],
    "motion_sensor_full": ["motion", "temperature", "light_level", "device_power", "zigbee_connectivity"],
    "button": ["button"],
    "button4": ["button", "button", "button", "button", "device_power"],
    "rotary": ["relative_rotary"],
    "tap_dial": ["button", "button", "button", "button", "relative_rotary", "device_power"],
    "light_button": ["light", "button"],
    "motion_light": ["motion", "light"],
    "motion_button": ["motion", "button"],
    "bridge": ["bridge"],
    "temperature": ["temperature"],
}
ROLES = ["router", "end_device", "green_power", "bridge", "non_zigbee"]
MANUFACTURERS = ["Signify Netherlands B.V.", "Philips", "Philips Lighting BV", "signify", "IKEA of Sweden",
                 "", None]
SENSITIVITIES = [None, -1, 0, 1, 2, 3, 4, 5]


def _key(*parts: object) -> str:
    return "|".join("<None>" if p is None else str(p) for p in parts)


def _dev(model: str | None, archetype: str | None, services: list[str], role: str,
         manufacturer: str | None = "Signify Netherlands B.V.") -> dict:
    return {"id": "d", "model_id": model, "archetype": archetype, "services": list(services), "role": role,
            "manufacturer": manufacturer}


def _factory_plan() -> dict:
    h = HueHome()
    h.light("Lamp", "Room")
    h.light("Strip", "Room", model="LCL006", archetype="hue_lightstrip")
    h.light("Other brand", "Room", model="XYZ123", archetype="classic_bulb", manufacturer="IKEA of Sweden")
    h.plug("Plug", "Room")
    h.dimmer("Dimmer", "Room")
    h.button("Button", "Room")
    h.button("Other button", "Room", manufacturer="IKEA of Sweden")
    h.motion("Motion", "Room")
    h.tap("Tap", "Room")
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}],
                      now="2026-12-02T00:00:00+00:00")
    return {it["name"]: {k: it[k] for k in ("category", "pairing", "needs_user_action", "icon", "excluded",
                                              "exclusion_reason")}
            for it in plan["items"].values()}


def _compress(row: dict[str, Any]) -> dict[str, Any]:
    """{"*": most common value, key: value for the keys that differ from it}."""
    common = Counter(row.values()).most_common(1)[0][0]
    return {"*": common, **{k: v for k, v in row.items() if v != common}}


def _expand(row: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    return {k: row.get(k, row["*"]) for k in keys}


MODEL_KEYS = [_key(m) for m in MODELS]
CATEGORY_KEYS = [_key(c) for c in CATEGORIES]


def capture() -> dict:
    """Results of the current code over the whole matrix, grouped so the golden file stays readable.

    category: one row per (role, services, archetype) over every model; icon_hue: one row per (archetype,
    model) over every category.
    pairing, icon_mdi: keyed by the inputs they depend on; the tests sweep every other input against them.
    """
    category = {_key(role, sname, archetype): {_key(m): _category(_dev(m, archetype, services, role)) for m in MODELS}
                for role, (sname, services), archetype in itertools.product(ROLES, SERVICES.items(),
                                                                            CATEGORY_ARCHETYPES)}
    return {
        "category": category,
        "pairing": {_key(manu, cat): _pairing(_dev("XYZ123", None, [], "router", manu), cat)
                    for manu, cat in itertools.product(MANUFACTURERS, CATEGORIES)},
        "is_hue": {_key(manu): _is_hue({"manufacturer": manu}) for manu in MANUFACTURERS},
        "icon_hue": {_key(a, m): {_key(c): icon_for(m, a, c)["hue"] for c in CATEGORIES}
                     for a, m in itertools.product(ARCHETYPES, MODELS)},
        "icon_mdi": {_key(a, c): icon_for("XYZ123", a, c)["mdi"] for a, c in itertools.product(ARCHETYPES, CATEGORIES)},
        "all_hue_names": sorted(all_hue_names()),
        "motion_sensitivity": {_key(m): {_key(v): motion_sensitivity_option(m, v) for v in SENSITIVITIES}
                               for m in MODELS},
        "factory_plan": _factory_plan(),
    }


def _golden() -> dict:
    """The golden file with its compressed rows expanded back over every model."""
    data = json.loads(GOLDEN.read_text())
    data["category"] = {k: _expand(row, MODEL_KEYS) for k, row in data["category"].items()}
    data["icon_hue"] = {k: _expand(row, CATEGORY_KEYS) for k, row in data["icon_hue"].items()}
    return data


def _dump(data: dict) -> str:
    """One line per leaf group: diffs stay small and readable."""
    data = data | {s: {k: _compress(row) for k, row in data[s].items()} for s in ("category", "icon_hue")}
    lines = ["{"]
    sections = list(data.items())
    for i, (section, body) in enumerate(sections):
        end = "," if i < len(sections) - 1 else ""
        if isinstance(body, dict):
            lines.append(f"  {json.dumps(section)}: {{")
            rows = list(body.items())
            for j, (k, v) in enumerate(rows):
                sep = "," if j < len(rows) - 1 else ""
                lines.append(f"    {json.dumps(k)}: {json.dumps(v, sort_keys=True, ensure_ascii=False)}{sep}")
            lines.append(f"  }}{end}")
        else:
            lines.append(f"  {json.dumps(section)}: {json.dumps(body, ensure_ascii=False)}{end}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def test_golden_is_well_formed() -> None:
    golden = _golden()
    assert set(golden) == {"category", "pairing", "is_hue", "icon_hue", "icon_mdi", "all_hue_names",
                           "motion_sensitivity", "factory_plan"}
    assert len(golden["category"]) == len(ROLES) * len(SERVICES) * len(CATEGORY_ARCHETYPES)
    assert len(golden["icon_hue"]) == len(ARCHETYPES) * len(MODELS)
    assert len(golden["icon_mdi"]) == len(ARCHETYPES) * len(CATEGORIES)


def test_category_unchanged() -> None:
    assert capture()["category"] == _golden()["category"]


def test_pairing_unchanged() -> None:
    assert capture()["pairing"] == _golden()["pairing"]


def test_pairing_depends_only_on_manufacturer_and_category() -> None:
    """The golden pairing is keyed by (manufacturer, category): no other field may change it."""
    golden = _golden()["pairing"]
    for m, (sname, services), role, archetype, manu, cat in itertools.product(
            MODELS, [("none", []), ("light", ["light"]), ("button", ["button"]), ("motion", ["motion"])],
            ["router", "end_device", "green_power"], ["plug", None], MANUFACTURERS, CATEGORIES):
        got = _pairing(_dev(m, archetype, services, role, manu), cat)
        assert got == golden[_key(manu, cat)], (m, sname, role, archetype, manu, cat)


def test_pairing_results_are_fresh_objects() -> None:
    """Plan items store the pairing dict and copy it into steps: two calls must never share a list."""
    dev = _dev("LCT001", "sultan_bulb", ["light"], "router")
    a, b = _pairing(dev, "light"), _pairing(dev, "light")
    assert a == b and a is not b and a["fallback"] is not b["fallback"]


def test_is_hue_unchanged() -> None:
    assert capture()["is_hue"] == _golden()["is_hue"]


def test_icons_unchanged() -> None:
    golden, got = _golden(), capture()
    assert got["icon_hue"] == golden["icon_hue"]
    assert got["icon_mdi"] == golden["icon_mdi"]
    assert got["all_hue_names"] == golden["all_hue_names"]


def test_mdi_icon_depends_only_on_archetype_and_category() -> None:
    """The golden mdi icon is keyed by (archetype, category): the model id must not change it."""
    golden = _golden()["icon_mdi"]
    for m, a, c in itertools.product(MODELS, ARCHETYPES, CATEGORIES):
        assert icon_for(m, a, c)["mdi"] == golden[_key(a, c)], (m, a, c)


def test_motion_sensitivity_unchanged() -> None:
    assert capture()["motion_sensitivity"] == _golden()["motion_sensitivity"]


def test_factory_plan_items_unchanged() -> None:
    assert capture()["factory_plan"] == _golden()["factory_plan"]


if __name__ == "__main__":
    GOLDEN.parent.mkdir(exist_ok=True)
    GOLDEN.write_text(_dump(capture()))
    sys.stdout.write(f"wrote {GOLDEN}\n")
