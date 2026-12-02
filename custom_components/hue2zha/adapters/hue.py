"""Hue port over the aiohue CLIP v2 clients of the Hue integration (one per bridge).

The DELETE of a device through CLIP v2 is assumed to be supported by the bridge: tested only against
fakes, to validate on hardware before a first real run (see docs/design.md).
"""

from __future__ import annotations

from typing import Any

from ..oplog import LoggingHueApi, OpLog


class HueBridgeAdapter:
    def __init__(self, bridges: dict[str, Any], oplog: OpLog | None = None, run_id: str | None = None) -> None:
        # hue entry_id -> aiohue HueBridgeV2, every request logged (method, resource, outcome; never the key)
        self.bridges = {k: LoggingHueApi(v, oplog, bridge=k, run_id=run_id) for k, v in bridges.items()}

    async def has_device(self, bridge: str, hue_device_id: str) -> bool:
        devices = await self.bridges[bridge].request("get", "clip/v2/resource/device")
        return any(d.get("id") == hue_device_id for d in devices)

    async def is_reachable(self, bridge: str, hue_device_id: str) -> bool:
        """zigbee_connectivity "connected". A device with no connectivity resource is not called
        unreachable: nothing says it is."""
        services = await self.bridges[bridge].request("get", "clip/v2/resource/zigbee_connectivity")
        status = next((s.get("status") for s in services if (s.get("owner") or {}).get("rid") == hue_device_id), None)
        return status in (None, "connected")

    async def delete_device(self, bridge: str, hue_device_id: str) -> None:
        await self.bridges[bridge].request("delete", f"clip/v2/resource/device/{hue_device_id}")
