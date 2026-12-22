"""Real side effects of a migration. Only used for runs started with dry_run=False + confirm.

`HABackend` is the orchestration over three ports (`ports.py`): the Hue bridge, ZHA and Home Assistant
itself. It decides what to read, what to change and in which order, and what to report; the adapters in
`adapters/` make the real calls and log them. Tests drive it on the in-memory fakes of `tests/fakes.py`
through `HABackend.from_ports`.

The DELETE of a device through CLIP v2 is assumed to be supported by the bridge (to validate on hardware
before a first real run, see docs/design.md).
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

from homeassistant.core import HomeAssistant

from .adapters.home_assistant import HomeAssistantAdapter
from .adapters.hue import HueBridgeAdapter
from .adapters.zha import HUE_LIGHT_ENDPOINT, ZhaAdapter
from .backup import backup_contains
from .const import PERMIT_DURATION
from .devices import REGISTRY
from .oplog import OpLog
from .ports import Device, HomeAssistantGateway, HueGateway, ZhaGateway
from .settings import motion_sensitivity_option, powerup_writes

__all__ = [
    "HUE_LIGHT_ENDPOINT",
    "HUE_ONLY_SUFFIXES",
    "PERMIT_DURATION",
    "SETTLE",
    "START_UP_ON_OFF_OPTIONS",
    "HABackend",
]

SETTLE = 3.0  # after the first entity appears, let ZHA create the others before restoring
# Hue-only entities with no ZHA counterpart (their role moves elsewhere): never "to do by hand".
HUE_ONLY_SUFFIXES = ("_zigbee_connectivity",)
# ZCL StartUpOnOff values -> ZHA select options
START_UP_ON_OFF_OPTIONS = {0: "Off", 1: "On", 2: "Toggle", 0xFF: "PreviousValue"}


class HABackend:
    dry_run = False

    def __init__(self, hass: HomeAssistant, *, bridges: dict[str, Any], backup: dict | None,
                 oplog: OpLog | None = None, run_id: str | None = None) -> None:
        hue = HueBridgeAdapter(bridges, oplog, run_id)
        self._setup(hue=hue, zha=ZhaAdapter(hass, oplog, run_id), ha=HomeAssistantAdapter(hass, oplog, run_id),
                    backup=backup)
        self.hass = hass
        self.bridges = hue.bridges
        self.oplog = oplog
        self.run_id = run_id

    @classmethod
    def from_ports(cls, *, hue: HueGateway, zha: ZhaGateway, ha: HomeAssistantGateway,
                   backup: dict | None) -> HABackend:
        """The same orchestration over any implementation of the ports (the fakes of tests/fakes.py)."""
        backend = cls.__new__(cls)
        backend._setup(hue=hue, zha=zha, ha=ha, backup=backup)
        backend.hass = None
        backend.bridges = {}
        backend.oplog = None
        backend.run_id = None
        return backend

    def _setup(self, *, hue: HueGateway, zha: ZhaGateway, ha: HomeAssistantGateway, backup: dict | None) -> None:
        self.hue = hue
        self.zha = zha
        self.ha = ha
        self.backup = backup
        self.settle = SETTLE

    async def backup_contains(self, item: dict) -> bool:
        return backup_contains(self.backup, item)

    # --- Hue bridge ---------------------------------------------------------------------------------
    async def hue_device_present(self, item: dict) -> bool:
        return await self.hue.has_device(item["bridge"], item["hue_device_id"])

    async def hue_device_reachable(self, item: dict) -> bool:
        """The bridge talks to the device right now (zigbee_connectivity "connected"). A device with no
        connectivity resource is not called unreachable: nothing says it is."""
        return await self.hue.is_reachable(item["bridge"], item["hue_device_id"])

    async def remove_from_hue(self, item: dict) -> None:
        await self.hue.delete_device(item["bridge"], item["hue_device_id"])

    # --- ZHA ----------------------------------------------------------------------------------------
    async def permit_join(self, item: dict) -> None:
        await self.zha.open_pairing(PERMIT_DURATION, device=item["id"])

    async def zigbee_channel(self) -> int | None:
        return self.zha.network_channel()

    async def wait_joined(self, item: dict, timeout: float) -> bool:
        """Detect the join from the device and entity registry events (no polling)."""
        if not await self.zha.wait_ready(item["mac"], timeout):
            return False
        if self.settle:
            await asyncio.sleep(self.settle)
        return True

    def _entity(self, device: Device, domain: str, translation_key: str) -> str | None:
        for e in self.ha.device_entities(device.id):
            if e.domain == domain and e.translation_key == translation_key:
                return e.entity_id
        return None

    async def apply_settings(self, item: dict) -> dict:
        """Power-on behavior (ZCL start-up attributes) and motion sensitivity, from the backup."""
        settings = item.get("settings") or {}
        mac = item["mac"]
        result: dict[str, Any] = {}
        writes, notes = powerup_writes(settings.get("powerup"))
        if writes:
            checked = {}
            for w in writes:
                endpoint = self.zha.cluster_endpoint(mac, w["cluster_id"])
                await self.zha.write_attribute(mac, endpoint, w["cluster_id"], w["attribute"], w["value"],
                                               device=item.get("id"))
                checked[w["name"]] = await self.zha.read_attribute(mac, endpoint, w["cluster_id"], w["attribute"])
            result["powerup"] = {"written": len(writes), "notes": notes, "read_back": checked}
        option = motion_sensitivity_option(item.get("model_id"), settings.get("motion_sensitivity"))
        device = self.zha.device(mac)
        if option and device is not None:
            entity_id = self._entity(device, "select", "motion_sensitivity")
            if entity_id:
                await self.ha.select_option(entity_id, option)
                result["motion_sensitivity"] = option
            else:
                result["motion_sensitivity"] = "no_zha_entity"
        return result

    async def verify(self, item: dict) -> dict:
        device = self.zha.device(item["mac"])
        if device is None:
            raise RuntimeError("the device is no longer in ZHA")
        ha = item.get("ha") or {}
        area = self.ha.area_name(device.area_id) if device.area_id else None
        return {"in_zha": True, "name_ok": not ha.get("name") or device.name_by_user == ha["name"],
                "area_ok": not ha.get("area") or (area is not None and area == ha["area"]),
                "entities": len(self.ha.device_entities(device.id))}

    # --- automations generated from the Hue behaviors --------------------------------------------------
    def rules_context(self, migrated: set[str], plan: dict) -> dict:
        from .rules import context_from_backup

        ctx = context_from_backup(self.backup or {}, migrated)
        for uid in list(ctx["light_entities"]):  # lights still on Hue: their current id (renamed since the backup?)
            current = self.ha.entity_id_for("light", "hue", uid)
            if current:
                ctx["light_entities"][uid] = current
        for b in (self.backup or {}).get("bridges", []):  # devices without entities (Green Power Tap)
            for r in b.get("resources", []):
                if r.get("type") == "device" and r["id"] not in ctx["hue_device_ids"]:
                    device = self.ha.hue_device(r["id"])
                    if device:
                        ctx["hue_device_ids"][r["id"]] = device.id
        for item in plan["items"].values():
            if item["hue_device_id"] not in migrated or not item.get("mac"):
                continue
            device = self.zha.device(item["mac"])
            if device is None:
                continue
            ctx["zha_device_ids"][item["hue_device_id"]] = device.id
            entries = self.ha.device_entities(device.id)
            switch = REGISTRY.green_power_switch(item.get("model_id"))
            if switch:  # a Green Power switch: its event entities, by the unique id suffix of the quirk
                events = {e.unique_id.rsplit("-", 1)[-1]: e.entity_id for e in entries
                          if e.domain == "event" and e.unique_id and "-" in e.unique_id}
                ctx["event_entities"][item["hue_device_id"]] = {
                    suffix: events[suffix] for suffix in switch.entities.values() if suffix in events}
            # the entity ZHA really created for the Hue light: a `light`, or for an on/off plug or relay (a `light`
            # resource on the bridge, with no dimming) a `switch` (its configuration switches are not it)
            lights = [e.entity_id for e in entries if e.domain == "light"]
            lights = lights or [e.entity_id for e in entries if e.domain == "switch" and not e.entity_category]
            old = {uid: eid for uid, eid in ctx["light_entities"].items() if eid in (item.get("ha") or {}).get("entity_ids", [])}
            if len(lights) == 1:
                for uid in old or {}:
                    ctx["light_entities"][uid] = lights[0]
            sensors = ctx["sensor_entities"].setdefault(item["hue_device_id"], {})
            for e in entries:
                dc = e.device_class or e.original_device_class
                if e.domain == "binary_sensor" and dc in ("occupancy", "motion"):
                    sensors["motion"] = e.entity_id
                elif e.domain == "sensor" and dc == "illuminance":
                    sensors["illuminance"] = e.entity_id
        return ctx

    async def rules_for(self, item: dict, plan: dict) -> list[dict]:
        from .plan import split_migrated
        from .rules import generate, owned_by

        if not self.backup:
            return []
        migrated, remaining = split_migrated(plan, [item["id"]])
        ctx = self.rules_context(migrated, plan)
        resources = [r for b in self.backup["bridges"] if b["entry_id"] == item["bridge"] for r in b["resources"]]
        from .audit import audit_rules

        proposals = owned_by(generate(resources, ctx), item["hue_device_id"], remaining=remaining)
        rows = audit_rules(proposals, await self.ha_snapshot())  # already there? made by hand on this remote?
        return [p | {"audit": rows[p["id"]]} for p in proposals]

    async def ha_snapshot(self) -> dict:
        """What exists now: automations.yaml, scenes.yaml, helper states, automation entity ids."""
        automations = await self.ha.automations()
        scenes = await self.ha.scenes()
        autos: dict[Any, str | None] = dict(self.ha.automation_entities())
        for a in automations:  # not loaded yet (or never reloaded): the id HA will give it
            autos.setdefault(a.get("id"), None)
        # turned off (or rejected at load: unavailable) = does not fire; not loaded: the audit reads initial_state
        enabled = {a.get("id"): st.state == "on" for a in automations
                   if autos.get(a.get("id")) and (st := self.ha.state(autos[a.get("id")])) is not None}
        states = self.ha.entity_ids_with_state(
            ("input_number", "input_boolean", "input_datetime", "input_text", "input_select"))
        aliases = self.zha.device_ids_by_mac()  # not the Hue device of the same MAC
        return {"automations": automations, "scenes": scenes, "states": states, "automation_entities": autos,
                "device_aliases": aliases, "automation_enabled": enabled}

    async def create_rules(self, proposals: list[dict], modes: dict[str, str] | None = None) -> dict:
        """Scenes to scenes.yaml, automations to automations.yaml, then reload both (same files and reloads
        as the Home Assistant editors). Idempotent and adoptive: an automation already fired by the same
        remote (made by hand, blueprint...) is never doubled: without a choice it is reported as a conflict
        and nothing is written; "adopt" keeps it as is, "keep" writes nothing for it, "update" rewrites it under its own id with its own
        helpers, "replace" writes the generated one and disables the others. Scene entities added by the
        user are kept, except by "replace"."""
        from .audit import adapt, audit_rules
        from .rules import slug
        from .runner import RunError

        modes = modes or {}
        proposals = [p for p in proposals if not p.get("disabled")]  # disabled on Hue: listed, never created
        snapshot = await self.ha_snapshot()
        rows = audit_rules(proposals, snapshot)
        write, adopted, conflicts, disable, kept = [], {}, [], [], []
        for p in proposals:
            row, mode = rows[p["id"]], modes.get(p["id"])
            if mode == "keep":  # batch default for a hand-made / edited one (t478u): untouched, reported
                kept.append(p["id"])
                continue
            live = next((a["id"] for a in row["automations"] if a.get("enabled", True)), None)
            if mode == "adopt" and live:  # never a turned-off one: it does not fire
                adopted[p["id"]] = live
                continue
            # update refused on a blueprint automation or with two enabled ones (audit `update_blocked`): Replace
            if row["status"] == "conflict" and (mode not in ("update", "replace") or (mode == "update" and row.get("update_blocked"))):
                conflicts.append(p["id"])
                continue
            q = adapt(p, row, snapshot, "replace" if mode == "replace" else "update")
            write.append(q)
            disable += [d for d in q["disable"] if d not in disable]
        missing = sorted({h["entity_id"] for p in write for h in p.get("helpers") or []
                          if self.ha.state(h["entity_id"]) is None})
        if missing:  # created first by the panel (Settings > Helpers API); without them the automation half-works
            raise RunError(f"helpers missing: {', '.join(missing)}", "helpers_missing")
        scenes = list({sc["id"]: sc for p in write for sc in p.get("scenes") or []}.values())
        configs = [p["config"] for p in write]
        if scenes:
            await self.ha.save_scenes(scenes)
            real = {f"scene.{slug(sc['name'])}": self.ha.entity_id_for("scene", "homeassistant", sc["id"])
                    for sc in scenes}
            configs = [_replace_ids(c, {k: v for k, v in real.items() if v and v != k}) for c in configs]
        if configs:
            await self.ha.save_automations(configs)
        for entity_id in disable:  # two automations on the same remote would both fire
            await self.ha.turn_off_automation(entity_id)
        # written is not loaded: a config Home Assistant rejects is dropped at reload (or left unavailable)
        loaded = set()
        for c in configs:
            eid = self.ha.entity_id_for("automation", "automation", c["id"])
            st = self.ha.state(eid) if eid else None
            if st is not None and st.state != "unavailable":
                loaded.add(c["id"])
        return {"created": [c["id"] for c in configs if c["id"] in loaded],
                "not_loaded": [c["id"] for c in configs if c["id"] not in loaded],
                "scenes": [sc["id"] for sc in scenes], "adopted": adopted,
                "conflicts": conflicts, "disabled": disable, "kept": kept}

    def _device_name_area(self, device: Device | None) -> tuple[str | None, str | None]:
        if device is None:
            return None, None
        area = self.ha.area_name(device.area_id) if device.area_id else None
        return device.name_by_user or device.name, area

    def _settings_audit(self, device: Device, item: dict) -> list[dict]:
        """Start-up settings and motion sensitivity from the backup vs the ZHA config entities' states
        (what ZHA last read; no Zigbee read here)."""
        settings = item.get("settings") or {}
        out = []
        writes, _ = powerup_writes(settings.get("powerup"))
        for w in writes:
            entity_id = self._entity(device, "select" if w["name"] == "start_up_on_off" else "number", w["name"])
            want: Any = w["value"]
            if w["name"] == "start_up_on_off":
                want = START_UP_ON_OFF_OPTIONS.get(w["value"], w["value"])
            state = self.ha.state(entity_id) if entity_id else None
            have: Any = state.state if state else None
            if have is not None and w["name"] != "start_up_on_off":
                try:
                    have = int(float(have))
                except ValueError:
                    pass
            status = "not_checked" if have in (None, "unknown", "unavailable") else "identical" if have == want else "different"
            out.append({"name": w["name"], "backup": want, "ha": have, "status": status, "entity_id": entity_id})
        option = motion_sensitivity_option(item.get("model_id"), settings.get("motion_sensitivity"))
        if option:
            entity_id = self._entity(device, "select", "motion_sensitivity")
            state = self.ha.state(entity_id) if entity_id else None
            have = state.state if state else None
            status = "not_checked" if have in (None, "unknown", "unavailable") else "identical" if have == option else "different"
            out.append({"name": "motion_sensitivity", "backup": option, "ha": have, "status": status, "entity_id": entity_id})
        return out

    async def audit_backup(self) -> dict:
        """Backup (the only source: the Hue bridge may be empty or gone) vs Home Assistant now: every device
        (in ZHA / still on Hue / missing, name, area, settings), every automation and scene the backup
        produces for the devices now in ZHA (missing / identical / different / conflict), and the hue2zha
        objects of Home Assistant the backup does not produce."""
        from .audit import audit_rules, extra_in_ha
        from .normalize import normalize
        from .plan import build_plan
        from .rules import generate

        backup = self.backup or {"bridges": [], "ha": {"devices": {}}}
        views = (backup.get("ha") or {}).get("devices") or {}
        bridges = [{"entry_id": b["entry_id"], "title": b.get("title"), "norm": normalize(b["resources"]), "ha": views}
                   for b in backup["bridges"]]
        plan = build_plan(bridges)
        devices, migrated = [], set()
        for item in plan["items"].values():
            zha = self.zha.device(item["mac"]) if item.get("mac") and item["category"] != "green_power" else None
            hue = self.ha.hue_device(item["hue_device_id"])
            view = item.get("ha") or {}
            name, area = self._device_name_area(zha or hue)
            row: dict[str, Any] = {"id": item["id"], "hue_device_id": item["hue_device_id"], "mac": item.get("mac"),
                                   "name": {"backup": view.get("name") or item["name"], "ha": name},
                                   "area": {"backup": view.get("area"), "ha": area},
                                   "hue_name": item["name"], "room": item["room"], "category": item["category"],
                                   "icon": item.get("icon"), "still_on_hue": hue is not None,
                                   "where": "zha" if zha else "hue" if hue else "missing", "settings": []}
            for key in ("name", "area"):
                f = row[key]
                f["status"] = "missing" if f["ha"] is None and f["backup"] is not None else \
                    "identical" if (f["ha"] or "").casefold() == (f["backup"] or "").casefold() else "different"
            if zha is not None:
                migrated.add(item["hue_device_id"])
                row["settings"] = self._settings_audit(zha, item)
            fields = [row["name"]["status"], row["area"]["status"]] + [s["status"] for s in row["settings"]]
            row["status"] = "missing" if row["where"] == "missing" else \
                "different" if "different" in fields or "missing" in fields else "identical"
            devices.append(row)
        ctx = self.rules_context(migrated, plan)
        proposals = [p for b in backup["bridges"] for p in generate(b["resources"], ctx)]
        snapshot = await self.ha_snapshot()
        rows = audit_rules(proposals, snapshot)
        rules = [p | {"audit": rows[p["id"]]} for p in proposals]
        summary: dict[str, dict[str, int]] = {"devices": {}, "rules": {}}
        for d in devices:
            summary["devices"][d["status"]] = summary["devices"].get(d["status"], 0) + 1
        for r in rules:
            summary["rules"][r["audit"]["status"]] = summary["rules"].get(r["audit"]["status"], 0) + 1
        return {"devices": devices, "rules": rules, "extra": extra_in_ha(proposals, snapshot), "summary": summary,
                "migrated": sorted(migrated)}

    async def light_state(self, item: dict) -> dict | None:
        """The state of the Hue light entity just before the DELETE (t480u: a reset Hue bulb comes back on
        when it joins ZHA): on/off, brightness, colour (temperature or xy, after the colour mode)."""
        eid = next((e for e in (item.get("ha") or {}).get("entity_ids") or [] if e.startswith("light.")), None)
        st = self.ha.state(eid) if eid else None
        if st is None or st.state not in ("on", "off"):
            return None
        if st.state == "off":
            return {"on": False}
        a, out = st.attributes, {"on": True}
        if a.get("brightness") is not None:
            out["brightness"] = a["brightness"]
        if a.get("color_mode") == "color_temp" and a.get("color_temp_kelvin"):
            out["color_temp_kelvin"] = a["color_temp_kelvin"]
        elif a.get("color_mode") in ("xy", "hs", "rgb", "rgbw", "rgbww") and a.get("xy_color"):
            out["xy_color"] = list(a["xy_color"])
        return out

    async def restore_light(self, item: dict) -> dict:
        """Put back on the ZHA light the state read before the DELETE (best effort: never fails the device)."""
        pre = item.get("pre_state")
        if not pre:
            return {"skipped": "state_unknown"}
        device = self.zha.device(item["mac"])
        eid = next((e.entity_id for e in self.ha.device_entities(device.id)
                    if e.domain == "light"), None) if device else None
        if eid is None:
            return {"skipped": "no_zha_light"}
        on = bool(pre.get("on"))
        try:
            await self.ha.set_light(eid, on, {k: v for k, v in pre.items() if k != "on"} if on else {})
        except Exception as err:  # noqa: BLE001 - the device is migrated; only its previous state is not back
            return {"entity_id": eid, "error": f"{type(err).__name__}: {err}"}
        return {"entity_id": eid, "applied": pre}

    async def restore(self, item: dict) -> dict:
        """Name, area, then entity_ids (one entity per domain on both sides, target id free)."""
        ha = item.get("ha") or {}
        device = self.zha.device(item["mac"])
        result: dict[str, Any] = {"renamed": [], "manual": [], "conflicts": []}
        if device is None or not ha:
            return result
        changes: dict[str, Any] = {}
        if ha.get("name") and device.name_by_user != ha["name"]:
            changes["name_by_user"] = ha["name"]
        area_id = self.ha.area_id_by_name(ha["area"]) if ha.get("area") else None
        if area_id and device.area_id != area_id:
            changes["area_id"] = area_id
        if changes:
            self.ha.update_device(device.id, **changes)
        result |= {k: v for k, v in changes.items()}

        old: dict[str, list[str]] = defaultdict(list)
        for eid in ha.get("entity_ids") or []:
            old[eid.split(".")[0]].append(eid)
        new: dict[str, list[str]] = defaultdict(list)
        for e in self.ha.device_entities(device.id):
            new[e.domain].append(e.entity_id)
        for domain, olds in old.items():
            hue_only = [o for o in olds if o.endswith(HUE_ONLY_SUFFIXES) or domain == "event"]
            if hue_only:
                result.setdefault("hue_only", []).extend(hue_only)
                olds = [o for o in olds if o not in hue_only]
                if not olds:
                    continue
            if domain == "sensor" and len(new.get(domain, [])) != 1:
                pair = _match_sensors(olds, self.ha, new.get(domain, []))
                for src, dst in pair:
                    if src == dst:
                        continue
                    if self.ha.entity(dst) is not None:
                        result["conflicts"].append({"from": src, "to": dst})
                        continue
                    self.ha.rename_entity(src, dst)
                    result["renamed"].append({"from": src, "to": dst})
                result["manual"] += [o for o in olds if o not in {d for _, d in pair}]
                continue
            if len(olds) != 1 or len(new.get(domain, [])) != 1:
                result["manual"] += olds
                continue
            src, dst = new[domain][0], olds[0]
            if src == dst:
                continue
            if self.ha.entity(dst) is not None:
                result["conflicts"].append({"from": src, "to": dst})
                continue
            self.ha.rename_entity(src, dst)
            result["renamed"].append({"from": src, "to": dst})
        self._rename_secondary(device, ha["name"], result) if ha.get("name") else None
        return result

    def _rename_secondary(self, device: Device, name: str, result: dict) -> None:
        """ZHA names the other entities after the model (sensor.signify_netherlands_b_v_lct001_rssi):
        rename them after the device name (sensor.<name>_rssi) when that id is free."""
        from homeassistant.util import slugify

        default = slugify(f"{device.manufacturer or ''} {device.model or ''}".strip()) if device.model else None
        target = slugify(name)
        done = {r["to"] for r in result["renamed"]}
        for e in self.ha.device_entities(device.id):
            domain, obj = e.entity_id.split(".", 1)
            if e.entity_id in done or not default or not obj.startswith(default):
                continue
            rest = obj[len(default):].lstrip("_")
            rest = rest.split("_", 1)[1] if rest[:1].isdigit() and "_" in rest else ("" if rest.isdigit() else rest)
            new_id = f"{domain}.{target}_{rest}" if rest else f"{domain}.{target}"
            if new_id == e.entity_id or self.ha.entity(new_id) is not None:
                continue
            self.ha.rename_entity(e.entity_id, new_id)
            result["renamed"].append({"from": e.entity_id, "to": new_id})


SENSOR_KINDS = ("battery", "illuminance", "temperature")


def _match_sensors(olds: list[str], ha: HomeAssistantGateway, news: list[str]) -> list[tuple[str, str]]:
    """Old Hue sensor -> new ZHA sensor of the same kind (battery, illuminance, temperature)."""
    by_kind: dict[str, list[str]] = defaultdict(list)
    for eid in news:
        e = ha.entity(eid)
        kind = (e.device_class or e.original_device_class) if e else None
        if kind in SENSOR_KINDS:
            by_kind[kind].append(eid)
    pairs = []
    for old in olds:
        kind = next((k for k in SENSOR_KINDS if old.endswith(f"_{k}")), None)
        if kind and len(by_kind.get(kind, [])) == 1:
            pairs.append((by_kind[kind][0], old))
    return pairs


def _replace_ids(obj: Any, mapping: dict[str, str]) -> Any:
    if isinstance(obj, dict):
        return {k: _replace_ids(v, mapping) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_replace_ids(v, mapping) for v in obj]
    return mapping.get(obj, obj) if isinstance(obj, str) else obj
