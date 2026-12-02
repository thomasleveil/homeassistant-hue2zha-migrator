"""Characterization: which devices count as migrated, which are still to come, at the three places that
generate automations (simulation, real run, batch helpers). Written on the code before the split was
shared; each call site must keep its exact result."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant

from custom_components.hue2zha import manager as manager_mod
from custom_components.hue2zha.backend import HABackend
from custom_components.hue2zha.backup import backup_dir
from custom_components.hue2zha.manager import Hue2ZhaManager

BACKUP_ID = "hue2zha_backup_20260101T000000Z"
BACKUP = {"meta": {"format": "hue2zha-backup/1", "created_at": "2026-01-01T00:00:00+00:00"},
          "bridges": [{"entry_id": "b1", "title": "Bridge", "resources": []}],
          "ha": {"devices": {}, "areas": []}}

# (id suffix, state, excluded, keep_last, extra keys)
ROWS = [
    ("pending", "pending", False, False, {}),
    ("last", "pending", False, True, {}),
    ("skipped", "skipped", False, False, {}),
    ("excluded", "skipped", True, False, {}),
    ("backup_done", "backup_done", False, False, {}),
    ("waiting", "waiting_pairing", False, False, {"removed_from_hue": True}),
    ("failed", "failed", False, False, {"failed_step": "restore"}),
    ("configured", "configured", False, False, {"removed_from_hue": True, "join_proof": "detected"}),
    ("restored", "restored", False, False, {"removed_from_hue": True, "join_proof": "detected"}),
    ("orphan", "skipped", False, False, {"removed_from_hue": True, "orphan": True}),
    ("excluded_restored", "restored", True, False, {}),
]


def _plan() -> dict:
    items = {}
    for name, state, excluded, keep_last, extra in ROWS:
        items[f"b1:{name}"] = {"id": f"b1:{name}", "bridge": "b1", "hue_device_id": f"h-{name}", "name": name,
                               "state": state, "excluded": excluded, "keep_last": keep_last, "error": None,
                               "history": [], "warnings": [], "room": None, "mac": None, "ha": None} | extra
    return {"version": 1, "created_at": "2026-01-01T00:00:00+00:00", "backup_id": BACKUP_ID,
            "acks": {"low_battery": True}, "room_order": [None], "order": list(items), "items": items}


def _h(*names: str) -> set[str]:
    return {f"h-{n}" for n in names}


class _Capture:
    """Records the migrated set given to the rules context and the remaining set given to owned_by."""

    def __init__(self) -> None:
        self.migrated: set[str] | None = None
        self.remaining: set[str] | None = None

    def context(self, _backup, migrated):
        self.migrated = set(migrated)
        return {}

    def owned_by(self, _props, _device, *, remaining):
        self.remaining = set(remaining)
        return []


def _dry_rules(item_id: str) -> _Capture:
    cap, plan = _Capture(), _plan()
    with (patch.object(manager_mod, "context_from_backup", cap.context),
          patch.object(manager_mod, "owned_by", cap.owned_by),
          patch.object(manager_mod, "generate", lambda *_: [])):
        Hue2ZhaManager._dry_rules(BACKUP, plan["items"][item_id], plan)
    return cap


def test_simulation_rules_of_the_configured_device() -> None:
    cap = _dry_rules("b1:configured")
    assert cap.migrated == _h("configured", "restored", "excluded_restored")
    assert cap.remaining == _h("pending", "last", "backup_done", "waiting", "failed")


def test_simulation_rules_of_a_pending_device() -> None:
    """A device other than the current one in "configured" counts both as migrated and as remaining."""
    cap = _dry_rules("b1:pending")
    assert cap.migrated == _h("pending", "configured", "restored", "excluded_restored")
    assert cap.remaining == _h("last", "backup_done", "waiting", "failed", "configured")


async def test_real_run_rules_for(hass: HomeAssistant) -> None:
    cap, plan = _Capture(), _plan()
    backend = HABackend(hass, bridges={}, backup=BACKUP)
    with (patch.object(HABackend, "rules_context", lambda _self, migrated, _plan: cap.context(None, migrated)),
          patch.object(HABackend, "ha_snapshot", AsyncMock(return_value={})),
          patch("custom_components.hue2zha.rules.owned_by", cap.owned_by),
          patch("custom_components.hue2zha.rules.generate", lambda *_: [])):
        assert await backend.rules_for(plan["items"]["b1:configured"], plan) == []
    assert cap.migrated == _h("configured", "restored", "excluded_restored")
    assert cap.remaining == _h("pending", "last", "backup_done", "waiting", "failed")


async def test_batch_helpers(hass: HomeAssistant, tmp_path: Path) -> None:
    """The whole queue is about to finish: everything left counts as migrated, nothing as remaining."""
    hass.config.config_dir = str(tmp_path)
    directory = backup_dir(hass)
    directory.mkdir(parents=True)
    (directory / f"{BACKUP_ID}.json").write_text(json.dumps(BACKUP), encoding="utf-8")
    mgr = Hue2ZhaManager(hass)
    mgr.plan = _plan()
    mgr._make_runner()
    cap = _Capture()
    with (patch.object(manager_mod, "context_from_backup", cap.context),
          patch.object(manager_mod, "owned_by", cap.owned_by),
          patch.object(manager_mod, "generate", lambda *_: [])):
        assert await mgr.async_batch_helpers() == []
    assert cap.migrated == _h("pending", "last", "backup_done", "waiting", "failed", "configured", "restored",
                              "excluded_restored")
    assert cap.remaining == set()
