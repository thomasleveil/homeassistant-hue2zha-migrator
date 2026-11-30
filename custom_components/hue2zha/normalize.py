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


def _collect_rids(obj: Any, acc: set[tuple[str, str]]) -> None:
    """Collect every {rid, rtype} reference nested in obj."""
    if isinstance(obj, dict):
        if "rid" in obj and "rtype" in obj:
            acc.add((obj["rtype"], obj["rid"]))
        for v in obj.values():
            _collect_rids(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            _collect_rids(v, acc)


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
            "manufacturer": pd.get("manufacturer_name"),
            "software_version": pd.get("software_version"),
            "mac": zc.get("mac_address"),
            "zigbee_status": zc.get("status") or gp.get("status"),
            "zgp_source_id": gp.get("source_id"),
            "room": device_room.get(dev["id"]),
            "role": role,
            "battery": (power[dev["id"]][0].get("power_state") if has_battery else None),
            "services": services,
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
            "dynamic": bool(sc.get("palette")) and any((sc.get("palette") or {}).values()),
            "actions": actions,
        })

    switches = []
    behaviors = list(by_type.get("behavior_instance", {}).values())
    for dev in devices:
        if not any(s in dev["services"] for s in ("button", "relative_rotary")):
            continue
        linked = []
        for b in behaviors:
            refs: set[tuple[str, str]] = set()
            _collect_rids(b.get("configuration"), refs)
            ref_ids = {rid for _, rid in refs}
            dev_res_ids = {dev["id"]} | {
                r["id"] for t in ("button", "relative_rotary") for r in by_type.get(t, {}).values()
                if (r.get("owner") or {}).get("rid") == dev["id"]}
            if ref_ids & dev_res_ids:
                linked.append({
                    "behavior_instance": b["id"],
                    "name": (b.get("metadata") or {}).get("name"),
                    "script_id": b.get("script_id"),
                    "enabled": b.get("enabled"),
                    "targets": sorted({(t, rid, _name(by_type, t, rid)) for t, rid in refs
                                       if rid not in dev_res_ids}, key=lambda x: (x[0], x[2] or "")),
                })
        switches.append({"device": dev["id"], "name": dev["name"], "model_id": dev["model_id"],
                         "behaviors": linked})

    return {
        "counts": {t: len(v) for t, v in sorted(by_type.items())},
        "devices": devices, "rooms": rooms, "zones": zones,
        "scenes": scenes, "switches": switches,
    }
