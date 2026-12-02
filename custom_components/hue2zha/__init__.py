"""hue2zha: migrate Philips Hue bridges to ZHA.

- action `hue2zha.dump`: read-only dump (GET on the bridge, registry reads);
- panel "Hue → ZHA": backup, migration plan, execution (dry-run by default).
See docs/design.md.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .backup import BackupDownloadView
from .const import DOMAIN, PANEL_URL, STATIC_URL
from .diagnostics import DiagnosticsView
from .ha import fetch_resources, first_hue_bridge, zha_runtime, zigbee_devices
from .manager import Hue2ZhaManager
from .normalize import normalize, strip_secrets
from .websocket import async_register as async_register_websocket

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the dump action, the panel API and the panel (YAML `hue2zha:` or config entry)."""
    if DOMAIN in hass.data:
        return True

    async def _dump(call: ServiceCall) -> ServiceResponse:
        return await _async_dump(hass, return_dump=call.data["return_dump"])

    hass.services.async_register(
        DOMAIN,
        "dump",
        _dump,
        schema=vol.Schema({vol.Optional("return_dump", default=False): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    manager = Hue2ZhaManager(hass)
    await manager.async_load()
    hass.data[DOMAIN] = manager
    await _async_start_oplog(hass, manager)

    async def _stop(_event) -> None:
        await manager.async_shutdown()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop)
    async_register_websocket(hass)
    if hass.http is not None:
        hass.http.register_view(BackupDownloadView())
        hass.http.register_view(DiagnosticsView())
        await _async_register_panel(hass)
    return True


async def _async_start_oplog(hass: HomeAssistant, manager: Hue2ZhaManager) -> None:
    from .oplog import async_versions

    manager.oplog.start()
    plan = manager.plan or {}
    manager.oplog.log("session_start", versions=await async_versions(hass), log_dir=str(manager.oplog.directory),
                      output={"plan_devices": len(plan.get("order") or []), "run_status": manager.run.get("status"),
                              "run_id": manager.run.get("run_id")})


async def _async_register_panel(hass: HomeAssistant, frontend: Path | None = None) -> None:
    if "frontend" not in hass.config.components:
        return
    from homeassistant.components import panel_custom
    from homeassistant.components.http import StaticPathConfig

    frontend = frontend or Path(__file__).parent / "frontend"
    # Cache-busting: the panel is one entry plus ES modules that import each other with relative URLs. The
    # version is therefore a directory of the URL, computed from every file of frontend/: the browser resolves
    # each import under that directory, so a change in any module reaches a browser that has the old version.
    # (A ?v= query on the entry alone would not be inherited by the modules it imports.)
    base = f"{STATIC_URL}/{await hass.async_add_executor_job(_digest, frontend)}"
    await hass.http.async_register_static_paths([StaticPathConfig(base, str(frontend), False)])
    await panel_custom.async_register_panel(
        hass, frontend_url_path=PANEL_URL, webcomponent_name="hue2zha-panel",
        sidebar_title="Hue → ZHA", sidebar_icon="mdi:swap-horizontal-bold",
        module_url=f"{base}/hue2zha-panel.js", require_admin=True, config={})


def _digest(directory: Path) -> str:
    """Short digest of every file of `directory` (relative path and content): any change, addition or rename changes it."""
    sha = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file() and not p.name.startswith(".")):
        sha.update(path.relative_to(directory).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return sha.hexdigest()[:12]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Everything is set up in async_setup; the entry only lets users add the integration from the UI."""
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return True


async def _async_dump(hass: HomeAssistant, return_dump: bool = False) -> dict[str, Any]:
    entry, bridge = first_hue_bridge(hass)
    # aiohue.v2.HueBridgeV2, already authenticated by the Hue integration. GET only.
    from .oplog import LoggingHueApi

    resources, extra_errors = await fetch_resources(LoggingHueApi(bridge.api, hass.data[DOMAIN].oplog, bridge=entry.title))

    resources = strip_secrets(resources)
    norm = normalize(resources)

    hue_reg = _legacy_views(zigbee_devices(hass, "hue"))
    zha_reg = _legacy_views(zigbee_devices(hass, "zha"))
    zha_rt = zha_runtime(hass)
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
    out_dir = Path(hass.config.path(DOMAIN))  # same directory as the backups
    summary = _summary(norm, zha_devices)
    await hass.async_add_executor_job(
        _write, out_dir, meta, resources, norm, zha_devices, summary
    )
    response = {"output_dir": str(out_dir), **meta, **summary}
    if return_dump:
        response["dump"] = norm
        response["zha"] = zha_devices
    return response


def _legacy_views(views: dict[str, dict]) -> dict[str, dict]:
    """Field names of the dump format (ha_device_id, ha_name, ha_area, entity_ids)."""
    return {mac: {"ha_device_id": v["device_id"], "ha_name": v["name"], "ha_area": v["area"],
                  "entity_ids": v["entity_ids"]} for mac, v in views.items()}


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
