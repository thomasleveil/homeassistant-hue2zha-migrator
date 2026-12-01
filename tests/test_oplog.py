"""Operation log (JSON Lines in <config>/hue2zha/logs/) and the diagnostic report export."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import async_mock_service

from custom_components.hue2zha.backend import HABackend
from custom_components.hue2zha.diagnostics import pseudonymize
from custom_components.hue2zha.oplog import LoggedBackend, LoggingHueApi, OpLog, scrub
from custom_components.hue2zha.runner import DryRunBackend

from .conftest import FAKE_API_KEY, FAKE_HOST
from .test_dump import MAC_LAMP_SALON, home  # noqa: F401
from .test_panel_api import _cmd


def _read(directory: Path) -> list[dict]:
    lines = []
    for path in sorted(directory.glob("hue2zha.jsonl*"), reverse=True):
        lines += [json.loads(line) for line in path.read_text().splitlines()]
    return lines


# --- unit -----------------------------------------------------------------------------------------

def test_jsonl_entries_timed_and_errors(tmp_path: Path) -> None:
    log = OpLog(tmp_path, session="s1")
    log.start()
    try:
        log.log("hello", run_id="r1", device={"id": "e:1", "name": "Lamp"}, step="remove_from_hue", dry_run=True)
        with log.timed("work", step="x", input={"a": 1}) as out:
            out["output"] = {"ok": 1}
        with pytest.raises(ValueError), log.timed("boom", step="y"):
            raise ValueError("bad thing")
        log.flush()
    finally:
        log.stop()
    hello, work, boom = _read(tmp_path)
    assert hello["op"] == "hello" and hello["session"] == "s1" and hello["run_id"] == "r1"
    assert hello["ts"].endswith("+00:00") and "T" in hello["ts"]
    assert hello["device"]["name"] == "Lamp" and hello["dry_run"] is True and hello["step"] == "remove_from_hue"
    assert work["input"] == {"a": 1} and work["output"] == {"ok": 1} and work["ok"] is True
    assert isinstance(work["duration_ms"], (int, float))
    assert boom["ok"] is False and boom["level"] == "error"
    assert boom["error"] == "ValueError: bad thing" and "raise ValueError" in boom["traceback"]
    assert [e["seq"] for e in (hello, work, boom)] == [1, 2, 3]


def test_rotation_keeps_a_bounded_number_of_files(tmp_path: Path) -> None:
    log = OpLog(tmp_path, max_bytes=2000, backup_count=3)
    log.start()
    try:
        for i in range(200):
            log.log("fill", input={"i": i, "pad": "x" * 50})
        log.flush()
    finally:
        log.stop()
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["hue2zha.jsonl", "hue2zha.jsonl.1", "hue2zha.jsonl.2", "hue2zha.jsonl.3"]
    assert all(p.stat().st_size <= 2500 for p in tmp_path.iterdir())
    assert _read(tmp_path)[-1]["input"]["i"] == 199


def test_scrub_removes_secrets() -> None:
    data = {"api_key": "k", "headers": {"hue-application-key": "k2", "Authorization": "Bearer t"},
            "token": "t", "nested": [{"password": "p"}], "url": f"http://h/api/{FAKE_API_KEY}/lights", "ok": 1}
    out = json.dumps(scrub(data))
    assert "k2" not in out and "Bearer" not in out and FAKE_API_KEY not in out and '"p"' not in out
    assert scrub(data)["ok"] == 1


async def test_hue_api_calls_logged_without_key(tmp_path: Path) -> None:
    log = OpLog(tmp_path)
    log.start()
    api = MagicMock()
    api.request = AsyncMock(side_effect=[[{"id": "a"}, {"id": "b"}], RuntimeError("HTTP 403 forbidden")])
    wrapped = LoggingHueApi(api, log, bridge="Hue Salon")
    try:
        assert await wrapped.request("get", "clip/v2/resource/device") == [{"id": "a"}, {"id": "b"}]
        with pytest.raises(RuntimeError):
            await wrapped.request("delete", "clip/v2/resource/device/a", headers={"hue-application-key": FAKE_API_KEY})
        log.flush()
    finally:
        log.stop()
    get, delete = _read(tmp_path)
    assert get["op"] == "bridge_api" and get["method"] == "GET" and get["resource"] == "clip/v2/resource/device"
    assert get["bridge"] == "Hue Salon" and get["ok"] is True and get["output"] == {"items": 2}
    assert delete["method"] == "DELETE" and delete["ok"] is False and "403" in delete["error"]
    assert FAKE_API_KEY not in (tmp_path / "hue2zha.jsonl").read_text()


async def test_backend_calls_logged_with_run_device_and_mode(tmp_path: Path) -> None:
    log = OpLog(tmp_path)
    log.start()
    run = {"run_id": "run42", "dry_run": True}
    item = {"id": "e:1", "name": "Lamp", "room": "Salon", "mac": "00:17:88:01:00:00:00:99", "hue_device_id": "1", "bridge_title": "Hue",
            "steps": []}
    backend = LoggedBackend(DryRunBackend(), log, run)
    try:
        assert backend.dry_run is True
        await backend.remove_from_hue(item)
        await backend.permit_join(item)
        log.flush()
    finally:
        log.stop()
    remove, permit = _read(tmp_path)
    assert remove["op"] == "backend" and remove["step"] == "remove_from_hue" and remove["run_id"] == "run42"
    assert remove["dry_run"] is True and remove["device"]["name"] == "Lamp" and remove["device"]["room"] == "Salon"
    assert "would" in json.dumps(remove["output"]).lower() or remove["output"]
    assert permit["step"] == "permit_join" and "duration_ms" in permit


def test_pseudonymize_is_consistent_and_complete() -> None:
    mac, ieee16, uuid = "00:17:88:01:aa:00:00:01", "001788fffeaa0001", "4f1c1d2e-0000-4000-8000-0123456789ab"
    texts = {"a.json": json.dumps({"mac": mac, "id": f"01JABCDEFGHJKMNPQRSTVWXYZ0:{uuid}", "bridge": ieee16,
                                   "host": "192.168.1.20", "dev": "0123456789abcdef0123456789abcdef"}),
             "b.jsonl": f"{mac} {uuid} secret={FAKE_API_KEY}"}
    out = pseudonymize(texts, secrets=[FAKE_API_KEY])
    joined = "\n".join(out.values())
    for raw in (mac, ieee16, uuid, "192.168.1.20", "0123456789abcdef0123456789abcdef",
                "01JABCDEFGHJKMNPQRSTVWXYZ0", FAKE_API_KEY):
        assert raw not in joined, raw
    a = json.loads(out["a.json"])
    assert a["mac"].startswith("mac-") and a["mac"] in out["b.jsonl"]  # same token across files
    assert a["id"].split(":")[1] in out["b.jsonl"]


# --- integration ----------------------------------------------------------------------------------

async def _entries(hass: HomeAssistant, home: Path) -> list[dict]:  # noqa: F811
    await hass.async_block_till_done()
    await hass.async_add_executor_job(hass.data["hue2zha"].oplog.flush)
    return _read(home / "logs")


async def test_session_versions_ws_and_bridge_calls_logged(hass: HomeAssistant, home: Path,  # noqa: F811
                                                           fake_bridge, hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    assert (await _cmd(ws, "backup/create"))["success"]
    assert (await _cmd(ws, "plan/generate"))["success"]
    assert not (await _cmd(ws, "plan/room", room="Garage", included=True))["success"]
    entries = await _entries(hass, home)

    start = entries[0]
    assert start["op"] == "session_start"
    versions = start["versions"]
    assert versions["homeassistant"] and versions["integration"]
    assert {"python", "aiohue", "zha"} <= set(versions)

    ws_ops = [e for e in entries if e["op"] == "ws"]
    gen = next(e for e in ws_ops if e["command"] == "hue2zha/plan/generate")
    assert gen["ok"] is True and gen["duration_ms"] >= 0
    bad = next(e for e in ws_ops if e["command"] == "hue2zha/plan/room")
    assert bad["ok"] is False and bad["error_code"] == "plan_error" and bad["input"] == {"room": "Garage",
                                                                                         "included": True}
    gets = [e for e in entries if e["op"] == "bridge_api"]
    assert gets and all(e["method"] == "GET" for e in gets)
    assert any(e["resource"] == "clip/v2/resource" for e in gets)
    raw = "".join(p.read_text() for p in (home / "logs").iterdir())
    assert FAKE_API_KEY not in raw


async def test_dry_run_steps_logged_with_run_id(hass: HomeAssistant, home: Path, fake_bridge,  # noqa: F811
                                                hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    await _cmd(ws, "backup/create")
    await _cmd(ws, "plan/generate")
    await _cmd(ws, "plan/ack", low_battery=True)
    assert (await _cmd(ws, "run/start"))["success"]
    for _ in range(100):
        state = (await _cmd(ws, "state"))["result"]
        if state["run"]["status"] in ("done", "failed"):
            break
        if state["controls"]["gesture_done"]["enabled"]:  # simulated gesture: the user's "done" click
            await _cmd(ws, "run/gesture_done")
        if state["run"]["status"] in ("ready", "review"):
            await _cmd(ws, "run/migrate" if state["run"]["status"] == "ready" else "run/rules_later")
    assert state["run"]["status"] == "done"
    run_id = state["run"]["run_id"]
    entries = await _entries(hass, home)
    steps = [e for e in entries if e["op"] == "backend"]
    assert steps and all(e["run_id"] == run_id and e["dry_run"] is True for e in steps)
    assert {"backup_contains", "hue_device_present", "remove_from_hue", "permit_join", "wait_joined", "restore",
            "apply_settings", "verify"} <= {
        e["step"] for e in steps}
    runner = [e for e in entries if e["op"] == "run"]
    assert any(e["event"] == "start" for e in runner) and any(e["event"] == "done" for e in runner)
    assert any(e["event"] == "transition" and e.get("device") for e in runner)


async def test_unexpected_error_logged_with_traceback(hass: HomeAssistant, home: Path,  # noqa: F811
                                                      hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    with patch.object(hass.data["hue2zha"], "async_state", AsyncMock(side_effect=KeyError("oops"))):
        assert not (await _cmd(ws, "state"))["success"]
    err = next(e for e in await _entries(hass, home) if e["op"] == "ws" and e["ok"] is False)
    assert err["level"] == "error" and "KeyError" in err["error"] and "Traceback" in err["traceback"]


async def test_client_errors_logged(hass: HomeAssistant, home: Path, hass_ws_client) -> None:  # noqa: F811
    ws = await hass_ws_client(hass)
    msg = await _cmd(ws, "client/log", level="error", message="No answer after 180 s",
                     context={"command": "backup/create", "code": "timeout"})
    assert msg["success"]
    entry = next(e for e in await _entries(hass, home) if e["op"] == "client")
    assert entry["message"] == "No answer after 180 s" and entry["context"]["code"] == "timeout"


async def test_real_backend_logs_bridge_and_zha_calls(hass: HomeAssistant, home: Path) -> None:  # noqa: F811
    log = hass.data["hue2zha"].oplog
    api = MagicMock()
    api.request = AsyncMock(return_value=[{"id": "dev-1"}])
    backend = HABackend(hass, bridges={"e1": api}, backup=None, oplog=log)
    item = {"id": "e1:dev-1", "bridge": "e1", "hue_device_id": "dev-1", "mac": MAC_LAMP_SALON, "ha": {}}
    async_mock_service(hass, "zha", "permit")
    await backend.remove_from_hue(item)
    await backend.permit_join(item)
    entries = await _entries(hass, home)
    assert any(e["op"] == "bridge_api" and e["method"] == "DELETE" and e["resource"] == "clip/v2/resource/device/dev-1"
               for e in entries)
    assert any(e["op"] == "zha_api" and e["call"] == "zha.permit" and e["input"] == {"duration": 254}
               for e in entries)


async def test_diagnostic_report_zip(hass: HomeAssistant, home: Path, fake_bridge,  # noqa: F811
                                     hass_ws_client, hass_client, hass_client_no_auth) -> None:
    ws = await hass_ws_client(hass)
    await _cmd(ws, "backup/create")
    await _cmd(ws, "plan/generate")
    client = await hass_client()
    resp = await client.get("/api/hue2zha/diagnostics")
    assert resp.status == 200 and resp.headers["Content-Type"] == "application/zip"
    assert "attachment" in resp.headers["Content-Disposition"]
    zf = zipfile.ZipFile(io.BytesIO(await resp.read()))
    names = set(zf.namelist())
    assert {"README.txt", "versions.json", "state.json", "plan.json"} <= names
    assert any(n.startswith("logs/hue2zha.jsonl") for n in names)
    blob = "\n".join(zf.read(n).decode() for n in names)
    for secret in (FAKE_API_KEY, MAC_LAMP_SALON, FAKE_HOST):
        assert secret not in blob, secret
    plan = json.loads(zf.read("plan.json"))
    assert plan["order"] and all("mac-" in (it["mac"] or "mac-") for it in plan["items"].values())
    assert "Lampe chambre" in blob  # names are kept: they help the diagnosis

    raw = zipfile.ZipFile(io.BytesIO(await (await client.get("/api/hue2zha/diagnostics?pseudonymize=0")).read()))
    raw_blob = "\n".join(raw.read(n).decode() for n in raw.namelist())
    assert MAC_LAMP_SALON in raw_blob and FAKE_API_KEY not in raw_blob

    assert (await (await hass_client_no_auth()).get("/api/hue2zha/diagnostics")).status == 401
