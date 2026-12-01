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

from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import (
    build_plan,
    execution_order,
    requires_low_battery_ack,
    room_summary,
    set_flags,
    transition,
)
from custom_components.hue2zha.runner import controls, new_run, progress

from .hue_factory import HueHome

ROOT = Path(__file__).parents[1]
CANDIDATES = [os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")]
CHROME = next((c for c in CANDIDATES if c and Path(c).exists()), None)


def _plan() -> dict:
    h = HueHome()
    h.light("Lamp A", "Salon")
    h.light("Lamp B", "Salon")
    h.dimmer("Dimmer", "Salon")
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
            "helpers": [{"domain": "input_number", "name": "hue2zha dimmer fenetre cycle", "entity_id": "input_number.hue2zha_dimmer_fenetre_cycle",
                         "config": {"min": 1, "max": 60, "step": 1}, "value": 8},
                        {"domain": "input_boolean", "name": "hue2zha dimmer variation montante",
                         "entity_id": "input_boolean.hue2zha_dimmer_variation_montante", "config": {}, "value": None}], "yaml": "alias: 'Hue → ZHA: Smart button'\nmode: queued\n"}


def _states() -> dict:
    """Panel states served to the harness."""
    mixed, locked = _plan(), _plan()
    set_flags(mixed, _named(mixed, "Lamp B"), excluded=True)
    transition(locked["items"][_named(locked, "Lamp C")], "backup_done")
    with_backup = _plan()
    with_backup["backup_id"] = "b1"
    out = {"default": _state(_plan()), "mixed": _state(mixed), "locked": _state(locked),
           "run_idle": _state(with_backup)}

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
    out["run_sim_wait"] = run_state(plan, dim, status="running", dry_run=True, phase="wait_join", wait=_wait() | {"needs_gesture": True})
    plan, dim = _at_dimmer("waiting_pairing")
    out["run_timeout"] = run_state(plan, dim, status="timeout", dry_run=False, wait=_wait(stopped=False))
    plan, dim = _at_dimmer("failed")
    plan["items"][dim] |= {"error": "RuntimeError: bridge said no", "failed_step": "remove_from_hue"}
    out["run_failed"] = run_state(plan, dim, status="failed", dry_run=False)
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
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome/Chromium available")
def test_panel_in_headless_chrome(tmp_path, socket_enabled) -> None:
    site = tmp_path / "site"
    (site / "tests" / "frontend").mkdir(parents=True)
    shutil.copytree(ROOT / "custom_components" / "hue2zha" / "frontend", site / "frontend")
    shutil.copy(ROOT / "tests" / "frontend" / "harness.html", site / "tests" / "frontend" / "harness.html")
    (site / "tests" / "frontend" / "state.json").write_text(json.dumps(_states()))
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        out = subprocess.run(
            [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
             f"--user-data-dir={tmp_path / 'profile'}", "--virtual-time-budget=10000", "--dump-dom",
             f"http://127.0.0.1:{server.server_address[1]}/tests/frontend/harness.html"],
            capture_output=True, text=True, timeout=90, check=False).stdout
    finally:
        server.shutdown()
    match = re.search(r'<pre id="result">(.*?)</pre>', out, re.DOTALL)
    assert match, out[-2000:]
    results = json.loads(match.group(1).replace("&quot;", '"'))
    failures = {k: v for k, v in results.items() if v != "ok"}
    assert len(results) >= 44 and not failures, failures


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        return
