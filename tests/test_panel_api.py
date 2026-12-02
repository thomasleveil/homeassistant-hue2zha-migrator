"""Backup, plan and run through the panel's WebSocket/HTTP API, in a test Home Assistant (mocks only)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import async_mock_service

from custom_components.hue2zha.backend import HABackend
from custom_components.hue2zha.const import DOMAIN
from custom_components.hue2zha.runner import DryRunBackend

from .conftest import FAKE_API_KEY
from .test_dump import MAC_LAMP_SALON, home  # noqa: F401


async def _cmd(ws, type_: str, events: list | None = None, **data) -> dict:
    """Send a command and return its result; subscription events received meanwhile go to `events`."""
    await ws.send_json_auto_id({"type": f"hue2zha/{type_}", **data})
    while True:
        msg = await ws.receive_json()
        if msg["type"] == "result":
            return msg
        if events is not None:
            events.append(msg["event"])


def _by_name(plan: dict) -> dict:
    return {i["name"]: i for i in plan["items"].values()}


async def test_backup_create_list_and_download(hass: HomeAssistant, home: Path, fake_bridge,  # noqa: F811
                                               hass_ws_client, hass_client) -> None:
    ws = await hass_ws_client(hass)
    msg = await _cmd(ws, "backup/create")
    assert msg["success"], msg
    meta = msg["result"]
    path = home / "backups" / f"{meta['id']}.json"
    raw = path.read_text()
    assert FAKE_API_KEY not in raw
    backup = json.loads(raw)
    assert backup["meta"]["format"] == "hue2zha-backup/1"
    assert len(backup["bridges"]) == 1
    assert len(backup["bridges"][0]["resources"]) == len(fake_bridge.resources)
    lamp = backup["ha"]["devices"][MAC_LAMP_SALON]
    assert lamp["name"] == "Plafond salon" and lamp["entity_ids"]
    assert {c[0] for c in fake_bridge.calls} == {"get"}

    state = (await _cmd(ws, "state"))["result"]
    assert [b["id"] for b in state["backups"]] == [meta["id"]]

    client = await hass_client()
    resp = await client.get(f"/api/hue2zha/backups/{meta['id']}")
    assert resp.status == 200
    assert "attachment" in resp.headers["Content-Disposition"]
    assert json.loads(await resp.text()) == backup
    assert (await client.get("/api/hue2zha/backups/..%2Fsecrets")).status in (400, 404)  # HA filter or ours
    assert (await client.get("/api/hue2zha/backups/secrets")).status == 404
    assert (await client.get("/api/hue2zha/backups/hue2zha_backup_20000101T000000Z")).status == 404


async def test_plan_edit_and_auto_dry_run(hass: HomeAssistant, home: Path, fake_bridge,  # noqa: F811
                                          hass_ws_client, hass_storage) -> None:
    ws = await hass_ws_client(hass)
    plan = (await _cmd(ws, "plan/generate"))["result"]["plan"]
    items = _by_name(plan)
    assert plan["backup_id"] is None
    assert items["Plafond salon"]["exclusion_reason"] == "already_in_zha"
    assert items["Tap chambre"]["exclusion_reason"] == "green_power_unsupported"
    assert items["Lampe chambre"]["ha"]["entity_ids"]

    msg = await _cmd(ws, "run/start")
    assert not msg["success"] and "backup" in msg["error"]["message"]

    backup_id = (await _cmd(ws, "backup/create"))["result"]["id"]
    plan = (await _cmd(ws, "plan/generate"))["result"]["plan"]
    assert plan["backup_id"] == backup_id
    first, second = plan["order"][0], plan["order"][1]
    plan = (await _cmd(ws, "plan/move", item_id=second, delta=-1))["result"]["plan"]
    assert plan["order"][:2] == [second, first]
    plan = (await _cmd(ws, "plan/flags", item_id=first, keep_last=True))["result"]["plan"]
    assert plan["items"][first]["keep_last"] is True

    msg = await _cmd(ws, "run/start")
    assert not msg["success"] and "low_battery" in msg["error"]["message"]
    msg = await _cmd(ws, "run/start", dry_run=False)
    assert not msg["success"]
    assert (await _cmd(ws, "plan/ack", low_battery=True))["success"]

    sub = await _cmd(ws, "subscribe")
    assert sub["success"]
    events: list[dict] = []
    assert (await _cmd(ws, "run/start", events))["success"]
    for _ in range(40):  # outer loop: one "Migrate" per device; inner steps chained automatically
        state = (await _cmd(ws, "state"))["result"]
        status = state["run"]["status"]
        if status == "done":
            break
        if state["controls"]["gesture_done"]["enabled"]:  # simulated gesture of a battery device: "done"
            await _cmd(ws, "run/gesture_done")
        if status in ("ready", "review"):
            await _cmd(ws, "run/migrate" if status == "ready" else "run/rules_later", events)
        await hass.async_block_till_done()
    assert (await _cmd(ws, "state"))["result"]["run"]["status"] == "done"
    assert any(e["run"]["status"] == "running" for e in events)
    await hass.async_block_till_done()
    state = (await _cmd(ws, "state"))["result"]
    sim = state["simulation"]["items"]  # a simulation never changes the real plan
    assert all(i["state"] in ("pending", "skipped") for i in state["plan"]["items"].values())
    states = {i["name"]: sim[i["id"]]["state"] for i in state["plan"]["items"].values()}
    assert states["Lampe chambre"] == "restored" and states["Plafond salon"] == "skipped"
    assert any(e["event"] == "would" for e in state["run"]["log"])
    assert {c[0] for c in fake_bridge.calls} == {"get"}  # dry-run: nothing written on the bridge
    assert hass_storage["hue2zha"]["data"]["run"]["status"] == "done"


async def test_restart_keeps_plan_and_waits_for_the_user(hass: HomeAssistant, hass_storage, setup_hue,
                                             hass_ws_client, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    hass_storage["hue2zha"] = {"version": 1, "minor_version": 1, "key": "hue2zha", "data": {
        "plan": {"version": 1, "order": [], "items": {}, "acks": {}, "backup_id": "x", "room_order": []},
        "run": {"status": "running", "mode": "auto", "dry_run": False, "current": None, "log": []}}}
    await setup_hue()
    assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    ws = await hass_ws_client(hass)
    state = (await _cmd(ws, "state"))["result"]
    assert state["run"]["status"] == "ready" and state["run"]["paused_reason"] == "restart"
    assert state["plan"]["backup_id"] == "x"


async def test_real_backend_against_mocks(hass: HomeAssistant, home: Path) -> None:  # noqa: F811
    api = MagicMock()
    api.request = AsyncMock(return_value=[{"id": "dev-1", "type": "device"}])
    backend = HABackend(hass, bridges={"e1": api}, backup=None)
    item = {"id": "e1:dev-1", "bridge": "e1", "hue_device_id": "dev-1", "mac": MAC_LAMP_SALON,
            "ha": {"name": "Ceiling", "area": "Salon", "entity_ids": ["light.ceiling_from_hue"]}}

    assert await backend.hue_device_present(item) is True
    await backend.remove_from_hue(item)
    api.request.assert_awaited_with("delete", "clip/v2/resource/device/dev-1")

    calls = async_mock_service(hass, "zha", "permit")  # replaces the real ZHA action
    await backend.permit_join(item)
    assert [c.data for c in calls] == [{"duration": 254}]

    backend.settle = 0
    assert await backend.wait_joined(item, 1) is True
    ar.async_get(hass).async_get_or_create("Salon")
    result = await backend.restore(item)
    zha_entry = hass.config_entries.async_entries("zha")[0]
    zha_dev = next(d for d in dr.async_entries_for_config_entry(dr.async_get(hass), zha_entry.entry_id)
                   if (dr.CONNECTION_ZIGBEE, MAC_LAMP_SALON) in d.connections)
    assert zha_dev.name_by_user == "Ceiling"
    assert ar.async_get(hass).async_get_area(zha_dev.area_id).name == "Salon"
    assert er.async_get(hass).async_get("light.ceiling_from_hue").device_id == zha_dev.id
    assert result["renamed"][0] == {"from": result["renamed"][0]["from"], "to": "light.ceiling_from_hue"}
    # the other ZHA entities are named after the device, not the model
    assert {r["to"] for r in result["renamed"][1:]} >= {"sensor.ceiling_rssi"}
    assert not any("signify" in e.entity_id for e in er.async_entries_for_device(er.async_get(hass), zha_dev.id, True))


async def test_panel_registered_and_served(hass: HomeAssistant, hass_client, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    hass.config.components.add("frontend")
    with patch("homeassistant.components.panel_custom.async_register_panel", AsyncMock()) as register:
        assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    kwargs = register.await_args.kwargs
    assert kwargs["frontend_url_path"] == "hue2zha" and kwargs["require_admin"] is True
    client = await hass_client()
    resp = await client.get(kwargs["module_url"])
    assert resp.status == 200 and "hue2zha-panel" in await resp.text()


async def test_config_flow_single_instance(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    result = await hass.config_entries.flow.async_init("hue2zha", context={"source": "user"})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    again = await hass.config_entries.flow.async_init("hue2zha", context={"source": "user"})
    assert again["type"] == "abort" and again["reason"] == "single_instance_allowed"


async def test_reuse_an_old_backup_import_audit_and_plan_without_the_bridge(
        hass: HomeAssistant, home: Path, fake_bridge, hass_ws_client) -> None:  # noqa: F811
    ws = await hass_ws_client(hass)
    meta = (await _cmd(ws, "backup/create"))["result"]
    raw = (home / "backups" / f"{meta['id']}.json").read_text()
    bad = await _cmd(ws, "backup/import", content='{"bridges": "nope"}')
    assert not bad["success"] and bad["error"]["code"] == "invalid_backup"
    imported = await _cmd(ws, "backup/import", content=raw.replace(FAKE_API_KEY, ""), filename="old.json")
    assert imported["success"], imported
    new_id = imported["result"]["id"]
    assert new_id != meta["id"] and imported["result"]["imported"] is True
    state = (await _cmd(ws, "state"))["result"]
    assert new_id in [b["id"] for b in state["backups"]]
    with patch("custom_components.hue2zha.manager.fetch_bridge", AsyncMock(side_effect=AssertionError("bridge read"))):
        audit = await _cmd(ws, "audit/run", backup_id=new_id)
        assert audit["success"], audit
        rows = {d["mac"]: d for d in audit["result"]["devices"]}
        assert rows[MAC_LAMP_SALON]["where"] == "zha"
        assert audit["result"]["backup_id"] == new_id and "rules" in audit["result"] and "extra" in audit["result"]
        plan = await _cmd(ws, "plan/generate", backup_id=new_id)
        assert plan["success"], plan
        assert plan["result"]["plan"]["backup_id"] == new_id and plan["result"]["plan"]["source"] == "backup"
        assert _by_name(plan["result"]["plan"])  # the devices of the backup, the bridge never read
    unknown = await _cmd(ws, "audit/run", backup_id="hue2zha_backup_20000101T000000Z")
    assert not unknown["success"] and unknown["error"]["code"] == "unknown_backup"


async def test_batch_commands_through_the_websocket(
        hass: HomeAssistant, home: Path, fake_bridge, hass_ws_client, monkeypatch) -> None:  # noqa: F811
    joined = asyncio.Event()

    async def wait_joined(self, item: dict, timeout: float) -> bool:
        """The simulated join waits for the test: with no delay (conftest) the whole batch could end
        before "run/batch_stop" is received, and there would be no batch left to stop."""
        await joined.wait()
        return True

    monkeypatch.setattr(DryRunBackend, "wait_joined", wait_joined)
    ws = await hass_ws_client(hass)
    await _cmd(ws, "backup/create")
    await _cmd(ws, "plan/generate")
    await _cmd(ws, "plan/ack", low_battery=True)
    assert (await _cmd(ws, "run/start", dry_run=True))["success"]
    bad = await _cmd(ws, "run/migrate", batch="everything")
    assert not bad["success"] and bad["error"]["code"] == "invalid_format"
    early = await _cmd(ws, "run/batch_stop")
    assert not early["success"] and early["error"]["code"] == "no_batch"
    msg = await _cmd(ws, "run/migrate", batch="all")
    assert msg["success"], msg
    run = msg["result"]["run"]
    assert run["batch"]["mode"] == "all" and run["batch"]["total"] == len(msg["result"]["to_migrate"])
    stop = await _cmd(ws, "run/batch_stop")
    assert stop["success"] and stop["result"]["run"]["batch"]["stop"] is True
    joined.set()
    await hass.data[DOMAIN].runner._task
    run = (await _cmd(ws, "state"))["result"]["run"]  # the stop takes effect after the current device
    assert run["batch"] is None and run["last_batch"]["stopped"] is True and run["last_batch"]["done"] == 1


async def test_step_by_step_and_batch_helpers_through_the_websocket(
        hass: HomeAssistant, home: Path, fake_bridge, hass_ws_client) -> None:  # noqa: F811
    """t478u: the batch dialog's "step by step" option, and the helpers the batch's automations need
    (created by the panel at the batch click, so that the automations apply without a review)."""
    ws = await hass_ws_client(hass)
    await _cmd(ws, "backup/create")
    await _cmd(ws, "plan/generate")
    await _cmd(ws, "plan/ack", low_battery=True)
    helpers = await _cmd(ws, "batch/helpers")
    assert helpers["success"], helpers
    assert all({"domain", "entity_id", "name", "config"} <= set(h) for h in helpers["result"]["helpers"])
    assert len({h["entity_id"] for h in helpers["result"]["helpers"]}) == len(helpers["result"]["helpers"])
    assert (await _cmd(ws, "run/start", dry_run=True))["success"]
    msg = await _cmd(ws, "run/migrate", batch="all", step_by_step=True)
    assert msg["success"], msg
    assert msg["result"]["run"]["batch"]["step"] is True
