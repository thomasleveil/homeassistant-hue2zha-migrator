"""Read-only access to the Hue bridges (through the Hue integration) and to HA registries."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

_LOGGER = logging.getLogger(__name__)
# Types the bridge may not include in GET /clip/v2/resource; fetched separately (GET only).
EXTRA_TYPES = ("behavior_instance", "behavior_script")


def hue_bridges(hass: HomeAssistant) -> list[tuple[Any, Any]]:
    """(config entry, HueBridge) for every loaded Hue V2 entry."""
    out = []
    for entry in hass.config_entries.async_loaded_entries("hue"):
        bridge = getattr(entry, "runtime_data", None)
        if bridge is not None and getattr(bridge, "api_version", None) == 2:
            out.append((entry, bridge))
    return out


def first_hue_bridge(hass: HomeAssistant):
    bridges = hue_bridges(hass)
    if not bridges:
        raise HomeAssistantError("No loaded Hue V2 config entry found")
    return bridges[0]


async def fetch_resources(api) -> tuple[list[dict], dict[str, str]]:
    """GET every CLIP v2 resource (plus behaviors when missing). Never writes."""
    resources: list[dict] = await api.request("get", "clip/v2/resource")
    present = {r.get("type") for r in resources}
    errors = {}
    for rtype in EXTRA_TYPES:
        if rtype in present:
            continue
        try:
            resources += await api.request("get", f"clip/v2/resource/{rtype}")
        except Exception as err:  # noqa: BLE001
            errors[rtype] = repr(err)
    return resources, errors


def _references(hass: HomeAssistant, entity_ids: list[str], device_id: str) -> tuple[list[str], list[str]]:
    autos: set[str] = set()
    scripts: set[str] = set()
    try:
        from homeassistant.components.automation import automations_with_device, automations_with_entity

        autos |= set(automations_with_device(hass, device_id))
        for eid in entity_ids:
            autos |= set(automations_with_entity(hass, eid))
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("automation lookup unavailable: %s", err)
    try:
        from homeassistant.components.script import scripts_with_device, scripts_with_entity

        scripts |= set(scripts_with_device(hass, device_id))
        for eid in entity_ids:
            scripts |= set(scripts_with_entity(hass, eid))
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("script lookup unavailable: %s", err)
    return sorted(autos), sorted(scripts)


def ha_device_view(hass: HomeAssistant, device: dr.DeviceEntry, *, detailed: bool = False) -> dict[str, Any]:
    ent_reg = er.async_get(hass)
    area = ar.async_get(hass).async_get_area(device.area_id) if device.area_id else None
    entities = er.async_entries_for_device(ent_reg, device.id, True)
    entity_ids = sorted(e.entity_id for e in entities)
    view: dict[str, Any] = {
        "device_id": device.id, "name": device.name_by_user or device.name,
        "area": area.name if area else None, "entity_ids": entity_ids,
    }
    if detailed:
        view["automations"], view["scripts"] = _references(hass, entity_ids, device.id)
        view["entities"] = [{"entity_id": e.entity_id, "unique_id": e.unique_id, "platform": e.platform,
                             "name": e.name, "original_name": e.original_name,
                             "disabled_by": e.disabled_by, "hidden_by": e.hidden_by} for e in entities]
    return view


def zigbee_devices(hass: HomeAssistant, domain: str, *, detailed: bool = False) -> dict[str, dict]:
    """zigbee MAC/IEEE -> HA device view, for devices of `domain` config entries."""
    dev_reg = dr.async_get(hass)
    out: dict[str, dict] = {}
    for entry in hass.config_entries.async_entries(domain):
        for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
            for ctype, value in device.connections:
                if ctype == dr.CONNECTION_ZIGBEE:
                    out[value.lower()] = ha_device_view(hass, device, detailed=detailed)
    return out


def zha_runtime(hass: HomeAssistant) -> dict[str, dict]:
    """IEEE -> ZHA runtime info. Best effort, read only."""
    try:
        from homeassistant.components.zha.helpers import get_zha_gateway_proxy

        proxy = get_zha_gateway_proxy(hass)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("ZHA gateway not available: %s", err)
        return {}
    out = {}
    for ieee, dev_proxy in proxy.device_proxies.items():
        dev = dev_proxy.device
        out[str(ieee).lower()] = {
            "is_coordinator": bool(getattr(dev, "is_coordinator", False)),
            "nwk": str(getattr(dev, "nwk", "")),
            "device_type": str(getattr(dev, "device_type", "")),
            "available": getattr(dev, "available", None),
            "manufacturer": getattr(dev, "manufacturer", None),
            "model": getattr(dev, "model", None),
        }
    return out


def coordinator_area(hass: HomeAssistant) -> str | None:
    zha_reg = zigbee_devices(hass, "zha")
    for ieee, info in zha_runtime(hass).items():
        if info["is_coordinator"] and ieee in zha_reg:
            return zha_reg[ieee]["area"]
    return None
