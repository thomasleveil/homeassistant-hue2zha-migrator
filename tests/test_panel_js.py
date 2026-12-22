"""Runs the panel in headless Chrome with a mocked `hass` (tests/frontend/harness.html).

Skipped when no Chrome/Chromium is found (set CHROME=/path/to/chrome to force one).
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from custom_components.hue2zha.audit import audit_rules
from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import (
    build_plan,
    execution_order,
    requires_low_battery_ack,
    room_summary,
    set_flags,
    to_migrate,
    transition,
)
from custom_components.hue2zha.runner import controls, new_run, progress

from .hue_factory import HueHome

ROOT = Path(__file__).parents[1]
CANDIDATES = [os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")]
CHROME = next((c for c in CANDIDATES if c and Path(c).exists()), None)


def _plan(low_battery: bool = False) -> dict:
    h = HueHome()
    h.light("Lamp A", "Salon")
    h.light("Lamp B", "Salon")
    h.dimmer("Dimmer", "Salon", battery=2 if low_battery else 80)
    h.light("Lamp C", "Chambre")
    h.tap("Tap", "Chambre")
    return build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])


YES, NO_SIM = {"enabled": True, "reason": None}, {"enabled": False, "reason": "no_simulation"}


def _state(plan: dict, run: dict | None = None, sim_states: dict | None = None, **extra_controls) -> dict:
    run = run or new_run()
    target = copy.deepcopy(plan)
    for i, st in (sim_states or {}).items():
        target["items"][i]["state"] = st
    ctl = controls(target, run) | {"simulation": False, "generate": YES, "reset_plan": YES, "end_simulation": NO_SIM}
    return {"plan": plan, "run": run, "controls": ctl | extra_controls, "simulation": None, "backups": [], "execution_order": execution_order(plan),
            "to_migrate": to_migrate(plan),
            "requires_low_battery_ack": requires_low_battery_ack(plan), "rooms": room_summary(plan),
            "progress": progress(target, run), "leftovers": None,
            "environment": {"hue": {"loaded": [{"entry_id": "e", "title": "Hue"}], "not_loaded": [], "api_v1": []},
                            "zha": {"loaded": True, "configured": True}, "problems": [],
                            "can_backup": True, "can_run": True}}


def _named(plan: dict, name: str) -> str:
    return next(i for i, it in plan["items"].items() if it["name"] == name)


def _at_dimmer(state: str) -> tuple[dict, str]:
    """Real plan where the lamps are done or skipped and the Dimmer (manual pairing) is at `state`."""
    plan = _plan()
    plan["backup_id"] = "b1"
    for name, st in (("Lamp A", "restored"), ("Lamp B", "skipped"), ("Lamp C", "restored")):
        plan["items"][_named(plan, name)]["state"] = st
    dim = _named(plan, "Dimmer")
    plan["items"][dim]["state"] = state
    plan["order"].remove(dim)
    plan["order"].insert(3, dim)
    return plan, dim


def _wait(stopped: bool | None = None) -> dict:
    start = datetime.now(UTC)
    wait = {"started_at": start.isoformat(), "timeout": 300, "deadline": (start + timedelta(seconds=120)).isoformat()}
    return wait | ({"stopped": stopped} if stopped is not None else {})


PROPOSAL = {"id": "hue2zha_b1", "behavior": "Smart button", "behavior_id": "b1", "source": None, "source_on_hue": False,
            "devices": [], "notes": ["dim_alternate_approx", "event_unsupported:weird"],
            "config": {"id": "hue2zha_b1", "alias": "Hue → ZHA: Smart button"},
            "scenes": [{"id": "hue2zha_s1", "name": "Salon Day"}],
            "helpers": [{"domain": "input_number", "name": "hue2zha dimmer cycle window", "entity_id": "input_number.hue2zha_dimmer_cycle_window",
                         "legacy_entity_id": "input_number.hue2zha_dimmer_fenetre_cycle",
                         "config": {"min": 1, "max": 60, "step": 1}, "value": 8},
                        {"domain": "input_boolean", "name": "hue2zha dimmer dimming up",
                         "entity_id": "input_boolean.hue2zha_dimmer_dimming_up",
                         "legacy_entity_id": "input_boolean.hue2zha_dimmer_variation_montante", "config": {}, "value": None}], "yaml": "alias: 'Hue → ZHA: Smart button'\nmode: queued\n"}


ISSUES = [{"code": "entity_ids_manual", "ids": ["light.lamp_a_2", "light.lamp_a_3"]},
          {"code": "entity_id_conflicts", "pairs": [{"from": "light.lamp_a_2", "to": "light.lamp_a"}]},
          {"code": "name_not_applied", "expected": "Lamp A"}, {"code": "area_not_applied", "expected": "Salon"},
          {"code": "settings_failed", "error": "ZigbeeException: timeout"},
          {"code": "settings_mismatch", "names": ["start_up_on_off", "start_up_color_temperature"]},
          {"code": "light_state_not_restored", "error": "state off"}, {"code": "rules_not_loaded", "ids": ["hue2zha_b1"]}]


def _audit_fixture(with_blueprint: bool = True) -> tuple[dict, dict]:
    """A backup audit: an automation made by hand on the remote (conflict), a scene with a lamp added by
    the user, a missing automation; a lamp in ZHA whose area and start-up colour differ.
    with_blueprint: a second automation, from a blueprint, fires on the same remote (Update is then refused:
    it would leave two automations, or rewrite the blueprint one)."""
    remote = {"id": "hue2zha_b1", "behavior": "Smart button", "devices": [], "notes": [], "yaml": "alias: x",
              "config": {"id": "hue2zha_b1", "alias": "Hue → ZHA: Smart button",
                         "triggers": [{"trigger": "device", "domain": "zha", "device_id": "zr", "type": "remote_button_short_press"}],
                         "actions": [{"action": "input_number.set_value", "target": {"entity_id": "input_number.hue2zha_salon_index_scene"}}]},
              "helpers": [{"domain": "input_number", "name": "hue2zha salon index scene", "entity_id": "input_number.hue2zha_salon_index_scene", "config": {}}],
              "scenes": [{"id": "hue2zha_salon_day", "name": "hue2zha – Salon Day", "entities": {"light.lamp_a": {"state": "on", "brightness": 200}}}]}
    motion = {"id": "hue2zha_m1", "behavior": "Motion", "devices": [], "notes": [], "yaml": "alias: y", "helpers": [], "scenes": [],
              "config": {"id": "hue2zha_m1", "alias": "Hue → ZHA: Motion", "triggers": [], "actions": []}}
    hand = {"id": "hue2zha_bouton_salon", "alias": "bouton salon (à la main)",
            "triggers": [{"trigger": "device", "domain": "zha", "device_id": "zr", "type": "remote_button_short_press"}],
            "actions": [{"action": "input_number.set_value", "target": {"entity_id": "input_number.hue2zha_bouton_salon_index_scene"}}]}
    blueprint = {"id": "hue2zha_variateur", "alias": "variateur (blueprint)", "use_blueprint": {"path": "x", "input": {"remote": "zr"}}}
    ha = {"automations": [hand, blueprint] if with_blueprint else [hand], "states": set(),
          "scenes": [{"id": "hue2zha_salon_day", "name": "hue2zha – Salon Day",
                      "entities": {"light.lamp_a": {"state": "on", "brightness": 200}, "light.corner": {"state": "on"}}}],
          "automation_entities": {"hue2zha_bouton_salon": "automation.bouton_salon", "hue2zha_variateur": "automation.variateur"}}
    rows = audit_rules([remote, motion], ha)
    rules = [remote | {"audit": rows["hue2zha_b1"]}, motion | {"audit": rows["hue2zha_m1"]}]
    devices = [
        {"id": "e:1", "hue_device_id": "1", "mac": "00:17:88:01:f0:00:00:01", "hue_name": "Lamp A", "room": "Salon", "category": "light",
         "icon": {"mdi": "mdi:lightbulb"}, "still_on_hue": False, "where": "zha", "status": "different",
         "name": {"backup": "Lamp A", "ha": "Lamp A", "status": "identical"}, "area": {"backup": "Salon", "ha": "Bureau", "status": "different"},
         "settings": [{"name": "start_up_on_off", "backup": "On", "ha": "On", "status": "identical", "entity_id": "select.a"},
                      {"name": "start_up_color_temperature", "backup": 366, "ha": 300, "status": "different", "entity_id": "number.a"}]},
        {"id": "e:2", "hue_device_id": "2", "mac": "00:17:88:01:f0:00:00:02", "hue_name": "Dimmer", "room": "Salon", "category": "remote",
         "icon": {"mdi": "mdi:remote"}, "still_on_hue": True, "where": "hue", "status": "identical",
         "name": {"backup": "Dimmer", "ha": "Dimmer", "status": "identical"}, "area": {"backup": "Salon", "ha": "Salon", "status": "identical"}, "settings": []}]
    audit = {"backup_id": "hue2zha_backup_20260101T000000Z", "created_at": "2026-01-01T00:00:00+00:00", "devices": devices, "rules": rules,
             "extra": {"automations": [], "scenes": ["hue2zha_old"]}, "migrated": ["1"],
             "summary": {"devices": {"different": 1, "identical": 1}, "rules": {"conflict": 1, "missing": 1}}}
    return audit, rows["hue2zha_b1"]


def _states() -> dict:
    """Panel states served to the harness."""
    mixed, locked = _plan(), _plan()
    set_flags(mixed, _named(mixed, "Lamp B"), excluded=True)
    transition(locked["items"][_named(locked, "Lamp C")], "backup_done")
    with_backup = _plan()
    with_backup["backup_id"] = "b1"
    out = {"default": _state(_plan()), "mixed": _state(mixed), "locked": _state(locked),
           "run_idle": _state(with_backup)}
    low = _plan(low_battery=True)
    low["backup_id"] = "b1"
    out["run_idle_low_battery"] = _state(low)
    nothing = _plan()
    nothing["backup_id"] = "b1"
    for i in nothing["order"]:
        set_flags(nothing, i, excluded=True)
    out["run_idle_nothing"] = _state(nothing)

    def run_state(plan, cur, **run):
        r = new_run() | run | {"current": cur}
        return _state(plan, r)

    sim = copy.deepcopy(with_backup)
    out["run_ready"] = run_state(sim, sim["order"][0], status="ready", dry_run=True)
    real = copy.deepcopy(with_backup)
    out["run_real_ready"] = run_state(real, real["order"][0], status="ready", dry_run=False)
    out["run_restart"] = run_state(copy.deepcopy(with_backup), with_backup["order"][0], status="ready", dry_run=False,
                                   paused_reason="restart")
    plan, dim = _at_dimmer("waiting_pairing")
    out["run_wait"] = run_state(plan, dim, status="running", dry_run=False, phase="wait_join", wait=_wait() | {"needs_gesture": True})
    out["run_wait"]["controls"]["generate"] = {"enabled": False, "reason": "plan_in_progress"}
    plan, dim = _at_dimmer("waiting_pairing")
    batch = _plan()
    batch["backup_id"] = "b1"
    first = batch["order"][0]
    transition(batch["items"][first], "backup_done")
    out["run_batch"] = run_state(batch, first, status="running", dry_run=False, phase="remove_from_hue",
                                 batch={"ids": batch["order"][:3], "total": 3, "stop": False, "mode": "all"})
    out["run_sim_wait"] = run_state(plan, dim, status="running", dry_run=True, phase="wait_join", wait=_wait() | {"needs_gesture": True})
    plan, dim = _at_dimmer("waiting_pairing")
    out["run_timeout"] = run_state(plan, dim, status="timeout", dry_run=False, wait=_wait(stopped=False))
    plan, dim = _at_dimmer("failed")
    plan["items"][dim] |= {"error": "RuntimeError: bridge said no", "failed_step": "remove_from_hue"}
    out["run_failed"] = run_state(plan, dim, status="failed", dry_run=False)
    plan, dim = _at_dimmer("restored")
    out["run_batch_recap"] = run_state(plan, None, status="done", dry_run=False, last_batch={
        "total": 3, "done": 3, "stopped": False, "step_by_step": False,
        "rules": {"created": [{"device": "Dimmer", "id": "hue2zha_b1", "alias": "Hue → ZHA: Dimmer scenes"}],
                  "adopted": [{"device": "Dimmer", "id": "hue2zha_b2", "alias": "Hue → ZHA: Dimmer off", "existing": "my_dimmer_off"}],
                  "left": [{"device": "Dimmer", "id": "hue2zha_b3", "alias": "Hue → ZHA: Dimmer dim", "reason": "conflict", "existing": "my_dimmer_dim"},
                           {"device": "Dimmer", "id": "hue2zha_b4", "alias": "Hue → ZHA: Dimmer hold", "reason": "helpers_missing"}]}})
    step = copy.deepcopy(with_backup)
    out["run_step_paused"] = run_state(step, step["order"][1], status="ready", dry_run=False,
                                       batch={"ids": step["order"][1:], "total": 3, "stop": False, "mode": "all", "step": True})
    plan, dim = _at_dimmer("configured")
    out["run_review"] = run_state(plan, dim, status="review", dry_run=False, review=[PROPOSAL | {"devices": [plan["items"][dim]["hue_device_id"]]}])
    # finished simulation: real plan untouched, simulated states apart, "end simulation" offered
    sim_plan = copy.deepcopy(with_backup)
    sim_states = {i: "restored" if not it["excluded"] else "skipped" for i, it in sim_plan["items"].items()}
    done = _state(sim_plan, new_run() | {"status": "done", "dry_run": True}, sim_states, simulation=True, end_simulation=YES)
    done["controls"]["start"] = {"enabled": True, "reason": None, "note": "ends_simulation"}
    done["simulation"] = {"items": {i: {"state": st, "error": None} for i, st in sim_states.items()}}
    out["sim_done"] = done
    # real plan with migrated devices, no run: settings again, automations, Hue leftovers
    migrated = copy.deepcopy(with_backup)
    migrated["items"][_named(migrated, "Lamp A")]["state"] = "restored"
    out["migrated"] = _state(migrated)
    out["migrated"]["leftovers"] = {"empty_groups": [{"type": "room", "name": "Salon"}],
                                    "orphan_scenes": [{"name": "Day", "group": "Salon"}],
                                    "behaviors": [{"name": "Quitter le domicile", "reason": "leaving_home_unsupported", "enabled": False}]}
    # backup audit, the bridge gone, no plan: a backup imported earlier
    audit, conflict = _audit_fixture()
    alone = _state(_plan())
    alone |= {"plan": None, "backups": [{"id": audit["backup_id"], "created_at": audit["created_at"], "size": 2048, "bridges": ["Hue"],
                                         "resources": 40, "ha_devices": 2, "imported": True}]}
    alone["environment"] |= {"hue": {"loaded": [], "not_loaded": [], "api_v1": []}, "can_backup": False}
    out["audit"], out["audit_result"] = alone, audit
    out["audit_result_single"] = _audit_fixture(with_blueprint=False)[0]
    plan, dim = _at_dimmer("configured")
    out["run_review_conflict"] = run_state(plan, dim, status="review", dry_run=False,
                                           review=[PROPOSAL | {"devices": [plan["items"][dim]["hue_device_id"]], "audit": conflict}])
    # UX review: a device deleted from Hue (skip needs a confirmation), an orphan, restore issues, a failure after the deletion
    skip_deleted = copy.deepcopy(out["run_timeout"])
    cur = skip_deleted["run"]["current"]
    skip_deleted["plan"]["items"][cur]["removed_from_hue"] = True
    skip_deleted["controls"]["items"][cur]["skip"] = {"enabled": True, "reason": None, "deleted": True}
    out["run_skip_deleted"] = skip_deleted
    plan, dim = _at_dimmer("waiting_pairing")
    plan["items"][_named(plan, "Lamp B")] |= {"removed_from_hue": True, "orphan": True}
    out["run_orphan"] = run_state(plan, dim, status="timeout", dry_run=False, wait=_wait(stopped=False))
    plan, dim = _at_dimmer("waiting_pairing")
    plan["items"][_named(plan, "Lamp A")]["issues"] = ISSUES
    out["run_issues"] = run_state(plan, dim, status="timeout", dry_run=False, wait=_wait(stopped=False))
    plan, dim = _at_dimmer("restored")
    lamp_a = _named(plan, "Lamp A")
    plan["items"][dim]["issues"] = ISSUES[:3]
    plan["items"][lamp_a]["issues"] = ISSUES[7:]
    out["run_batch_issues"] = run_state(plan, None, status="done", dry_run=False, last_batch={
        "total": 3, "done": 3, "stopped": False, "step_by_step": False, "rules": {"created": [], "adopted": [], "left": []},
        "issues": [{"device": "Dimmer", "id": dim, "issues": ISSUES[:3]}, {"device": "Lamp A", "id": lamp_a, "issues": ISSUES[7:]}]})
    plan, dim = _at_dimmer("failed")
    plan["items"][dim] |= {"error": "RuntimeError: ZHA gave up", "failed_step": "restore", "removed_from_hue": True}
    out["run_failed_removed"] = run_state(plan, dim, status="failed", dry_run=False)
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome/Chromium available")
def test_panel_in_headless_chrome(tmp_path, socket_enabled) -> None:
    site = tmp_path / "site"
    (site / "tests" / "frontend").mkdir(parents=True)
    shutil.copytree(ROOT / "custom_components" / "hue2zha" / "frontend", site / "frontend")
    shutil.copy(ROOT / "tests" / "frontend" / "harness.html", site / "tests" / "frontend" / "harness.html")
    (site / "tests" / "frontend" / "state.json").write_text(json.dumps(_states()))
    server = _Server(("127.0.0.1", 0), partial(_Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        out = subprocess.run(
            [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
             f"--user-data-dir={tmp_path / 'profile'}", "--virtual-time-budget=30000", "--dump-dom",
             f"http://127.0.0.1:{server.server_address[1]}/tests/frontend/harness.html"],
            capture_output=True, text=True, timeout=90, check=False).stdout
    finally:
        server.shutdown()
    match = re.search(r'<pre id="result">(.*?)</pre>', out, re.DOTALL)
    assert match, out[-2000:]
    assert match.group(1) != "pending", "the harness did not finish within Chrome's virtual time budget"
    results = json.loads(match.group(1).replace("&quot;", '"'))
    failures = {k: v for k, v in results.items() if v != "ok"}
    assert len(results) >= 71 and not failures, failures


class _Server(ThreadingHTTPServer):
    """Chrome fetches the panel's modules (about 25 files) over as many connections at once. With socketserver's
    default backlog of 5, some were refused now and then, the panel's import failed and the harness never ran
    (4 runs out of 30 on a quiet machine, none with this backlog)."""

    request_queue_size = 128


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        return
