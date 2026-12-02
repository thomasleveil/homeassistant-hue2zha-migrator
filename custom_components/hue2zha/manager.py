"""Glue between Home Assistant and the pure plan/runner: storage, backups, subscribers."""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from . import plan as plan_mod
from .audit import audit_rules
from .backend import HABackend
from .backup import async_create_backup, backup_contains, backup_dir, import_backup, list_backups, load_backup
from .const import DOMAIN, EVENT_PROGRESS, STORAGE_KEY, STORAGE_VERSION
from .domain import IN_PROGRESS, MIGRATED, Plan, PlanItem, Run  # the two sets: still importable from here
from .errors import NoZhaError
from .ha import coordinator_area, environment, fetch_bridge, hue_bridges, require_hue_bridges, zigbee_devices
from .normalize import normalize, strip_secrets
from .oplog import LOG_DIR, LoggedBackend, OpLog
from .rules import context_from_backup, generate, hue_leftovers, owned_by
from .runner import STARTED, DryRunBackend, RunError, Runner, controls, new_run, progress


def _yes() -> dict:
    return {"enabled": True, "reason": None}


def _no(reason: str) -> dict:
    return {"enabled": False, "reason": reason}

_LOGGER = logging.getLogger(__name__)


class Hue2ZhaManager:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.plan: Plan | None = None
        # Simulation (dry-run): a copy of the plan. The real plan never gets simulated states.
        self.sim: Plan | None = None
        self.run: Run = new_run()
        # (backup id, content) of the last backup read: a backup file is never rewritten under its id
        self._backup_cache: tuple[str, dict] | None = None
        self.runner: Runner | None = None
        self._subscribers: set[Callable[[dict], None]] = set()
        self.oplog = OpLog(hass.config.path(DOMAIN, LOG_DIR))

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.plan = data.get("plan")
        self.sim = data.get("sim") if self.plan else None
        self.run = data.get("run") or new_run()
        if self.plan and "sim" not in data and self.run.get("dry_run") and self.run.get("status") != "idle":
            self._clear_legacy_simulation()
        self._make_runner()

    def _clear_legacy_simulation(self) -> None:
        """Up to 0.3 a simulation wrote its states into the real plan (a real run would then skip those
        devices as if migrated). Put them back: pending, or skipped when excluded."""
        cleared = {}
        for item_id, item in self.plan["items"].items():
            target = "skipped" if item["excluded"] else "pending"
            if item["state"] != target:
                cleared[item_id] = item["state"]
                item["state"], item["error"] = target, None
                item["history"] = [*item.get("history", []), {"state": target, "note": "simulation states cleared"}]
        self.run = new_run()
        self.oplog.log("legacy_simulation_cleared", detail={"items": cleared})
        _LOGGER.warning("hue2zha: states left by an old simulation cleared on %d device(s)", len(cleared))

    def _make_runner(self) -> None:
        target = self.sim if self.sim is not None else self.plan
        self.runner = Runner(target or {"order": [], "items": {}, "acks": {}}, self.run,  # type: ignore[arg-type]
                             self._async_backend, save=self._save, notify=self._notify,
                             oplog=self.oplog) if self.plan else None
        if self.runner:
            self.run = self.runner.run

    def _save(self) -> None:
        self.hass.async_create_task(self._store.async_save({"plan": self.plan, "sim": self.sim, "run": self.run}))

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
        """The plan's reference backup. Reads the file: in the executor only (see _async_backup)."""
        backup_id = self.plan.get("backup_id") if self.plan else None
        if not backup_id:
            return None
        cached = self._backup_cache
        if cached is not None and cached[0] == backup_id:
            return cached[1]
        backup = load_backup(backup_dir(self.hass), backup_id)
        self._backup_cache = (backup_id, backup) if backup is not None else None  # a missing file: read again
        return backup

    async def _async_backup(self) -> dict | None:
        """The plan's reference backup, read in the executor (or from the cache: no file read in the loop)."""
        cached = self._backup_cache
        if cached is not None and self.plan and cached[0] == self.plan.get("backup_id"):
            return cached[1]
        return await self.hass.async_add_executor_job(self._backup)

    async def _async_backend(self, dry_run: bool) -> LoggedBackend:
        backup = await self._async_backup()
        if dry_run:
            backend = DryRunBackend(backup_check=lambda item: backup_contains(backup, item),
                                    rules=lambda item, plan: self._dry_rules(backup, item, plan))
        else:
            backend = HABackend(self.hass, bridges={e.entry_id: b.api for e, b in hue_bridges(self.hass)},
                                backup=backup, oplog=self.oplog, run_id=self.run.get("run_id"))
        return LoggedBackend(backend, self.oplog, self.run)

    @staticmethod
    def _dry_rules(backup: dict | None, item: PlanItem, plan: Plan) -> list[dict]:
        """Simulation: the automations the real run would propose (entity ids from the backup)."""
        if not backup:
            return []
        migrated, remaining = plan_mod.split_migrated(plan, [item["id"]])
        resources = [r for b in backup["bridges"] if b["entry_id"] == item["bridge"] for r in b["resources"]]
        return owned_by(generate(resources, context_from_backup(backup, migrated)), item["hue_device_id"],
                        remaining=remaining)

    def _migrated(self) -> set[str]:
        return plan_mod.split_migrated(self.plan).migrated if self.plan else set()

    def _leftovers(self) -> dict | None:
        """Hue rooms/zones left empty and orphan scenes (real plan only), cached per backup and states."""
        migrated = self._migrated()
        if not migrated:
            return None
        key = (self.plan.get("backup_id"), frozenset(migrated))
        if getattr(self, "_leftovers_key", None) != key:
            backup = self._backup() or {"bridges": []}
            resources = [r for b in backup["bridges"] for r in b["resources"]]
            self._leftovers_cache, self._leftovers_key = hue_leftovers(resources, migrated), key
        return self._leftovers_cache

    # --- read -------------------------------------------------------------------------------------
    async def async_state(self) -> dict[str, Any]:
        backups = await self.hass.async_add_executor_job(list_backups, backup_dir(self.hass))
        return {"plan": self.plan, "run": self.run, "backups": backups, "environment": environment(self.hass),
                "rooms": plan_mod.room_summary(self.plan) if self.plan else [],
                "controls": self.controls(),
                "progress": progress(self.sim if self.sim is not None else self.plan, self.run) if self.plan else None,
                "leftovers": await self.hass.async_add_executor_job(self._leftovers) if self.plan else None,
                "simulation": {"items": {i: {"state": it["state"], "error": it["error"],
                                             "failed_step": it.get("failed_step"), "rules": it.get("rules")}
                                         for i, it in self.sim["items"].items()}} if self.sim else None,
                "requires_low_battery_ack": bool(self.plan) and plan_mod.requires_low_battery_ack(self.plan),
                "execution_order": plan_mod.execution_order(self.plan) if self.plan else [],
                "to_migrate": plan_mod.to_migrate(self.plan) if self.plan else []}

    # --- backup & plan ----------------------------------------------------------------------------
    async def async_backup(self) -> dict:
        """A new backup becomes the plan's reference only while nothing has left the bridge: one taken later
        no longer holds the devices already deleted, and their automations are generated from it."""
        meta = await async_create_backup(self.hass)
        self._backup_cache = None
        if self.plan and not self._started():
            self.plan["backup_id"] = meta["id"]
            self._save()
        return meta

    def _started(self) -> bool:
        """A real migration has begun: a device is in progress, migrated, or deleted from the bridge."""
        return bool(self.plan) and any(i["state"] in IN_PROGRESS | MIGRATED or i.get("removed_from_hue")
                                       for i in self.plan["items"].values())

    def _in_progress(self) -> bool:
        """A real run has devices between "backup done" and "restored" (or failed)."""
        return bool(self.plan) and any(i["state"] in IN_PROGRESS for i in self.plan["items"].values())

    def controls(self) -> dict | None:
        """Run controls (runner.controls) plus plan-level actions, each with the reason when refused."""
        if not self.plan:
            return None
        status = self.run["status"]
        target = self.sim if self.sim is not None else self.plan
        c = controls(target, self.run)
        if self.sim is not None and status != "running":
            # Starting again ends the simulation; the real plan decides whether a run can start.
            c["start"] = controls(self.plan, new_run())["start"] | {"note": "ends_simulation"}
        c["simulation"] = self.sim is not None
        c["generate"] = (_no("running") if status == "running" else
                         _no("plan_in_progress") if self._in_progress() else _yes())
        c["reset_plan"] = _no("running") if status == "running" else _yes()
        c["end_simulation"] = (_no("no_simulation") if self.sim is None else
                               _no("running") if status == "running" else _yes())
        return c

    def _check_editable(self) -> None:
        if self.run["status"] == "running":
            raise RunError("a device is being migrated: wait for it", self.run["status"])
        if self.sim is not None:  # editing the plan ends a (stopped) simulation: it no longer matches
            self._drop_simulation("plan edited")

    def _drop_simulation(self, why: str) -> None:
        self.sim = None
        self.run = new_run()
        self._make_runner()
        self.oplog.log("simulation_end", detail=why)

    async def async_generate(self, backup_id: str | None = None) -> dict:
        """Plan from the Hue bridges, or from a backup alone (bridge already emptied or gone)."""
        if self.run["status"] == "running":
            raise RunError("a device is being migrated: wait for it", "running")
        if self._in_progress():
            raise RunError("a real migration is in progress (devices started): finish it, or reset the plan "
                           "(nothing is undone on the devices)", "plan_in_progress")
        bridges = []
        ha_hue = zigbee_devices(self.hass, "hue", detailed=True)
        if backup_id:
            backup = await self._load_backup(backup_id)
            ha = {**((backup.get("ha") or {}).get("devices") or {}), **ha_hue}
            bridges = [{"entry_id": b["entry_id"], "title": b.get("title"), "norm": normalize(b["resources"]), "ha": ha}
                       for b in backup["bridges"]]
        else:
            for entry, bridge in require_hue_bridges(self.hass):
                resources, _ = await fetch_bridge(entry, bridge, self.oplog)
                bridges.append({"entry_id": entry.entry_id, "title": entry.title,
                                "norm": normalize(strip_secrets(resources)), "ha": ha_hue})
        reference = self.plan.get("backup_id") if self.plan and self._started() else None
        new = plan_mod.build_plan(bridges, coordinator_area=coordinator_area(self.hass),
                                  zha_macs=set(zigbee_devices(self.hass, "zha")))
        if backup_id:
            new["backup_id"], new["source"] = backup_id, "backup"
        else:
            backups = await self.hass.async_add_executor_job(list_backups, backup_dir(self.hass))
            # a new plan of a migration already begun keeps its reference backup (see async_backup)
            kept = reference if any(b["id"] == reference for b in backups) else None
            new["backup_id"], new["source"] = kept or (backups[0]["id"] if backups else None), "bridge"
        self.plan, self.sim, self.run = new, None, new_run()
        self._make_runner()
        self._save()
        _LOGGER.info("plan generated: %d device(s), %d to migrate", len(new["order"]),
                     len(plan_mod.execution_order(new)))
        return self.plan

    def _need_plan(self) -> Plan:
        if not self.plan or not self.runner:
            raise RunError("no plan, generate one first", "no_plan")
        return self.plan

    def edit(self, op: str, **kw: Any) -> Plan:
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
                         len(plan_mod.to_migrate(plan)))
        elif op == "ack":
            plan["acks"]["low_battery"] = bool(kw["low_battery"])
        elif op == "backup":
            if load_backup(backup_dir(self.hass), kw["backup_id"]) is None:
                raise RunError("unknown backup")
            plan["backup_id"] = kw["backup_id"]
        self._save()
        return plan

    # --- run --------------------------------------------------------------------------------------
    async def async_run(self, op: str, **kw: Any) -> Run:
        self._need_plan()
        r = self.runner
        if op == "start":
            if not await self.hass.async_add_executor_job(self._backup_exists):
                raise RunError("a backup is required before starting (selected backup missing)", "no_backup")
            dry_run = kw.get("dry_run", True)
            if not dry_run and not environment(self.hass)["zha"]["loaded"]:
                raise NoZhaError("ZHA is not set up or not loaded: a real migration is impossible")
            if self.run["status"] == "running":
                raise RunError("already running", "running")
            if self.sim is None and self.run["status"] in STARTED:
                raise RunError("a real run is in progress: resume it, or reset the plan", "run_active")
            if self.sim is not None:
                self.oplog.log("simulation_end", detail="new start")
            self.sim = copy.deepcopy(self.plan) if dry_run else None
            self.run = new_run()
            self._make_runner()
            r = self.runner
            await r.start(dry_run=dry_run, confirm=kw.get("confirm"))
            _LOGGER.info("run started: dry_run=%s", dry_run)
        elif op == "end_simulation":
            if self.sim is None:
                raise RunError("no simulation to end", "no_simulation")
            if self.run["status"] == "running":
                raise RunError("the simulation is running: wait for the current device", "running")
            self._drop_simulation("ended by user")
            self._save()
        elif op == "migrate":
            await r.migrate(confirm_remove=kw.get("confirm_remove", False), batch=kw.get("batch"),
                            step_by_step=kw.get("step_by_step", False))
        elif op == "batch_stop":
            r.stop_batch()
        elif op == "stop":
            r.stop()
        elif op == "gesture_done":
            r.gesture_done()
        elif op == "rules_apply":
            await r.apply_rules()
        elif op == "rules_later":
            await r.skip_rules()
        elif op == "skip":
            r.skip(kw["item_id"], confirm_deleted=kw.get("confirm_deleted", False))
        elif op == "retry":
            r.retry(kw["item_id"])
        return self.run

    # --- already migrated devices (real plan): settings again, automations ---------------------------
    async def _async_real_backend(self) -> HABackend:
        backup = await self._async_backup()
        if not backup:
            raise RunError("the backup of the plan is missing", "no_backup")
        return HABackend(self.hass, bridges={}, backup=backup, oplog=self.oplog, run_id=self.run.get("run_id"))

    @staticmethod
    def _settings_from_backup(backup: dict, item: PlanItem) -> dict:
        for b in backup["bridges"]:
            if b["entry_id"] == item["bridge"]:
                dev = next((d for d in normalize(b["resources"])["devices"] if d["id"] == item["hue_device_id"]), None)
                if dev:
                    return {"powerup": dev.get("powerup"), "motion_sensitivity": dev.get("motion_sensitivity")}
        return {}

    async def async_reapply_settings(self, item_id: str | None = None) -> dict:
        """Write the settings from the backup again on migrated devices (all of them, or one)."""
        self._need_plan()
        if self.run["status"] == "running":
            raise RunError("a device is being migrated: wait for it", "running")
        plan = self._need_plan()
        backend = await self._async_real_backend()
        out = {}
        for item in plan["items"].values():
            if item["state"] not in MIGRATED or (item_id and item["id"] != item_id):
                continue
            target = item | {"settings": item.get("settings") or self._settings_from_backup(backend.backup, item)}
            out[item["id"]] = await backend.apply_settings(target)
            item["settings_result"] = out[item["id"]]
        self.oplog.log("settings_reapplied", detail={"items": list(out)})
        self._save()
        return out

    async def _load_backup(self, backup_id: str) -> dict:
        backup = await self.hass.async_add_executor_job(load_backup, backup_dir(self.hass), backup_id)
        if backup is None:
            raise RunError(f"unknown backup {backup_id}", "unknown_backup")
        return backup

    async def async_import_backup(self, content: str, filename: str | None = None) -> dict:
        """An old backup file (hue2zha JSON) copied into the backups folder, to audit or plan from."""
        meta = await self.hass.async_add_executor_job(import_backup, backup_dir(self.hass), content, filename)
        self._backup_cache = None
        self.oplog.log("backup_imported", detail={"id": meta["id"], "filename": filename})
        return meta

    async def async_audit(self, backup_id: str) -> dict:
        """Backup vs Home Assistant now, the backup as the only source (no bridge read)."""
        backup = await self._load_backup(backup_id)
        audit = await HABackend(self.hass, bridges={}, backup=backup, oplog=self.oplog).audit_backup()
        self.oplog.log("audit", detail={"backup_id": backup_id, "summary": audit["summary"]})
        return audit | {"backup_id": backup_id, "created_at": backup["meta"].get("created_at")}

    async def async_audit_apply(self, backup_id: str, ids: list[str], modes: dict[str, str] | None = None) -> dict:
        """Create what is missing / update / adopt / replace, from the audit of a backup (idempotent)."""
        if self.run["status"] == "running":
            raise RunError("a device is being migrated: wait for it", "running")
        backup = await self._load_backup(backup_id)
        backend = HABackend(self.hass, bridges={}, backup=backup, oplog=self.oplog)
        props = [r for r in (await backend.audit_backup())["rules"] if r["id"] in ids]
        if not props:
            raise RunError("no automation to create", "no_rules")
        result = await backend.create_rules(props, modes)
        self.oplog.log("audit_applied", detail={"backup_id": backup_id, "modes": modes or {}, "result": result})
        return result

    async def async_rules(self) -> list[dict]:
        """Every automation to (re)create for the devices migrated so far (real plan), with its status
        and its audit against what exists in Home Assistant (already there, made by hand, different)."""
        self._need_plan()
        backend = await self._async_real_backend()
        migrated = self._migrated()
        if not migrated:
            return []
        ctx = backend.rules_context(migrated, self.plan)
        created = {i for it in self.plan["items"].values() if (it.get("rules") or {}).get("status") == "created"
                   for i in it["rules"]["ids"]}
        props = [p for b in backend.backup["bridges"] for p in generate(b["resources"], ctx)]
        rows = audit_rules(props, await backend.ha_snapshot())
        adopted = self.plan.get("adopted") or {}
        return [p | {"created": p["id"] in created or p["id"] in adopted, "adopted": adopted.get(p["id"]),
                     "audit": rows[p["id"]]} for p in props]

    async def async_batch_helpers(self) -> list[dict]:
        """The helpers the automations of the devices left to migrate will use (t478u): the panel creates
        the missing ones at the batch click, so that a batch applies its automations without a review.
        Their entity ids come from the Hue names only (not from ZHA): known before the devices join."""
        plan = self._need_plan()
        backup = await self._async_backup()
        if not backup:
            return []
        batch = plan_mod.to_migrate(plan)
        items = [plan["items"][i] for i in batch]
        migrated, remaining = plan_mod.split_migrated(plan, batch)  # the whole queue finishing: none remaining
        ctx = context_from_backup(backup, migrated)
        helpers: dict[str, dict] = {}
        for b in backup["bridges"]:
            props = generate(b["resources"], ctx)
            for it in items:
                if it["bridge"] != b["entry_id"]:
                    continue
                for p in owned_by(props, it["hue_device_id"], remaining=remaining):
                    if not p.get("disabled"):
                        for h in p.get("helpers") or []:
                            helpers.setdefault(h["entity_id"], h)
        return list(helpers.values())

    async def async_create_rules(self, ids: list[str], modes: dict[str, str] | None = None) -> dict:
        if self.run["status"] == "running":
            raise RunError("a device is being migrated: wait for it", "running")
        props = [p for p in await self.async_rules() if p["id"] in ids]
        if not props:
            raise RunError("no automation to create", "no_rules")
        result = await (await self._async_real_backend()).create_rules(props, modes)
        done = set(result.get("adopted") or {}) | {p["id"] for p in props if p["id"] not in (result.get("conflicts") or [])
                                                   and not p.get("disabled")}
        self.plan.setdefault("adopted", {}).update(result.get("adopted") or {})
        for item in self.plan["items"].values():
            mine = {p["id"] for p in props if item["hue_device_id"] in p["devices"]} & done
            if item["state"] in MIGRATED and mine:
                rules = item.setdefault("rules", {"status": "none", "ids": []})
                rules["ids"] = sorted(set(rules.get("ids", [])) | mine)
                rules["conflicts"] = [c for c in rules.get("conflicts") or [] if c not in mine]
                rules["status"] = "conflict" if rules["conflicts"] else "created"
        self.oplog.log("rules_created", detail={"ids": sorted(done), "modes": modes or {},
                                                "conflicts": result.get("conflicts") or []})
        self._save()
        return result

    def reset_plan(self, confirm: bool = False) -> None:
        """Forget the plan and the run (backups are kept). Nothing is undone on the devices."""
        if not self.plan:
            raise RunError("no plan", "no_plan")
        if self.run["status"] == "running":
            raise RunError("a device is being migrated: wait for it", "running")
        if not confirm:
            raise RunError("resetting the plan needs confirm=true", "confirm_required")
        states = {i: it["state"] for i, it in self.plan["items"].items()}
        self.oplog.log("plan_reset", detail={"states": states, "run_status": self.run["status"]})
        _LOGGER.warning("plan reset by user (run status %s)", self.run["status"])
        self.plan, self.sim, self.run, self.runner = None, None, new_run(), None
        self._save()

    def _backup_exists(self) -> bool:
        """In the executor: read again from the disk (the selected file may have been deleted since)."""
        self._backup_cache = None
        return bool(self.plan and self.plan.get("backup_id")) and self._backup() is not None

    async def async_shutdown(self) -> None:
        if self.runner:
            self.runner.halt()
        self.oplog.log("session_stop")
        await self.hass.async_add_executor_job(self.oplog.stop)
