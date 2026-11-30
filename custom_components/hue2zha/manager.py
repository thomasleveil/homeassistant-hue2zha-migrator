"""Glue between Home Assistant and the pure plan/runner: storage, backups, subscribers."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from . import plan as plan_mod
from .backend import HABackend
from .backup import async_create_backup, backup_contains, backup_dir, list_backups, load_backup
from .const import DOMAIN, EVENT_PROGRESS, STORAGE_KEY, STORAGE_VERSION
from .errors import NoZhaError
from .ha import coordinator_area, environment, fetch_bridge, hue_bridges, require_hue_bridges, zigbee_devices
from .normalize import normalize, strip_secrets
from .oplog import LOG_DIR, LoggedBackend, OpLog
from .runner import DryRunBackend, RunError, Runner, new_run

_LOGGER = logging.getLogger(__name__)


class Hue2ZhaManager:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.plan: dict | None = None
        self.run: dict = new_run()
        self.runner: Runner | None = None
        self._subscribers: set[Callable[[dict], None]] = set()
        self.oplog = OpLog(hass.config.path(DOMAIN, LOG_DIR))

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.plan = data.get("plan")
        self.run = data.get("run") or new_run()
        self._make_runner()

    def _make_runner(self) -> None:
        self.runner = Runner(self.plan or {"order": [], "items": {}, "acks": {}}, self.run,
                             self._backend, save=self._save, notify=self._notify,
                             oplog=self.oplog) if self.plan else None
        if self.runner:
            self.run = self.runner.run

    def _save(self) -> None:
        self.hass.async_create_task(self._store.async_save({"plan": self.plan, "run": self.run}))

    @callback
    def _notify(self, event: dict) -> None:
        item = event.get("item") or {}
        self.hass.bus.async_fire(EVENT_PROGRESS, {"status": event["run"]["status"], "item": item.get("id"),
                                                  "state": item.get("state")})
        for cb in list(self._subscribers):
            cb(event)

    @callback
    def subscribe(self, cb: Callable[[dict], None]) -> Callable[[], None]:
        self._subscribers.add(cb)
        return lambda: self._subscribers.discard(cb)

    def _backup(self) -> dict | None:
        if not self.plan or not self.plan.get("backup_id"):
            return None
        return load_backup(backup_dir(self.hass), self.plan["backup_id"])

    def _backend(self, dry_run: bool):
        backup = self._backup()
        if dry_run:
            backend = DryRunBackend(backup_check=lambda item: backup_contains(backup, item))
        else:
            backend = HABackend(self.hass, bridges={e.entry_id: b.api for e, b in hue_bridges(self.hass)},
                                backup=backup, oplog=self.oplog, run_id=self.run.get("run_id"))
        return LoggedBackend(backend, self.oplog, self.run)

    # --- read -------------------------------------------------------------------------------------
    async def async_state(self) -> dict[str, Any]:
        backups = await self.hass.async_add_executor_job(list_backups, backup_dir(self.hass))
        return {"plan": self.plan, "run": self.run, "backups": backups, "environment": environment(self.hass),
                "rooms": plan_mod.room_summary(self.plan) if self.plan else [],
                "requires_low_battery_ack": bool(self.plan) and plan_mod.requires_low_battery_ack(self.plan),
                "execution_order": plan_mod.execution_order(self.plan) if self.plan else []}

    # --- backup & plan ----------------------------------------------------------------------------
    async def async_backup(self) -> dict:
        meta = await async_create_backup(self.hass)
        if self.plan and not self._started():
            self.plan["backup_id"] = meta["id"]
            self._save()
        return meta

    def _started(self) -> bool:
        return bool(self.plan) and any(i["state"] not in plan_mod.EDITABLE for i in self.plan["items"].values())

    def _check_editable(self) -> None:
        if self.run["status"] in ("running", "waiting_user"):
            raise RunError("a run is in progress")

    async def async_generate(self) -> dict:
        self._check_editable()
        if self._started():
            raise RunError("the current plan has started devices; finish or reset it first")
        bridges = []
        ha_hue = zigbee_devices(self.hass, "hue", detailed=True)
        for entry, bridge in require_hue_bridges(self.hass):
            resources, _ = await fetch_bridge(entry, bridge, self.oplog)
            bridges.append({"entry_id": entry.entry_id, "title": entry.title,
                            "norm": normalize(strip_secrets(resources)), "ha": ha_hue})
        new = plan_mod.build_plan(bridges, coordinator_area=coordinator_area(self.hass),
                                  zha_macs=set(zigbee_devices(self.hass, "zha")))
        backups = await self.hass.async_add_executor_job(list_backups, backup_dir(self.hass))
        new["backup_id"] = backups[0]["id"] if backups else None
        self.plan, self.run = new, new_run()
        self._make_runner()
        self._save()
        _LOGGER.info("plan generated: %d device(s), %d to migrate", len(new["order"]),
                     len(plan_mod.execution_order(new)))
        return self.plan

    def _need_plan(self) -> dict:
        if not self.plan or not self.runner:
            raise RunError("no plan, generate one first")
        return self.plan

    def edit(self, op: str, **kw) -> dict:
        self._check_editable()
        plan = self._need_plan()
        if op == "move":
            plan_mod.move(plan, kw["item_id"], kw["delta"])
        elif op == "reorder":
            plan_mod.reorder(plan, kw["order"])
        elif op == "flags":
            plan_mod.set_flags(plan, kw["item_id"], excluded=kw.get("excluded"), keep_last=kw.get("keep_last"))
        elif op == "room":
            changed = plan_mod.set_room(plan, kw["room"], included=kw["included"])
            _LOGGER.info("room %r %s: %d device(s) changed", kw["room"],
                         "included" if kw["included"] else "excluded", len(changed))
        elif op == "only_room":
            changed = plan_mod.only_room(plan, kw["room"])
            _LOGGER.info("only room %r: %d device(s) changed, %d to migrate", kw["room"], len(changed),
                         len(plan_mod.execution_order(plan)))
        elif op == "ack":
            plan["acks"]["low_battery"] = bool(kw["low_battery"])
        elif op == "backup":
            if load_backup(backup_dir(self.hass), kw["backup_id"]) is None:
                raise RunError("unknown backup")
            plan["backup_id"] = kw["backup_id"]
        self._save()
        return plan

    # --- run --------------------------------------------------------------------------------------
    async def async_run(self, op: str, **kw) -> dict:
        self._need_plan()
        r = self.runner
        if op == "start":
            if not await self.hass.async_add_executor_job(self._backup_exists):
                raise RunError("a backup is required before starting (selected backup missing)")
            dry_run = kw.get("dry_run", True)
            if not dry_run and not environment(self.hass)["zha"]["loaded"]:
                raise NoZhaError("ZHA is not set up or not loaded: a real migration is impossible")
            await r.start(kw["mode"], dry_run=dry_run, confirm=kw.get("confirm"))
            _LOGGER.info("run started: mode=%s dry_run=%s", kw["mode"], dry_run)
        elif op == "next":
            await r.next()
        elif op == "pause":
            r.pause()
        elif op == "resume":
            await r.resume()
        elif op == "skip":
            r.skip(kw["item_id"])
        elif op == "retry":
            r.retry(kw["item_id"])
        return self.run

    def _backup_exists(self) -> bool:
        return bool(self.plan.get("backup_id")) and self._backup() is not None

    async def async_shutdown(self) -> None:
        if self.runner:
            self.runner.pause()
        self.oplog.log("session_stop")
        await self.hass.async_add_executor_job(self.oplog.stop)
