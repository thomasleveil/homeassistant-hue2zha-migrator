"""A simulation never touches the real plan; reset / end-simulation; errors always carry a reason code."""

from __future__ import annotations

from pathlib import Path

from homeassistant.core import HomeAssistant

from .test_dump import home  # noqa: F401
from .test_panel_api import _by_name, _cmd


async def _until_stopped(ws) -> dict:
    for _ in range(200):
        state = (await _cmd(ws, "state"))["result"]
        if state["run"]["status"] not in ("running",):
            return state
    raise AssertionError("run never stopped")


async def _prepared(ws) -> dict:
    await _cmd(ws, "backup/create")
    await _cmd(ws, "plan/generate")
    await _cmd(ws, "plan/ack", low_battery=True)
    return (await _cmd(ws, "plan/only_room", room="Chambre"))["result"]


async def test_dry_run_of_a_room_then_real_run_without_error(hass: HomeAssistant, home: Path,  # noqa: F811
                                                             fake_bridge, hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    before = await _prepared(ws)
    real_states = {i: it["state"] for i, it in before["plan"]["items"].items()}

    assert (await _cmd(ws, "run/start", mode="auto", dry_run=True))["success"]
    state = await _until_stopped(ws)
    assert state["run"]["status"] == "done" and state["run"]["dry_run"] is True
    # the real plan is untouched; the simulated states are reported apart
    assert {i: it["state"] for i, it in state["plan"]["items"].items()} == real_states
    sim = state["simulation"]["items"]
    assert sim[_by_name(state["plan"])["Lampe chambre"]["id"]]["state"] == "restored"
    assert state["controls"]["generate"]["enabled"] is True
    assert state["controls"]["start"]["enabled"] is True

    # regenerate after a simulation works (and drops the simulation)
    msg = await _cmd(ws, "plan/generate")
    assert msg["success"], msg
    assert msg["result"]["simulation"] is None
    await _cmd(ws, "plan/ack", low_battery=True)
    await _cmd(ws, "plan/only_room", room="Chambre")
    await _cmd(ws, "run/start", mode="auto", dry_run=True)
    await _until_stopped(ws)

    # then the real run starts directly (step mode: nothing is executed before "Next step")
    msg = await _cmd(ws, "run/start", mode="step", dry_run=False, confirm="MIGRATE")
    assert msg["success"], msg
    state = msg["result"]
    assert state["run"]["status"] == "step_ready" and state["run"]["dry_run"] is False
    assert state["simulation"] is None
    assert {c[0] for c in fake_bridge.calls} == {"get"}


async def test_end_simulation_and_start_ends_a_paused_simulation(hass: HomeAssistant, home: Path,  # noqa: F811
                                                                 fake_bridge, hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    await _prepared(ws)
    await _cmd(ws, "run/start", mode="step", dry_run=True)
    state = (await _cmd(ws, "run/next"))["result"]
    assert state["simulation"] and state["run"]["status"] == "step_ready"
    assert state["controls"]["end_simulation"]["enabled"] is True
    state = (await _cmd(ws, "run/end_simulation"))["result"]
    assert state["simulation"] is None and state["run"]["status"] == "idle"
    assert state["controls"]["end_simulation"] == {"enabled": False, "reason": "no_simulation"}

    await _cmd(ws, "run/start", mode="step", dry_run=True)
    await _cmd(ws, "run/next")
    msg = await _cmd(ws, "run/start", mode="step", dry_run=False, confirm="MIGRATE")
    assert msg["success"], msg
    assert msg["result"]["simulation"] is None and msg["result"]["run"]["dry_run"] is False


async def test_real_run_in_progress_blocks_regenerate_until_reset(hass: HomeAssistant, home: Path,  # noqa: F811
                                                                  fake_bridge, hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    await _prepared(ws)
    await _cmd(ws, "run/start", mode="step", dry_run=False, confirm="MIGRATE")
    state = (await _cmd(ws, "run/next"))["result"]  # pending -> backup_done: nothing physical yet
    assert any(it["state"] == "backup_done" for it in state["plan"]["items"].values())
    assert state["controls"]["generate"] == {"enabled": False, "reason": "plan_in_progress"}
    assert state["controls"]["reset_plan"]["enabled"] is True

    msg = await _cmd(ws, "plan/generate")
    assert not msg["success"] and msg["error"]["code"] == "plan_in_progress"
    msg = await _cmd(ws, "plan/reset")
    assert not msg["success"] and msg["error"]["code"] == "confirm_required"
    state = (await _cmd(ws, "plan/reset", confirm=True))["result"]
    assert state["plan"] is None and state["run"]["status"] == "idle" and state["backups"]
    assert (await _cmd(ws, "plan/generate"))["success"]


async def test_refusals_carry_a_reason_code(hass: HomeAssistant, home: Path,  # noqa: F811
                                            fake_bridge, hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    assert (await _cmd(ws, "run/resume"))["error"]["code"] == "no_plan"
    await _prepared(ws)
    assert (await _cmd(ws, "run/resume"))["error"]["code"] == "not_paused"
    assert (await _cmd(ws, "run/pause"))["error"]["code"] == "not_running"
    await _cmd(ws, "run/start", mode="step", dry_run=True)
    assert (await _cmd(ws, "run/resume"))["error"]["code"] == "step_mode"
