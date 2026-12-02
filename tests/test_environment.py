"""Environment checks (Hue / ZHA present, loaded, reachable) and error reporting of the panel API."""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hue2zha import _digest
from custom_components.hue2zha.const import STATIC_URL

from .conftest import FAKE_API_KEY, FakeHueBridgeV2, other_bridge
from .test_dump import home  # noqa: F401
from .test_panel_api import _cmd


async def _setup_alone(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})


def _backups(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in (tmp_path / "hue2zha" / "backups").glob("*.json"))


async def test_environment_ok(hass: HomeAssistant, home: Path, hass_ws_client) -> None:  # noqa: F811
    env = (await _cmd(await hass_ws_client(hass), "state"))["result"]["environment"]
    assert [b["title"] for b in env["hue"]["loaded"]] == [hass.config_entries.async_entries("hue")[0].title]
    assert env["zha"]["loaded"] is True
    assert env["problems"] == [] and env["can_backup"] and env["can_run"]


async def test_no_hue_no_zha(hass: HomeAssistant, hass_ws_client, tmp_path) -> None:
    await _setup_alone(hass, tmp_path)
    ws = await hass_ws_client(hass)
    env = (await _cmd(ws, "state"))["result"]["environment"]
    assert env["problems"] == ["no_hue", "no_zha"]
    assert not env["can_backup"] and not env["can_run"]

    msg = await _cmd(ws, "backup/create")
    assert not msg["success"] and msg["error"]["code"] == "no_hue"
    assert _backups(tmp_path) == []  # before: an empty backup (0 bridge) was written and reported as a success
    msg = await _cmd(ws, "plan/generate")
    assert msg["error"]["code"] == "no_hue"


async def test_hue_entry_not_loaded(hass: HomeAssistant, hass_ws_client, tmp_path) -> None:
    entry = MockConfigEntry(domain="hue", title="Bridge du salon", data={"host": "192.0.2.11", "api_version": 2})
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    await _setup_alone(hass, tmp_path)
    ws = await hass_ws_client(hass)
    env = (await _cmd(ws, "state"))["result"]["environment"]
    assert env["problems"] == ["hue_not_loaded", "no_zha"]
    assert env["hue"]["not_loaded"] == [{"entry_id": entry.entry_id, "title": "Bridge du salon",
                                         "state": "setup_retry"}]
    assert (await _cmd(ws, "backup/create"))["error"]["code"] == "no_hue"


async def test_two_bridges(hass: HomeAssistant, setup_hue, fake_bridge, hass_ws_client, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    fake_bridge.resources_by_host["192.0.2.12"] = other_bridge(fake_bridge.resources, 2)
    await setup_hue()
    second = MockConfigEntry(domain="hue", title="Bridge 2",
                             data={"host": "192.0.2.12", "api_key": FAKE_API_KEY, "api_version": 2},
                             unique_id="001788fffeaa0002", minor_version=2)
    second.add_to_hass(hass)
    await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    ws = await hass_ws_client(hass)
    env = (await _cmd(ws, "state"))["result"]["environment"]
    assert len(env["hue"]["loaded"]) == 2 and env["problems"] == ["no_zha"]
    meta = (await _cmd(ws, "backup/create"))["result"]
    assert len(meta["bridges"]) == 2


async def test_bridge_unreachable(hass: HomeAssistant, home: Path, hass_ws_client, caplog) -> None:  # noqa: F811
    ws = await hass_ws_client(hass)
    with patch.object(FakeHueBridgeV2, "request", AsyncMock(side_effect=TimeoutError("no answer"))):
        msg = await _cmd(ws, "backup/create")
    assert msg["error"]["code"] == "bridge_unreachable"
    assert "no answer" in msg["error"]["message"]
    assert list((home / "backups").glob("*.json")) == []
    assert "bridge_unreachable" in caplog.text


async def test_unexpected_error_is_reported_and_logged(hass: HomeAssistant, home: Path,  # noqa: F811
                                                       hass_ws_client, caplog) -> None:
    ws = await hass_ws_client(hass)
    caplog.set_level(logging.ERROR)
    with patch("custom_components.hue2zha.manager.Hue2ZhaManager.async_backup",
               AsyncMock(side_effect=TypeError("boom"))):
        msg = await _cmd(ws, "backup/create")
    assert msg["error"] == {"code": "unexpected", "message": "TypeError: boom"}
    assert "Unexpected error in hue2zha/backup/create" in caplog.text and "Traceback" in caplog.text


async def test_backup_success_is_logged(hass: HomeAssistant, home: Path, hass_ws_client, caplog) -> None:  # noqa: F811
    caplog.set_level(logging.INFO, logger="custom_components.hue2zha")
    meta = (await _cmd(await hass_ws_client(hass), "backup/create"))["result"]
    assert f"backup {meta['id']} written" in caplog.text


async def test_real_run_requires_zha(hass: HomeAssistant, setup_hue, hass_ws_client, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    await setup_hue()
    assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    ws = await hass_ws_client(hass)
    await _cmd(ws, "backup/create")
    await _cmd(ws, "plan/generate")
    await _cmd(ws, "plan/ack", low_battery=True)
    msg = await _cmd(ws, "run/start", dry_run=False, confirm="MIGRATE")
    assert msg["error"]["code"] == "no_zha"
    assert (await _cmd(ws, "run/start"))["success"]  # a simulation stays possible


async def test_panel_url_is_cache_busted(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    hass.config.components.add("frontend")
    with patch("homeassistant.components.panel_custom.async_register_panel", AsyncMock()) as register:
        assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    # The panel is an entry plus ES modules: the version is a directory of the URL, computed from every
    # file of frontend/ (a ?v= on the entry would not reach the modules it imports). Each file's effect on
    # the digest is covered in test_panel_cache_busting.py.
    frontend = Path(__file__).parents[1] / "custom_components" / "hue2zha" / "frontend"
    assert register.await_args.kwargs["module_url"] == f"{STATIC_URL}/{_digest(frontend)}/hue2zha-panel.js"
