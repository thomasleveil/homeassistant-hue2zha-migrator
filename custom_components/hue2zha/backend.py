"""Real side effects of a migration. Only used for runs started with dry_run=False + confirm.

Tested only against mocks. The DELETE of a device through CLIP v2 is assumed to be supported
by the bridge (to validate on hardware before a first real run, see docs/design.md).
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .backup import backup_contains
from .oplog import LoggingHueApi, OpLog
from .settings import motion_sensitivity_option, powerup_writes

_LOGGER = logging.getLogger(__name__)
PERMIT_DURATION = 254
SETTLE = 3.0  # after the first entity appears, let ZHA create the others before restoring
HUE_LIGHT_ENDPOINT = 11  # Hue bulbs expose their light clusters on endpoint 11
# Hue-only entities with no ZHA counterpart (their role moves elsewhere): never "to do by hand".
HUE_ONLY_SUFFIXES = ("_zigbee_connectivity",)


class HABackend:
    dry_run = False

    def __init__(self, hass: HomeAssistant, *, bridges: dict[str, Any], backup: dict | None,
                 oplog: OpLog | None = None, run_id: str | None = None) -> None:
        self.hass = hass
        self.settle = SETTLE
        # hue entry_id -> aiohue HueBridgeV2, every request logged (method, resource, outcome; never the key)
        self.bridges = {k: LoggingHueApi(v, oplog, bridge=k, run_id=run_id) for k, v in bridges.items()}
        self.backup = backup
        self.oplog = oplog
        self.run_id = run_id

    def _ha_call(self, op: str, call: str, **fields):
        if self.oplog is None:
            from contextlib import nullcontext
            return nullcontext({})
        return self.oplog.timed(op, call=call, run_id=self.run_id, dry_run=False, **fields)

    async def backup_contains(self, item: dict) -> bool:
        return backup_contains(self.backup, item)

    def _api(self, item: dict):
        return self.bridges[item["bridge"]]

    async def hue_device_present(self, item: dict) -> bool:
        devices = await self._api(item).request("get", "clip/v2/resource/device")
        return any(d.get("id") == item["hue_device_id"] for d in devices)

    async def remove_from_hue(self, item: dict) -> None:
        await self._api(item).request("delete", f"clip/v2/resource/device/{item['hue_device_id']}")

    async def permit_join(self, item: dict) -> None:
        with self._ha_call("zha_api", "zha.permit", input={"duration": PERMIT_DURATION}, device={"id": item["id"]}):
            await self.hass.services.async_call("zha", "permit", {"duration": PERMIT_DURATION}, blocking=True)

    def _zha_device(self, mac: str) -> dr.DeviceEntry | None:
        dev_reg = dr.async_get(self.hass)
        for entry in self.hass.config_entries.async_entries("zha"):
            for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
                if (dr.CONNECTION_ZIGBEE, mac) in device.connections:
                    return device
        return None

    def _ready(self, mac: str) -> dr.DeviceEntry | None:
        """In ZHA with at least one entity (ZHA creates them once the device is initialized)."""
        device = self._zha_device(mac)
        if device is None or not er.async_entries_for_device(er.async_get(self.hass), device.id, True):
            return None
        return device

    async def wait_joined(self, item: dict, timeout: float) -> bool:
        """Detect the join from the device and entity registry events (no polling)."""
        mac = item["mac"]
        if self._ready(mac) is None:
            joined = asyncio.Event()

            @callback
            def _changed(_event: Event) -> None:
                if self._ready(mac) is not None:
                    joined.set()

            unsubs = [self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, _changed),
                      self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _changed)]
            try:
                await asyncio.wait_for(joined.wait(), timeout)
            except TimeoutError:
                return self._ready(mac) is not None
            finally:
                for unsub in unsubs:
                    unsub()
        if self.settle:
            await asyncio.sleep(self.settle)
        return True

    def _endpoint(self, mac: str, cluster_id: int) -> int:
        try:
            from homeassistant.components.zha.helpers import get_zha_gateway_proxy

            proxy = get_zha_gateway_proxy(self.hass)
            for ieee, dev_proxy in proxy.device_proxies.items():
                if str(ieee).lower() == mac.lower():
                    for ep_id, ep in dev_proxy.device.device.endpoints.items():
                        if ep_id and cluster_id in getattr(ep, "in_clusters", {}):
                            return ep_id
        except Exception as err:  # noqa: BLE001 - best effort, Hue lights use endpoint 11
            _LOGGER.debug("endpoint lookup failed, using %s: %s", HUE_LIGHT_ENDPOINT, err)
        return HUE_LIGHT_ENDPOINT

    async def _read_back(self, mac: str, endpoint: int, cluster_id: int, attribute: int) -> Any:
        """Read the attribute again from the device (best effort; None when it cannot be read)."""
        try:
            from homeassistant.components.zha.helpers import get_zha_gateway_proxy

            proxy = get_zha_gateway_proxy(self.hass)
            dev = next(p.device.device for ieee, p in proxy.device_proxies.items() if str(ieee).lower() == mac.lower())
            cluster = dev.endpoints[endpoint].in_clusters[cluster_id]
            ok, _failed = await cluster.read_attributes([attribute], allow_cache=False)
            return ok.get(attribute)
        except Exception:  # noqa: BLE001
            return None

    def _entity(self, device: dr.DeviceEntry, domain: str, translation_key: str) -> str | None:
        for e in er.async_entries_for_device(er.async_get(self.hass), device.id, True):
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
                data = {"ieee": mac, "endpoint_id": self._endpoint(mac, w["cluster_id"]), "cluster_id": w["cluster_id"],
                        "cluster_type": "in", "attribute": w["attribute"], "value": w["value"]}
                with self._ha_call("zha_api", "zha.set_zigbee_cluster_attribute", input=data, device={"id": item.get("id")}):
                    await self.hass.services.async_call("zha", "set_zigbee_cluster_attribute", data, blocking=True)
                checked[w["name"]] = await self._read_back(mac, data["endpoint_id"], w["cluster_id"], w["attribute"])
            result["powerup"] = {"written": len(writes), "notes": notes, "read_back": checked}
        option = motion_sensitivity_option(item.get("model_id"), settings.get("motion_sensitivity"))
        device = self._zha_device(mac)
        if option and device is not None:
            entity_id = self._entity(device, "select", "motion_sensitivity")
            if entity_id:
                data = {"entity_id": entity_id, "option": option}
                with self._ha_call("ha_api", "select.select_option", input=data):
                    await self.hass.services.async_call("select", "select_option", data, blocking=True)
                result["motion_sensitivity"] = option
            else:
                result["motion_sensitivity"] = "no_zha_entity"
        return result

    async def verify(self, item: dict) -> dict:
        device = self._zha_device(item["mac"])
        if device is None:
            raise RuntimeError("the device is no longer in ZHA")
        ha = item.get("ha") or {}
        area = ar.async_get(self.hass).async_get_area(device.area_id) if device.area_id else None
        return {"in_zha": True, "name_ok": not ha.get("name") or device.name_by_user == ha["name"],
                "area_ok": not ha.get("area") or (area is not None and area.name == ha["area"]),
                "entities": len(er.async_entries_for_device(er.async_get(self.hass), device.id, True))}

    # --- automations generated from the Hue behaviors --------------------------------------------------
    def rules_context(self, migrated: set[str], plan: dict) -> dict:
        from .rules import context_from_backup

        ctx = context_from_backup(self.backup or {}, migrated)
        ent_reg = er.async_get(self.hass)
        for uid in list(ctx["light_entities"]):  # lights still on Hue: their current id (renamed since the backup?)
            current = ent_reg.async_get_entity_id("light", "hue", uid)
            if current:
                ctx["light_entities"][uid] = current
        dev_reg = dr.async_get(self.hass)
        for b in (self.backup or {}).get("bridges", []):  # devices without entities (Green Power Tap)
            for r in b.get("resources", []):
                if r.get("type") == "device" and r["id"] not in ctx["hue_device_ids"]:
                    device = dev_reg.async_get_device(identifiers={("hue", r["id"])})
                    if device:
                        ctx["hue_device_ids"][r["id"]] = device.id
        for item in plan["items"].values():
            if item["hue_device_id"] not in migrated or not item.get("mac"):
                continue
            device = self._zha_device(item["mac"])
            if device is None:
                continue
            ctx["zha_device_ids"][item["hue_device_id"]] = device.id
            entries = er.async_entries_for_device(ent_reg, device.id, True)
            lights = [e.entity_id for e in entries if e.domain == "light"]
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
        from .plan import TERMINAL, execution_order
        from .rules import generate, owned_by

        if not self.backup:
            return []
        migrated = {it["hue_device_id"] for it in plan["items"].values()
                    if it["state"] in ("restored", "configured") or it["id"] == item["id"]}
        remaining = {plan["items"][i]["hue_device_id"] for i in execution_order(plan)
                     if plan["items"][i]["state"] not in TERMINAL and i != item["id"]}
        ctx = self.rules_context(migrated, plan)
        resources = [r for b in self.backup["bridges"] if b["entry_id"] == item["bridge"] for r in b["resources"]]
        return owned_by(generate(resources, ctx), item["hue_device_id"], remaining=remaining)

    async def create_rules(self, proposals: list[dict]) -> dict:
        """Scenes to scenes.yaml, automations to automations.yaml (same id: replaced, never duplicated),
        then reload both. Same files and reloads as the Home Assistant scene/automation editors."""
        from .rules import slug
        from .runner import RunError

        proposals = [p for p in proposals if not p.get("disabled")]  # disabled on Hue: listed, never created
        missing = sorted({h["entity_id"] for p in proposals for h in p.get("helpers") or []
                          if self.hass.states.get(h["entity_id"]) is None})
        if missing:  # created first by the panel (Settings > Helpers API); without them the automation half-works
            raise RunError(f"helpers missing: {', '.join(missing)}", "helpers_missing")
        scenes = list({sc["id"]: sc for p in proposals for sc in p.get("scenes") or []}.values())
        configs = [p["config"] for p in proposals]
        if scenes:
            with self._ha_call("ha_api", "scenes.yaml", input={"ids": [sc["id"] for sc in scenes]}):
                await self.hass.async_add_executor_job(_write_by_id, self.hass.config.path("scenes.yaml"), scenes)
                await self.hass.services.async_call("scene", "reload", {}, blocking=True)
            ent_reg = er.async_get(self.hass)
            real = {f"scene.{slug(sc['name'])}": ent_reg.async_get_entity_id("scene", "homeassistant", sc["id"])
                    for sc in scenes}
            configs = [_replace_ids(c, {k: v for k, v in real.items() if v and v != k}) for c in configs]
        with self._ha_call("ha_api", "automations.yaml", input={"ids": [c["id"] for c in configs]}):
            await self.hass.async_add_executor_job(_write_by_id, self.hass.config.path("automations.yaml"), configs)
            await self.hass.services.async_call("automation", "reload", {}, blocking=True)
        return {"created": [c["id"] for c in configs], "scenes": [sc["id"] for sc in scenes]}

    async def restore(self, item: dict) -> dict:
        """Name, area, then entity_ids (one entity per domain on both sides, target id free)."""
        ha = item.get("ha") or {}
        device = self._zha_device(item["mac"])
        result: dict[str, Any] = {"renamed": [], "manual": [], "conflicts": []}
        if device is None or not ha:
            return result
        changes: dict[str, Any] = {}
        if ha.get("name") and device.name_by_user != ha["name"]:
            changes["name_by_user"] = ha["name"]
        area = ar.async_get(self.hass).async_get_area_by_name(ha["area"]) if ha.get("area") else None
        if area and device.area_id != area.id:
            changes["area_id"] = area.id
        if changes:
            with self._ha_call("ha_api", "device_registry.update", input={"device_id": device.id, **changes}):
                dr.async_get(self.hass).async_update_device(device.id, **changes)
        result |= {k: v for k, v in changes.items()}

        ent_reg = er.async_get(self.hass)
        old: dict[str, list[str]] = defaultdict(list)
        for eid in ha.get("entity_ids") or []:
            old[eid.split(".")[0]].append(eid)
        new: dict[str, list[str]] = defaultdict(list)
        for e in er.async_entries_for_device(ent_reg, device.id, True):
            new[e.domain].append(e.entity_id)
        for domain, olds in old.items():
            hue_only = [o for o in olds if o.endswith(HUE_ONLY_SUFFIXES) or domain == "event"]
            if hue_only:
                result.setdefault("hue_only", []).extend(hue_only)
                olds = [o for o in olds if o not in hue_only]
                if not olds:
                    continue
            if domain == "sensor" and len(new.get(domain, [])) != 1:
                pair = _match_sensors(olds, ent_reg, new.get(domain, []))
                for src, dst in pair:
                    if src == dst:
                        continue
                    if ent_reg.async_get(dst) is not None:
                        result["conflicts"].append({"from": src, "to": dst})
                        continue
                    with self._ha_call("ha_api", "entity_registry.update", input={"entity_id": src, "new_entity_id": dst}):
                        ent_reg.async_update_entity(src, new_entity_id=dst)
                    result["renamed"].append({"from": src, "to": dst})
                result["manual"] += [o for o in olds if o not in {d for _, d in pair}]
                continue
            if len(olds) != 1 or len(new.get(domain, [])) != 1:
                result["manual"] += olds
                continue
            src, dst = new[domain][0], olds[0]
            if src == dst:
                continue
            if ent_reg.async_get(dst) is not None:
                result["conflicts"].append({"from": src, "to": dst})
                continue
            with self._ha_call("ha_api", "entity_registry.update", input={"entity_id": src, "new_entity_id": dst}):
                ent_reg.async_update_entity(src, new_entity_id=dst)
            result["renamed"].append({"from": src, "to": dst})
        self._rename_secondary(device, ha["name"], result) if ha.get("name") else None
        return result

    def _rename_secondary(self, device: dr.DeviceEntry, name: str, result: dict) -> None:
        """ZHA names the other entities after the model (sensor.signify_netherlands_b_v_lct001_rssi):
        rename them after the device name (sensor.<name>_rssi) when that id is free."""
        from homeassistant.util import slugify

        ent_reg = er.async_get(self.hass)
        default = slugify(f"{device.manufacturer or ''} {device.model or ''}".strip()) if device.model else None
        target = slugify(name)
        done = {r["to"] for r in result["renamed"]}
        for e in er.async_entries_for_device(ent_reg, device.id, True):
            domain, obj = e.entity_id.split(".", 1)
            if e.entity_id in done or not default or not obj.startswith(default):
                continue
            rest = obj[len(default):].lstrip("_")
            rest = rest.split("_", 1)[1] if rest[:1].isdigit() and "_" in rest else ("" if rest.isdigit() else rest)
            new_id = f"{domain}.{target}_{rest}" if rest else f"{domain}.{target}"
            if new_id == e.entity_id or ent_reg.async_get(new_id) is not None:
                continue
            with self._ha_call("ha_api", "entity_registry.update", input={"entity_id": e.entity_id, "new_entity_id": new_id}):
                ent_reg.async_update_entity(e.entity_id, new_entity_id=new_id)
            result["renamed"].append({"from": e.entity_id, "to": new_id})


SENSOR_KINDS = ("battery", "illuminance", "temperature")


def _match_sensors(olds: list[str], ent_reg: er.EntityRegistry, news: list[str]) -> list[tuple[str, str]]:
    """Old Hue sensor -> new ZHA sensor of the same kind (battery, illuminance, temperature)."""
    by_kind: dict[str, list[str]] = defaultdict(list)
    for eid in news:
        e = ent_reg.async_get(eid)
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


def _write_by_id(path: str, configs: list[dict]) -> None:
    import os

    from homeassistant.util.file import write_utf8_file_atomic
    from homeassistant.util.yaml import dump, load_yaml

    current = load_yaml(path) if os.path.exists(path) else []
    current = list(current or [])
    for cfg in configs:
        idx = next((i for i, a in enumerate(current) if isinstance(a, dict) and a.get("id") == cfg["id"]), None)
        if idx is None:
            current.append(cfg)
        else:
            current[idx] = cfg
    write_utf8_file_atomic(path, dump(current))
