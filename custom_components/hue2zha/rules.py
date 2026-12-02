"""Hue behaviors (button and motion rules run by the bridge) → Home Assistant automations (pure).

A behavior is generated when it involves a migrated device:
- its source (button / motion sensor) is now in ZHA: the bridge no longer runs it, the automation
  drives every target light (migrated ones through ZHA, the others through the Hue integration);
- its source stays on the bridge (e.g. a Hue Tap, Green Power) but some target lights moved to ZHA:
  the bridge keeps driving the lights it still has, the automation drives the migrated ones only.

Hue scenes become Home Assistant scenes (light by light: brightness 1-254, color temperature in kelvin
or xy), listing the lights by entity ID: they keep working whatever is migrated next. Buttons in ZHA use
ZHA device triggers (zha-quirks Philips remotes). What cannot be reproduced exactly is listed in `notes`
(codes explained in docs/design.md).

This module is the public façade; each Hue behavior script has its converter in `behaviors/` (see its
docstring to add one).
"""

from __future__ import annotations

from typing import Any

from .behaviors import Home, converter_for, unsupported_reason
from .behaviors.button import BUTTON_LABEL, BUTTON_SCRIPT, CYCLE_WINDOW, DIM_WINDOW, EVENTS
from .behaviors.draft import DIM_STEP, INDEX_MAX, MIN_LEVEL
from .behaviors.leaving_home import LEAVING_HOME_SCRIPT
from .behaviors.motion import MOTION_SCRIPT, PRE_OFF, PRE_OFF_FLOOR
from .behaviors.syntax import lux_of, slot_template, slug
from .behaviors.wake_up import WAKE_UP_SCRIPT
from .devices import REGISTRY as _DEVICES

# ZHA device trigger subtype per remote model and Hue control_id: declared by each remote family (devices/).
ZHA_SUBTYPES = _DEVICES.zha_subtypes_table()


def generate(resources: list[dict], ctx: dict) -> list[dict]:
    """Automation proposals for every behavior involving a migrated device. Behaviors disabled on Hue are
    generated with `disabled` (listed, never created nor reviewed)."""
    home = Home(resources, ctx)
    out = []
    for b in resources:
        if b.get("type") != "behavior_instance":
            continue
        converter = converter_for(b)
        p = converter.convert(home, b) if converter else None
        if p:
            out.append(p)
    return out


def owned_by(proposals: list[dict], device: str, *, remaining: set[str]) -> list[dict]:
    """Proposals to review when `device` finishes: it is their source, or the last of their devices
    still to migrate (one review per automation, once everything it drives is in place)."""
    out = []
    for p in proposals:
        if p.get("disabled") or device not in p["devices"]:
            continue
        if p["source"] == device or not (set(p["devices"]) & remaining):
            out.append(p)
    return out


def context_from_backup(backup: dict, migrated: set[str]) -> dict:
    """Entity ids from the backup (Hue entities keep their ids: restore renames the ZHA ones to them).
    The real backend overrides it with the registries (ZHA device ids, ZHA entities)."""
    ctx: dict[str, Any] = {"light_entities": {}, "migrated": set(migrated), "zha_device_ids": {},
                           "hue_device_ids": {}, "sensor_entities": {}, "event_entities": {}}
    owner: dict[str, str] = {}
    rtype: dict[str, str] = {}
    for b in backup.get("bridges", []):
        for r in b.get("resources", []):
            rtype[r.get("id")] = r.get("type")
            if (r.get("owner") or {}).get("rtype") == "device":
                owner[r["id"]] = r["owner"]["rid"]
    for view in ((backup.get("ha") or {}).get("devices") or {}).values():
        for e in view.get("entities") or []:
            uid = e.get("unique_id")
            kind = rtype.get(uid)
            if e.get("platform") != "hue" or not kind:
                continue
            dev = owner.get(uid)
            if dev:
                ctx["hue_device_ids"].setdefault(dev, view.get("device_id"))
            if kind == "light":
                ctx["light_entities"][uid] = e["entity_id"]
            elif kind == "motion" and dev:
                ctx["sensor_entities"].setdefault(dev, {})["motion"] = e["entity_id"]
            elif kind == "light_level" and dev:
                ctx["sensor_entities"].setdefault(dev, {})["illuminance"] = e["entity_id"]
    return ctx


def hue_leftovers(resources: list[dict], migrated: set[str]) -> dict:
    """What stays on the bridge without its lights: rooms/zones whose lights all moved to ZHA, scenes whose
    lights all moved (orphans), Hue automations hue2zha cannot reproduce (e.g. leaving home). Read only: to clean up
    in the Hue app once the migration is over."""
    home = Home(resources, {"migrated": migrated})
    out: dict[str, list] = {"empty_groups": [], "orphan_scenes": [], "behaviors": []}
    for r in resources:
        if r.get("type") in ("room", "zone"):
            lights = home.group_lights({"rid": r["id"]})
            if lights and all(home.light_owner.get(lid) in migrated for lid in lights):
                out["empty_groups"].append({"type": r["type"], "name": home.name(r["id"])})
        elif r.get("type") == "scene":
            lights = [(a.get("target") or {}).get("rid") for a in r.get("actions", [])]
            if lights and all(home.light_owner.get(lid) in migrated for lid in lights):
                group = (r.get("group") or {}).get("rid")
                out["orphan_scenes"].append({"name": home.name(r["id"]), "group": home.name(group)})
        elif r.get("type") == "behavior_instance" and converter_for(r) is None:
            out["behaviors"].append({"name": home.name(r["id"]), "reason": unsupported_reason(r),
                                     "enabled": bool(r.get("enabled"))})
    return out


__all__ = [
    "BUTTON_LABEL", "BUTTON_SCRIPT", "CYCLE_WINDOW", "DIM_STEP", "DIM_WINDOW", "EVENTS", "INDEX_MAX",
    "LEAVING_HOME_SCRIPT", "MIN_LEVEL", "MOTION_SCRIPT", "PRE_OFF", "PRE_OFF_FLOOR", "WAKE_UP_SCRIPT", "ZHA_SUBTYPES",
    "context_from_backup", "generate", "hue_leftovers", "lux_of", "owned_by", "slot_template", "slug",
]
