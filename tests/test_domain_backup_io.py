"""The manager never reads a backup file in the event loop: load_backup runs in the executor."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from homeassistant.core import HomeAssistant

from custom_components.hue2zha import manager as manager_mod

from .test_dump import home  # noqa: F401
from .test_panel_api import _cmd


def _in_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


async def test_backup_is_read_in_the_executor(hass: HomeAssistant, home: Path, fake_bridge,  # noqa: F811
                                              hass_ws_client) -> None:
    reads: list[tuple[str, bool]] = []
    real = manager_mod.load_backup

    def spy(directory, backup_id):
        reads.append((backup_id, _in_loop()))
        return real(directory, backup_id)

    ws = await hass_ws_client(hass)
    with patch.object(manager_mod, "load_backup", spy):
        first = (await _cmd(ws, "backup/create"))["result"]["id"]
        await _cmd(ws, "plan/generate")
        await _cmd(ws, "plan/ack", low_battery=True)
        assert (await _cmd(ws, "batch/helpers"))["success"]
        assert (await _cmd(ws, "run/start", dry_run=True))["success"]
        assert (await _cmd(ws, "run/migrate", batch="all"))["success"]
        for _ in range(40):  # the simulation chains the devices; the runner asks the manager for its backend
            state = (await _cmd(ws, "state"))["result"]
            if state["run"]["status"] == "done":
                break
            if state["controls"]["gesture_done"]["enabled"]:
                await _cmd(ws, "run/gesture_done")
            if state["run"]["status"] in ("ready", "review"):
                await _cmd(ws, "run/migrate" if state["run"]["status"] == "ready" else "run/rules_later")
            await hass.async_block_till_done()
        assert state["run"]["status"] == "done"
        await _cmd(ws, "run/end_simulation")
        assert (await _cmd(ws, "rules/list"))["success"]
        assert (await _cmd(ws, "device/settings"))["success"]

        # a new backup taken before the migration starts becomes the reference: never the cached old one
        second = (await _cmd(ws, "backup/create"))["result"]["id"]
        assert second != first
        assert (await _cmd(ws, "batch/helpers"))["success"]

    assert {bid for bid, _ in reads} == {first, second}
    assert [bid for bid, in_loop in reads if in_loop] == []
