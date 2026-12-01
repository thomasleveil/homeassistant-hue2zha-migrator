"""Pure functions (no Home Assistant import) that normalise a Hue CLIP v2 dump."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

SECRET_KEYS = {"application_key", "api_key", "username", "clientkey", "hue-application-key"}


def strip_secrets(obj: Any) -> Any:
    """Return a copy of obj without keys that may hold credentials."""
    if isinstance(obj, dict):
        return {k: strip_secrets(v) for k, v in obj.items() if k.lower() not in SECRET_KEYS}
    if isinstance(obj, list):
        return [strip_secrets(v) for v in obj]
    return obj


def index_resources(resources: list[dict]) -> dict[str, dict[str, dict]]:
    """Index resources as {type: {id: resource}}."""
    by_type: dict[str, dict[str, dict]] = defaultdict(dict)
    for res in resources:
        by_type[res.get("type", "?")][res["id"]] = res
    return by_type


def _owned_by(by_type: dict, rtype: str) -> dict[str, list[dict]]:
    """Map owner device id -> resources of rtype."""
    out: dict[str, list[dict]] = defaultdict(list)
    for res in by_type.get(rtype, {}).values():
        owner = res.get("owner") or {}
        if owner.get("rtype") == "device":
            out[owner["rid"]].append(res)
    return out


def _name(by_type: dict, rtype: str, rid: str) -> str | None:
    res = by_type.get(rtype, {}).get(rid)
    if not res:
        return None
    meta = res.get("metadata") or {}
    if meta.get("name"):
        return meta["name"]
    owner = res.get("owner") or {}
    if owner.get("rid") and owner.get("rtype") != rtype:
        return _name(by_type, owner["rtype"], owner["rid"])
    return None


def normalize(resources: list[dict]) -> dict[str, Any]:
    """Build the normalised view used by the later migration phases."""
    by_type = index_resources(resources)
    zigbee = _owned_by(by_type, "zigbee_connectivity")
    power = _owned_by(by_type, "device_power")
    zgp = _owned_by(by_type, "zgp_connectivity")
    motion_res = _owned_by(by_type, "motion")
    light_res = _owned_by(by_type, "light")

    device_room: dict[str, str] = {}
    light_owner = {lid: (l.get("owner") or {}).get("rid") for lid, l in by_type.get("light", {}).items()}
    rooms = []
    for room in by_type.get("room", {}).values():
        devs = [c["rid"] for c in room.get("children", []) if c.get("rtype") == "device"]
        for d in devs:
            device_room[d] = room["metadata"]["name"]
        rooms.append({"id": room["id"], "name": room["metadata"]["name"],
                      "archetype": room["metadata"].get("archetype"), "devices": devs})
    zones = []
    for zone in by_type.get("zone", {}).values():
        lights = [c["rid"] for c in zone.get("children", []) if c.get("rtype") == "light"]
        zones.append({"id": zone["id"], "name": zone["metadata"]["name"], "lights": lights,
                      "devices": sorted({light_owner.get(l) for l in lights if light_owner.get(l)})})

    devices = []
    for dev in by_type.get("device", {}).values():
        pd = dev.get("product_data") or {}
        zc = (zigbee.get(dev["id"]) or [{}])[0]
        gp = (zgp.get(dev["id"]) or [{}])[0]
        services = [s["rtype"] for s in dev.get("services", [])]
        has_battery = bool(power.get(dev["id"]))
        if pd.get("model_id") == "BSB002" or "bridge" in services:
            role = "bridge"
        elif not zc.get("mac_address") and gp:
            role = "green_power"  # e.g. Hue Tap: zgp_connectivity with a source_id, no IEEE
        elif not zc.get("mac_address"):
            role = "non_zigbee"
        elif has_battery:
            role = "end_device"
        else:
            role = "router"
        devices.append({
            "id": dev["id"],
            "name": (dev.get("metadata") or {}).get("name"),
            "model_id": pd.get("model_id"),
            "product_name": pd.get("product_name"),
            "archetype": pd.get("product_archetype"),
            "manufacturer": pd.get("manufacturer_name"),
            "software_version": pd.get("software_version"),
            "mac": zc.get("mac_address"),
            "zigbee_status": zc.get("status") or gp.get("status"),
            "zgp_source_id": gp.get("source_id"),
            "room": device_room.get(dev["id"]),
            "role": role,
            "battery": (power[dev["id"]][0].get("power_state") if has_battery else None),
            "services": services,
            "lights": [s["rid"] for s in dev.get("services", []) if s["rtype"] == "light"],
            "powerup": next((l.get("powerup") for l in light_res.get(dev["id"], []) if l.get("powerup")), None),
            "motion_sensitivity": next((m.get("sensitivity", {}).get("sensitivity")
                                        for m in motion_res.get(dev["id"], [])), None),
        })

    scenes = []
    for sc in by_type.get("scene", {}).values():
        group = sc.get("group") or {}
        actions = []
        for act in sc.get("actions", []):
            tgt = act.get("target") or {}
            a = act.get("action") or {}
            actions.append({
                "light": tgt.get("rid"),
                "light_name": _name(by_type, "light", tgt.get("rid", "")),
                "on": (a.get("on") or {}).get("on"),
                "brightness": (a.get("dimming") or {}).get("brightness"),
                "mirek": (a.get("color_temperature") or {}).get("mirek"),
                "xy": (a.get("color") or {}).get("xy"),
                "has_gradient_or_effect": bool(a.get("gradient") or a.get("effects")),
            })
        scenes.append({
            "id": sc["id"], "name": (sc.get("metadata") or {}).get("name"),
            "group_type": group.get("rtype"), "group": group.get("rid"),
            "group_name": _name(by_type, group.get("rtype", ""), group.get("rid", "")),
            # Same rule as Home Assistant's Hue scene entity (is_dynamic).
            "dynamic": len((sc.get("palette") or {}).get("color") or []) > 1,
            "actions": actions,
        })

    behaviors = list(by_type.get("behavior_instance", {}).values())
    scripts = by_type.get("behavior_script", {})
    switches = []
    for dev in devices:
        if not any(s in dev["services"] for s in ("button", "relative_rotary")):
            continue
        b = next((b for b in behaviors
                  if ((b.get("configuration") or {}).get("device") or {}).get("rid") == dev["id"]), None)
        switches.append({"device": dev["id"], "name": dev["name"], "model_id": dev["model_id"],
                         **_switch_behavior(by_type, scripts, b)})
    switch_ids = {s["behavior"]["id"] for s in switches if s["behavior"]}
    motion_behaviors = [_motion_behavior(by_type, b) for b in behaviors
                        if b["id"] not in switch_ids and _is_motion(b.get("configuration") or {})]
    motion_ids = {m["id"] for m in motion_behaviors}
    automations = [_automation(by_type, scripts, b) for b in behaviors
                   if b["id"] not in switch_ids | motion_ids]

    return {
        "counts": {t: len(v) for t, v in sorted(by_type.items())},
        "devices": devices, "rooms": rooms, "zones": zones,
        "scenes": scenes, "switches": switches,
        "motion_behaviors": motion_behaviors, "automations": automations,
    }


# --- behavior_instance parsing (format observed on a real bridge, 2026-11-30) -----------------------

def _hhmm(t: dict | None) -> str | None:
    if not t:
        return None
    t = t.get("time", t)
    return f"{t.get('hour', 0):02d}:{t.get('minute', 0):02d}"


def _ref(by_type: dict, ref: dict) -> dict:
    """Describe a {rid, rtype} reference by type, name and (for scenes) the scene's group."""
    rtype, rid = ref.get("rtype"), ref.get("rid", "")
    out = {"type": rtype, "name": _name(by_type, rtype, rid)}
    res = by_type.get(rtype, {}).get(rid)
    if rtype in ("scene", "smart_scene") and res:
        g = res.get("group") or {}
        out["group"] = _name(by_type, g.get("rtype", ""), g.get("rid", ""))
    if res is None:
        out["id"] = rid  # dangling reference, keep the id
    return out


def _where(by_type: dict, where: list | None) -> list[dict]:
    return [_ref(by_type, w["group"]) for w in where or [] if "group" in w]


def _actions(by_type: dict, actions: list) -> list:
    out = []
    for item in actions:
        act = item.get("action", item) if isinstance(item, dict) else item
        if isinstance(act, dict) and "recall" in act:
            out.append({"recall": _ref(by_type, act["recall"])})
        else:
            out.append(act)
    return out


def _event(by_type: dict, event: dict) -> dict:
    """Summarise one button/motion event config, e.g. {"time_based_extended": {...}}."""
    for kind, value in event.items():
        if kind == "after":
            continue
        out: dict
        if kind == "action":
            out = {"type": value}
        elif kind.startswith("recall_single"):
            acts = value if isinstance(value, list) else value.get("actions", [])
            out = {"type": "recall", "actions": _actions(by_type, acts)}
        elif kind.startswith("time_based"):
            out = {"type": "time_based", "slots": [
                {"start": _hhmm(sl.get("start_time")), "actions": _actions(by_type, sl.get("actions", []))}
                for sl in value.get("slots", [])]}
        elif kind.startswith("scene_cycle"):
            out = {"type": "scene_cycle", "slots": [_actions(by_type, sl) for sl in value.get("slots", [])]}
        else:
            out = {"type": kind, "raw": value}
        if isinstance(value, dict) and "with_off" in value:
            out["with_off"] = value["with_off"].get("enabled")
        return out
    return {"type": None}


def _switch_behavior(by_type: dict, scripts: dict, b: dict | None) -> dict:
    if b is None:
        return {"behavior": None, "buttons": []}
    cfg = b.get("configuration") or {}
    top_where = _where(by_type, cfg.get("where"))
    buttons = []
    for bid, bcfg in (cfg.get("buttons") or {}).items():
        res = by_type.get("button", {}).get(bid) or by_type.get("relative_rotary", {}).get(bid) or {}
        buttons.append({
            "button": bid,
            "control_id": (res.get("metadata") or {}).get("control_id"),
            "where": _where(by_type, bcfg.get("where")) or top_where,
            "events": {k: _event(by_type, v) for k, v in sorted(bcfg.items()) if k != "where"},
        })
    buttons.sort(key=lambda x: (x["control_id"] is None, x["control_id"] or 0, x["button"]))
    return {"behavior": {"id": b["id"], "name": (b.get("metadata") or {}).get("name"),
                         "script": (scripts.get(b.get("script_id"), {}).get("metadata") or {}).get("name"),
                         "enabled": b.get("enabled"), "status": b.get("status"), "where": top_where},
            "buttons": buttons}


def _is_motion(cfg: dict) -> bool:
    return "source" in cfg and ("motion" in cfg or "when" in cfg)


def _motion_behavior(by_type: dict, b: dict) -> dict:
    cfg = b.get("configuration") or {}
    motion = cfg.get("motion", cfg)
    daylight = (cfg.get("settings") or {}).get("daylight_sensitivity") or (
        ((cfg.get("light_level") or {}).get("daylight") or {}).get("daylight_sensitivity") or {}).get("settings") or {}
    timeslots = []
    for ts in (motion.get("when") or {}).get("timeslots", []):
        no_motion = ts.get("on_no_motion") or {}
        timeslots.append({
            "start": _hhmm(ts.get("start_time")),
            "on_motion": _event(by_type, ts.get("on_motion") or {}),
            "off_after_minutes": (no_motion.get("after") or {}).get("minutes"),
            "on_no_motion": _event(by_type, no_motion),
        })
    return {"id": b["id"], "name": (b.get("metadata") or {}).get("name"), "enabled": b.get("enabled"),
            "source": _ref(by_type, cfg["source"]),
            "source_devices": _source_devices(by_type, cfg["source"]),
            "where": _where(by_type, motion.get("where") or cfg.get("where")),
            "dark_threshold": daylight.get("dark_threshold"), "timeslots": timeslots}


def _source_devices(by_type: dict, ref: dict) -> list[str]:
    """Device ids behind a behavior source: a device, or a service_group of sensor services."""
    if ref.get("rtype") == "device":
        return [ref["rid"]]
    res = by_type.get(ref.get("rtype"), {}).get(ref.get("rid"), {})
    out = []
    for child in res.get("children", []) + res.get("services", []):
        owner = (by_type.get(child.get("rtype"), {}).get(child.get("rid"), {}).get("owner") or {})
        if owner.get("rtype") == "device" and owner["rid"] not in out:
            out.append(owner["rid"])
    return out


def _resolve(by_type: dict, obj: Any) -> Any:
    if isinstance(obj, dict):
        if set(obj) == {"rid", "rtype"}:
            return _ref(by_type, obj)
        return {k: _resolve(by_type, v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve(by_type, v) for v in obj]
    return obj


def _automation(by_type: dict, scripts: dict, b: dict) -> dict:
    cfg = b.get("configuration") or {}
    when = cfg.get("when") or {}
    return {"id": b["id"], "name": (b.get("metadata") or {}).get("name"),
            "script": (scripts.get(b.get("script_id"), {}).get("metadata") or {}).get("name"),
            "enabled": b.get("enabled"), "status": b.get("status"),
            "where": _where(by_type, cfg.get("where")),
            "time": _hhmm(when.get("time_point")), "days": when.get("recurrence_days"),
            "configuration": _resolve(by_type, cfg)}
