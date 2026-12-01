"""A simulation never touches the real plan; reset / end-simulation; errors always carry a reason code."""

from __future__ import annotations

from pathlib import Path

from homeassistant.core import HomeAssistant

from .test_dump import home  # noqa: F401
from .test_panel_api import _by_name, _cmd


async def _until_stopped(ws) -> dict:
    for _ in range(400):
        state = (await _cmd(ws, "state"))["result"]
        if state["run"]["status"] not in ("running",):
            return state
        if state["controls"]["gesture_done"]["enabled"] and state["run"]["dry_run"]:
            await _cmd(ws, "run/gesture_done")  # the simulated gesture: the user's "done" click
    raise AssertionError("run never stopped")


async def _migrate_all(ws) -> dict:
    """Outer loop: click Migrate on each device until the run is done (automations: later)."""
    state = (await _cmd(ws, "state"))["result"]
    for _ in range(30):
        status = state["run"]["status"]
        if status == "done":
            return state
        if status == "review":
            await _cmd(ws, "run/rules_later")
        else:
            msg = await _cmd(ws, "run/migrate", confirm_remove=True)
            assert msg["success"], msg
        state = await _until_stopped(ws)
    raise AssertionError(state["run"]["status"])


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

    assert (await _cmd(ws, "run/start", dry_run=True))["success"]
    state = await _migrate_all(ws)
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
    await _cmd(ws, "run/start", dry_run=True)
    await _migrate_all(ws)

    # then the real run starts directly (nothing is executed before the first "Migrate")
    msg = await _cmd(ws, "run/start", dry_run=False, confirm="MIGRATE")
    assert msg["success"], msg
    state = msg["result"]
    assert state["run"]["status"] == "ready" and state["run"]["dry_run"] is False
    assert state["progress"]["index"] == 1 and state["progress"]["steps"][0]["code"] == "check_backup"
    assert state["simulation"] is None
    assert {c[0] for c in fake_bridge.calls} == {"get"}


async def test_end_simulation_and_start_ends_a_paused_simulation(hass: HomeAssistant, home: Path,  # noqa: F811
                                                                 fake_bridge, hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    await _prepared(ws)
    await _cmd(ws, "run/start", dry_run=True)
    await _cmd(ws, "run/migrate")
    state = await _until_stopped(ws)
    assert state["simulation"] and state["run"]["status"] in ("ready", "review")
    assert state["controls"]["end_simulation"]["enabled"] is True
    state = (await _cmd(ws, "run/end_simulation"))["result"]
    assert state["simulation"] is None and state["run"]["status"] == "idle"
    assert state["controls"]["end_simulation"] == {"enabled": False, "reason": "no_simulation"}

    await _cmd(ws, "run/start", dry_run=True)
    await _cmd(ws, "run/migrate")
    await _until_stopped(ws)
    msg = await _cmd(ws, "run/start", dry_run=False, confirm="MIGRATE")
    assert msg["success"], msg
    assert msg["result"]["simulation"] is None and msg["result"]["run"]["dry_run"] is False


async def test_real_run_in_progress_blocks_regenerate_until_reset(hass: HomeAssistant, home: Path,  # noqa: F811
                                                                  fake_bridge, hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    await _prepared(ws)
    await _cmd(ws, "run/start", dry_run=False, confirm="MIGRATE")
    first = (await _cmd(ws, "state"))["result"]["run"]["current"]
    hass.data["hue2zha"].plan["items"][first]["state"] = "backup_done"  # as after a stop before the deletion
    state = (await _cmd(ws, "state"))["result"]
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
    assert (await _cmd(ws, "run/migrate"))["error"]["code"] == "no_plan"
    await _prepared(ws)
    assert (await _cmd(ws, "run/migrate"))["error"]["code"] == "not_started"
    assert (await _cmd(ws, "run/stop"))["error"]["code"] == "not_waiting"
    await _cmd(ws, "run/start", dry_run=False, confirm="MIGRATE")
    assert (await _cmd(ws, "run/migrate"))["error"]["code"] == "confirm_remove_required"
    assert (await _cmd(ws, "run/rules_apply"))["error"]["code"] == "no_review"


async def test_upgrade_clears_states_left_by_an_old_simulation(hass: HomeAssistant, hass_storage, setup_hue,
                                                               hass_ws_client, tmp_path) -> None:
    """Before 0.4 a simulation wrote its states into the real plan: a real run would then skip those
    devices as if they were migrated. On load they are put back to pending (excluded ones: skipped)."""
    from homeassistant.setup import async_setup_component

    from custom_components.hue2zha.normalize import normalize
    from custom_components.hue2zha.plan import build_plan, set_flags

    from .hue_factory import HueHome

    h = HueHome()
    h.light("A", "Bureau")
    h.light("B", "Bureau")
    h.light("C", "Salon")
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    a, b, c = plan["order"]
    set_flags(plan, c, excluded=True)
    plan["items"][a]["state"], plan["items"][b]["state"] = "restored", "waiting_pairing"
    hass.config.config_dir = str(tmp_path)
    hass_storage["hue2zha"] = {"version": 1, "minor_version": 1, "key": "hue2zha", "data": {
        "plan": plan, "run": {"status": "done", "mode": "auto", "dry_run": True, "current": None, "log": []}}}
    await setup_hue()
    assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    ws = await hass_ws_client(hass)
    state = (await _cmd(ws, "state"))["result"]
    items = state["plan"]["items"]
    assert (items[a]["state"], items[b]["state"], items[c]["state"]) == ("pending", "pending", "skipped")
    assert state["run"]["status"] == "idle" and state["simulation"] is None
    assert state["controls"]["generate"]["enabled"] is True
    assert len(state["execution_order"]) == 2
