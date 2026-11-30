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


def _state(plan: dict, run: dict | None = None) -> dict:
    run = run or new_run()
    return {"plan": plan, "run": run, "controls": controls(plan, run), "backups": [], "execution_order": execution_order(plan),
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
    out = {"default": _state(_plan()), "mixed": _state(mixed), "locked": _state(locked)}
    for name, (plan, run) in runs.items():
        out[name] = _state(plan, new_run() | run)
        out[name]["run"]["current"] = plan["order"][0] if run else None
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
    assert len(results) >= 24 and not failures, failures


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        return
