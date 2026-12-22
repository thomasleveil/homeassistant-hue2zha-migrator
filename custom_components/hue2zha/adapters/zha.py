"""ZHA port over the ZHA integration: its actions, its gateway proxy, and the devices it registers."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ..oplog import OpLog
from . import logged_call

_LOGGER = logging.getLogger(__name__)
HUE_LIGHT_ENDPOINT = 11  # Hue bulbs expose their light clusters on endpoint 11


class ZhaAdapter:
    def __init__(self, hass: HomeAssistant, oplog: OpLog | None = None, run_id: str | None = None) -> None:
        self.hass = hass
        self.oplog = oplog
        self.run_id = run_id

    async def open_pairing(self, duration: int, *, device: str | None) -> None:
        with logged_call(self.oplog, self.run_id, "zha_api", "zha.permit", input={"duration": duration},
                         device={"id": device}):
            await self.hass.services.async_call("zha", "permit", {"duration": duration}, blocking=True)

    def device(self, mac: str) -> dr.DeviceEntry | None:
        dev_reg = dr.async_get(self.hass)
        for entry in self.hass.config_entries.async_entries("zha"):
            for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
                if (dr.CONNECTION_ZIGBEE, mac) in device.connections:
                    return device
        return None

    def device_ids_by_mac(self) -> dict[str, str]:
        zha = {e.entry_id for e in self.hass.config_entries.async_entries("zha")}  # not the Hue device of the same MAC
        dev_reg = dr.async_get(self.hass)
        return {mac.lower(): d.id for entry_id in zha for d in dr.async_entries_for_config_entry(dev_reg, entry_id)
                for kind, mac in d.connections if kind == dr.CONNECTION_ZIGBEE}

    def network_channel(self) -> int | None:
        """Read from the running gateway (the proxy cluster_endpoint and read_attribute use); 0 is zigpy's
        "no channel set"."""
        try:
            from homeassistant.components.zha.helpers import get_zha_gateway_proxy

            channel = get_zha_gateway_proxy(self.hass).gateway.state.network_info.channel
        except Exception as err:  # noqa: BLE001 - ZHA not set up, or its internals changed: unknown
            _LOGGER.debug("ZHA channel unreadable: %s", err)
            return None
        return int(channel) or None

    def _ready(self, mac: str) -> bool:
        """In ZHA with at least one entity (ZHA creates them once the device is initialized)."""
        device = self.device(mac)
        return device is not None and bool(er.async_entries_for_device(er.async_get(self.hass), device.id, True))

    async def wait_ready(self, mac: str, timeout: float) -> bool:
        """Detect the join from the device and entity registry events (no polling)."""
        if self._ready(mac):
            return True
        joined = asyncio.Event()

        @callback
        def _changed(_event: Event) -> None:
            if self._ready(mac):
                joined.set()

        unsubs = [self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, _changed),
                  self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _changed)]
        try:
            await asyncio.wait_for(joined.wait(), timeout)
        except TimeoutError:
            return self._ready(mac)
        finally:
            for unsub in unsubs:
                unsub()
        return True

    def cluster_endpoint(self, mac: str, cluster_id: int) -> int:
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

    async def write_attribute(self, mac: str, endpoint: int, cluster_id: int, attribute: int, value: Any, *,
                              device: str | None) -> None:
        data = {"ieee": mac, "endpoint_id": endpoint, "cluster_id": cluster_id,
                "cluster_type": "in", "attribute": attribute, "value": value}
        with logged_call(self.oplog, self.run_id, "zha_api", "zha.set_zigbee_cluster_attribute", input=data,
                         device={"id": device}):
            await self.hass.services.async_call("zha", "set_zigbee_cluster_attribute", data, blocking=True)

    async def read_attribute(self, mac: str, endpoint: int, cluster_id: int, attribute: int) -> Any:
        """Best effort: None when it cannot be read."""
        try:
            from homeassistant.components.zha.helpers import get_zha_gateway_proxy

            proxy = get_zha_gateway_proxy(self.hass)
            dev = next(p.device.device for ieee, p in proxy.device_proxies.items() if str(ieee).lower() == mac.lower())
            cluster = dev.endpoints[endpoint].in_clusters[cluster_id]
            ok, _failed = await cluster.read_attributes([attribute], allow_cache=False)
            return ok.get(attribute)
        except Exception:  # noqa: BLE001
            return None
