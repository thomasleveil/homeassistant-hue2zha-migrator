"""Real side effects of a migration. Only used for runs started with dry_run=False + confirm.

Tested only against mocks. The DELETE of a device through CLIP v2 is assumed to be supported
by the bridge (to validate on hardware before a first real run, see docs/design.md).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .backup import backup_contains
from .oplog import LoggingHueApi, OpLog

PERMIT_DURATION = 254


class HABackend:
    dry_run = False

    def __init__(self, hass: HomeAssistant, *, bridges: dict[str, Any], backup: dict | None,
                 oplog: OpLog | None = None, run_id: str | None = None) -> None:
        self.hass = hass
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

    async def zha_joined(self, item: dict) -> bool:
        return self._zha_device(item["mac"]) is not None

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
        return result
