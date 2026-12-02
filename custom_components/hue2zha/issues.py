"""What a migrated device still needs from the user, read from the results of its last steps.

Pure module. A device that reached "restored" is in ZHA, but the restore may have left things undone:
entity ids it could not rename, a name or an area that did not apply, a setting the device refused, a
light state not put back, automations Home Assistant did not load. Each one is an issue {code, ...},
listed on the device and in the end-of-batch recap.
"""

from __future__ import annotations

from typing import Any

from .domain import Issue, PlanItem
from .settings import powerup_writes


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def collect(item: PlanItem) -> list[Issue]:
    """Issues of a device, in the order of the steps that produced them. Empty in a simulation."""
    out: list[Issue] = []
    restore = _dict(item.get("restore_result"))
    if restore.get("manual"):
        out.append({"code": "entity_ids_manual", "ids": list(restore["manual"])})
    if restore.get("conflicts"):
        out.append({"code": "entity_id_conflicts", "pairs": list(restore["conflicts"])})
    verify, ha = _dict(item.get("verify_result")), item.get("ha") or {}
    if verify.get("name_ok") is False:
        out.append({"code": "name_not_applied", "expected": ha.get("name")})
    if verify.get("area_ok") is False:
        out.append({"code": "area_not_applied", "expected": ha.get("area")})
    light = _dict(item.get("light_restore"))
    if light.get("error"):
        out.append({"code": "light_state_not_restored", "error": light["error"]})
    settings = _dict(item.get("settings_result"))
    if settings.get("error"):
        out.append({"code": "settings_failed", "error": settings["error"]})
    else:
        names = _mismatches(item, settings)
        if names:
            out.append({"code": "settings_mismatch", "names": names})
    not_loaded = (item.get("rules") or {}).get("not_loaded") or []
    if not_loaded:
        out.append({"code": "rules_not_loaded", "ids": list(not_loaded)})
    return out


def _mismatches(item: PlanItem, result: dict) -> list[str]:
    """Settings whose value read back from the device is not the one written (None: could not be read,
    not counted), plus a motion sensitivity ZHA has no entity for."""
    read_back = _dict(_dict(result.get("powerup")).get("read_back"))
    writes, _notes = powerup_writes((item.get("settings") or {}).get("powerup"))
    names = [w["name"] for w in writes if read_back.get(w["name"]) is not None and read_back[w["name"]] != w["value"]]
    if result.get("motion_sensitivity") == "no_zha_entity":
        names.append("motion_sensitivity")
    return names
