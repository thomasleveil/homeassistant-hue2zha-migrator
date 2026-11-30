"""hue2zha PoC: read-only dump of the Hue bridge via the existing Hue integration.

Nothing here writes to the Hue bridge or to Home Assistant registries: only GET
requests on the bridge and reads of the device/entity/area registries.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .normalize import normalize, strip_secrets

_LOGGER = logging.getLogger(__name__)
DOMAIN = "hue2zha"
CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)
# Types the bridge may not include in GET /clip/v2/resource; fetched separately (GET only).
EXTRA_TYPES = ("behavior_instance", "behavior_script")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the read-only dump action."""

    async def _dump(call: ServiceCall) -> ServiceResponse:
        return await _async_dump(hass, return_dump=call.data["return_dump"])

    hass.services.async_register(
        DOMAIN,
        "dump",
        _dump,
        schema=vol.Schema({vol.Optional("return_dump", default=False): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


def _hue_bridge(hass: HomeAssistant):
    """Return the HueBridge object of the first loaded V2 Hue config entry."""
    for entry in hass.config_entries.async_loaded_entries("hue"):
        bridge = getattr(entry, "runtime_data", None)
        if bridge is not None and getattr(bridge, "api_version", None) == 2:
            return entry, bridge
    raise HomeAssistantError("No loaded Hue V2 config entry found")


def _ha_device_view(hass: HomeAssistant, device: dr.DeviceEntry) -> dict[str, Any]:
    ent_reg = er.async_get(hass)
    area_reg = ar.async_get(hass)
    area = area_reg.async_get_area(device.area_id) if device.area_id else None
    return {
        "ha_device_id": device.id,
        "ha_name": device.name_by_user or device.name,
        "ha_area": area.name if area else None,
        "entity_ids": sorted(e.entity_id for e in er.async_entries_for_device(ent_reg, device.id, True)),
    }


def _zigbee_devices(hass: HomeAssistant, domain: str) -> dict[str, dict]:
    """Map zigbee MAC/IEEE -> HA device view for devices owned by `domain` entries."""
    dev_reg = dr.async_get(hass)
    out: dict[str, dict] = {}
    for entry in hass.config_entries.async_entries(domain):
        for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
            for ctype, value in device.connections:
                if ctype == dr.CONNECTION_ZIGBEE:
                    out[value.lower()] = _ha_device_view(hass, device)
    return out


def _zha_runtime(hass: HomeAssistant) -> dict[str, dict]:
    """IEEE -> ZHA runtime info (device type, availability). Best effort, read only."""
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


async def _async_dump(hass: HomeAssistant, return_dump: bool = False) -> dict[str, Any]:
    entry, bridge = _hue_bridge(hass)
    api = bridge.api  # aiohue.v2.HueBridgeV2, already authenticated by the Hue integration
    resources: list[dict] = await api.request("get", "clip/v2/resource")
    present = {r.get("type") for r in resources}
    extra_errors = {}
    for rtype in EXTRA_TYPES:
        if rtype in present:
            continue
        try:
            resources += await api.request("get", f"clip/v2/resource/{rtype}")
        except Exception as err:  # noqa: BLE001
            extra_errors[rtype] = repr(err)

    resources = strip_secrets(resources)
    norm = normalize(resources)

    hue_reg = _zigbee_devices(hass, "hue")
    zha_reg = _zigbee_devices(hass, "zha")
    zha_rt = _zha_runtime(hass)
    for dev in norm["devices"]:
        mac = (dev.get("mac") or "").lower()
        dev["ha_hue"] = hue_reg.get(mac)
        dev["ha_zha"] = zha_reg.get(mac)
    zha_devices = [
        {"ieee": ieee, "is_coordinator": False, **view, **zha_rt.get(ieee, {}),
         "in_hue_bridge": ieee in {(d.get("mac") or "").lower() for d in norm["devices"]}}
        for ieee, view in sorted(zha_reg.items())
    ]

    meta = {
        "generated_at": datetime.now(UTC).isoformat(),
        "hue_entry_title": entry.title,
        "resource_count": len(resources),
        "extra_fetch_errors": extra_errors,
    }
    out_dir = Path(hass.config.path(DOMAIN))
    summary = _summary(norm, zha_devices)
    await hass.async_add_executor_job(
        _write, out_dir, meta, resources, norm, zha_devices, summary
    )
    response = {"output_dir": str(out_dir), **meta, **summary}
    if return_dump:
        response["dump"] = norm
        response["zha"] = zha_devices
    return response


def _summary(norm: dict, zha_devices: list[dict]) -> dict[str, Any]:
    devs = norm["devices"]
    with_mac = [d for d in devs if d["mac"]]
    return {
        "counts": norm["counts"],
        "devices": len(devs),
        "devices_with_mac": len(with_mac),
        "mac_matched_in_ha_hue_registry": sum(1 for d in with_mac if d["ha_hue"]),
        "already_in_zha": [d["name"] for d in with_mac if d["ha_zha"]],
        "green_power": [d["name"] for d in devs if d["role"] == "green_power"],
        "non_zigbee": [d["name"] for d in devs if d["role"] == "non_zigbee"],
        "zha_devices": sum(1 for d in zha_devices if not d["is_coordinator"]),
        "switches_with_behavior": sum(1 for s in norm["switches"] if s["behavior"]),
    }


def _write(out_dir: Path, meta, resources, norm, zha_devices, summary) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    dump = lambda name, data: (out_dir / name).write_text(
        json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    dump("hue_dump_raw.json", {"meta": meta, "data": resources})
    dump("hue_dump.json", {"meta": meta, **norm})
    dump("zha_devices.json", zha_devices)
    lines = [f"# Hue → ZHA dump ({meta['generated_at']})", "", "## Summary", ""]
    lines += [f"- {k}: {v}" for k, v in summary.items()]
    lines += ["", "## Devices", "", "| name | model | MAC | room | role | HA Hue | in ZHA |", "|---|---|---|---|---|---|---|"]
    for d in sorted(norm["devices"], key=lambda d: (d["role"], d["room"] or "", d["name"] or "")):
        lines.append(f"| {d['name']} | {d['model_id']} | {d['mac'] or '-'} | {d['room'] or '-'} | {d['role']} | "
                     f"{'yes' if d['ha_hue'] else 'no'} | {'yes' if d['ha_zha'] else 'no'} |")
    lines += ["", "## Switches", ""]
    for s in norm["switches"]:
        lines.append(f"- **{s['name']}** ({s['model_id']})" + ("" if s["behavior"] else ": no behavior"))
        for btn in s["buttons"]:
            where = ", ".join(w["name"] or "?" for w in btn["where"])
            events = "; ".join(f"{k}={v['type']}" for k, v in btn["events"].items())
            lines.append(f"  - button {btn['control_id']} → {where}: {events}")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
