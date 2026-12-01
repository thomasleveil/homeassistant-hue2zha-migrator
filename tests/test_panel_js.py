"""Runs the panel in headless Chrome with a mocked `hass` (tests/frontend/harness.html).

Skipped when no Chrome/Chromium is found (set CHROME=/path/to/chrome to force one).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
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
from custom_components.hue2zha.runner import controls, new_run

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


def _state(plan: dict, run: dict | None = None, **extra_controls) -> dict:
    run = run or new_run()
    ctl = controls(plan, run) | {"simulation": False, "generate": YES, "reset_plan": YES, "end_simulation": NO_SIM}
    return {"plan": plan, "run": run, "controls": ctl | extra_controls, "simulation": None, "backups": [], "execution_order": execution_order(plan),
            "requires_low_battery_ack": requires_low_battery_ack(plan), "rooms": room_summary(plan),
            "environment": {"hue": {"loaded": [{"entry_id": "e", "title": "Hue"}], "not_loaded": [], "api_v1": []},
                            "zha": {"loaded": True, "configured": True}, "problems": [],
                            "can_backup": True, "can_run": True}}


def _states() -> dict:
    """Panel states served to the harness: default, one room mixed, one room locked (device started)."""
    mixed, locked = _plan(), _plan()
    set_flags(mixed, next(i for i, it in mixed["items"].items() if it["name"] == "Lamp B"), excluded=True)
    transition(next(it for it in locked["items"].values() if it["name"] == "Lamp C"), "backup_done")
    failed = _plan()
    transition(failed["items"][failed["order"][0]], "failed", error="RuntimeError: bridge said no")
    with_backup = _plan()
    with_backup["backup_id"] = "b1"
    runs = {
        "run_idle": (with_backup, {}),
        "run_running": (_plan(), {"status": "running", "mode": "auto"}),
        "run_step_ready": (_plan(), {"status": "step_ready", "mode": "step"}),
        "run_paused_restart": (_plan(), {"status": "paused", "mode": "auto", "paused_reason": "restart"}),
        "run_waiting": (_plan(), {"status": "waiting_user", "mode": "auto"}),
        "run_failed": (failed, {"status": "failed", "mode": "auto"}),
    }
    real = _plan()
    real["backup_id"] = "b1"
    transition(real["items"][real["order"][0]], "backup_done")
    runs["run_real_backup_done"] = (real, {"status": "step_ready", "mode": "step", "dry_run": False})
    waiting = _plan()
    for st in ("backup_done", "removing_from_hue", "waiting_pairing"):
        transition(waiting["items"][waiting["order"][0]], st)
    runs["run_real_waiting"] = (waiting, {"status": "waiting_user", "mode": "auto", "dry_run": False})
    out = {"default": _state(_plan()), "mixed": _state(mixed), "locked": _state(locked)}
    for name, (plan, run) in runs.items():
        out[name] = _state(plan, new_run() | run)
        out[name]["run"]["current"] = plan["order"][0] if run else None
    # real run in progress: regenerate refused, reset offered
    out["run_real_waiting"]["controls"]["generate"] = {"enabled": False, "reason": "plan_in_progress"}
    # finished simulation: real plan untouched, simulated states apart, "end simulation" offered
    sim_plan = _plan()
    sim_plan["backup_id"] = "b1"
    done = _state(sim_plan, new_run() | {"status": "done", "mode": "auto", "dry_run": True},
                  simulation=True, end_simulation=YES)
    done["controls"]["start"] = {"enabled": True, "reason": None, "note": "ends_simulation"}
    done["simulation"] = {"items": {i: {"state": "restored" if not it["excluded"] else "skipped", "error": None}
                                    for i, it in sim_plan["items"].items()}}
    out["sim_done"] = done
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
    assert len(results) >= 36 and not failures, failures


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        return
