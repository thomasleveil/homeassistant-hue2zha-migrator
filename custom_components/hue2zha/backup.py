"""Full, downloadable backup of the Hue configuration and of the HA config linked to it."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import Any

from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar

from .const import BACKUP_DIR, DOMAIN
from .ha import fetch_bridge, require_hue_bridges, zigbee_devices
from .normalize import strip_secrets

_LOGGER = logging.getLogger(__name__)
FORMAT = "hue2zha-backup/1"
BACKUP_ID = re.compile(r"^hue2zha_backup_\d{8}T\d{6}Z(?:_\d+)?$")


def backup_dir(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(DOMAIN, BACKUP_DIR))


async def async_create_backup(hass: HomeAssistant) -> dict[str, Any]:
    """GET every bridge, read the registries, write one JSON file. Nothing is modified."""
    bridges = []
    for entry, bridge in require_hue_bridges(hass):
        resources, errors = await fetch_bridge(entry, bridge, getattr(hass.data.get(DOMAIN), "oplog", None))
        bridges.append({"entry_id": entry.entry_id, "title": entry.title, "unique_id": entry.unique_id,
                        "fetch_errors": errors, "resources": strip_secrets(resources)})
    now = datetime.now(UTC)
    data = {
        "meta": {"format": FORMAT, "created_at": now.isoformat(), "ha_version": HA_VERSION,
                 "note": "Hue application keys are never exported."},
        "bridges": bridges,
        "ha": {"devices": zigbee_devices(hass, "hue", detailed=True),
               "areas": sorted(a.name for a in ar.async_get(hass).async_list_areas())},
    }
    meta = await hass.async_add_executor_job(_write, backup_dir(hass), now, data)
    _LOGGER.info("backup %s written (%d bridge(s), %d resources, %d HA devices, %d bytes)", meta["id"],
                 len(meta["bridges"]), meta["resources"], meta["ha_devices"], meta["size"])
    return meta


def _write(directory: Path, now: datetime, data: dict) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    base = f"hue2zha_backup_{now.strftime('%Y%m%dT%H%M%SZ')}"
    bid, n = base, 1
    while (directory / f"{bid}.json").exists():
        n += 1
        bid = f"{base}_{n}"
    path = directory / f"{bid}.json"
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return _meta(path, data)


def _meta(path: Path, data: dict) -> dict:
    return {"id": path.stem, "created_at": data["meta"]["created_at"], "size": path.stat().st_size,
            "bridges": [b["title"] for b in data["bridges"]],
            "resources": sum(len(b["resources"]) for b in data["bridges"]),
            "ha_devices": len(data["ha"]["devices"])}


def list_backups(directory: Path) -> list[dict]:
    out = []
    for path in sorted(directory.glob("hue2zha_backup_*.json"), reverse=True):
        try:
            out.append(_meta(path, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError, KeyError):
            continue
    return out


def load_backup(directory: Path, backup_id: str) -> dict | None:
    if not BACKUP_ID.match(backup_id or ""):
        return None
    path = directory / f"{backup_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def backup_contains(backup: dict | None, item: dict) -> bool:
    """The device is in the backup: its Hue resources, and its HA view when it had one."""
    if not backup:
        return False
    for b in backup["bridges"]:
        if b["entry_id"] == item["bridge"] and any(r.get("id") == item["hue_device_id"] for r in b["resources"]):
            return not item.get("ha") or (item.get("mac") or "") in backup["ha"]["devices"]
    return False


class BackupDownloadView(HomeAssistantView):
    """GET /api/hue2zha/backups/<id> → the backup file (admin only)."""

    url = "/api/hue2zha/backups/{backup_id}"
    name = "api:hue2zha:backup"
    requires_auth = True

    async def get(self, request: web.Request, backup_id: str) -> web.StreamResponse:
        if not request["hass_user"].is_admin:
            return web.Response(status=HTTPStatus.UNAUTHORIZED)
        hass: HomeAssistant = request.app[KEY_HASS]
        if not BACKUP_ID.match(backup_id):
            return web.Response(status=HTTPStatus.NOT_FOUND)
        path = backup_dir(hass) / f"{backup_id}.json"
        if not await hass.async_add_executor_job(path.exists):
            return web.Response(status=HTTPStatus.NOT_FOUND)
        return web.FileResponse(path, headers={
            "Content-Disposition": f'attachment; filename="{backup_id}.json"',
            "Content-Type": "application/json"})
