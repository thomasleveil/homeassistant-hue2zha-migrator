"""Defects of the destructive path found by the 2026-12-02 review, one test each.

Every test here failed on 0.7.6 for the reason its docstring gives. The device is DELETED from the Hue
bridge before it is paired to ZHA, and that deletion cannot be undone: these tests are about what happens
around it (restart, unreachable device, ZHA down, skip, what the restore left undone)."""

from __future__ import annotations

import inspect
import json
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hue2zha import backend as backend_mod
from custom_components.hue2zha.backend import HABackend
from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import build_plan, set_room
from custom_components.hue2zha.runner import DryRunBackend, RunError, Runner, controls

from .hue_factory import HueHome
from .test_dump import home  # noqa: F401
from .test_panel_api import _cmd
from .test_runner import MockBackend, _first, _plan, _runner

REAL = {"dry_run": False, "confirm": "MIGRATE"}


def _reloaded(plan: dict, runner: Runner, backend) -> Runner:
    """Home Assistant restarted: the run comes back from .storage, a new Runner is built on it."""
    run = json.loads(json.dumps(runner.run))
    return Runner(plan, run, lambda dry_run: backend if not dry_run else DryRunBackend(join_delay=0),
                  save=lambda: None, notify=lambda e: None, join_timeout=0.05)


# --- 1. a batch confirmed once must not survive a restart ----------------------------------------------

async def test_a_restart_ends_the_batch_and_the_next_deletion_is_confirmed_again() -> None:
    """The batch stayed in the stored run: after a restart, "wait again" on the current device went on
    to DELETE the next ones without any confirmation (design.md: a restart cancels the batch)."""
    plan = _plan()
    backend = MockBackend(joins=False)
    runner, _ = _runner(plan, backend, join_timeout=0.05)
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True, batch="all")
    await runner.wait()
    assert runner.run["status"] == "timeout" and runner.run["batch"]  # Lamp A deleted, not joined yet

    restarted = _reloaded(plan, runner, backend)
    assert restarted.run["batch"] is None
    backend.joins = True
    await restarted.migrate()  # wait again for Lamp A: already deleted, nothing to confirm
    await restarted.wait()
    assert _first(plan)["state"] == "restored"
    assert [c[1] for c in backend.calls if c[0] == "delete"] == ["Lamp A"]
    assert restarted.run["status"] == "ready"
    assert controls(plan, restarted.run)["migrate"]["confirm_remove"] is True
    with pytest.raises(RunError) as err:
        await restarted.migrate()
    assert err.value.code == "confirm_remove_required"


# --- 2. a device the bridge has lost cannot be reset by the bridge ----------------------------------------

@pytest.mark.parametrize("status", ["disconnected", "unidirectional_incoming"])
def test_every_unreachable_status_is_a_warning_of_the_plan(status: str) -> None:
    """Only "connectivity_issue" warned; a lamp switched off at the wall is "disconnected"."""
    h = HueHome()
    h.light("Lamp A", "Room", status=status)
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    assert "connectivity_issue" in _first(plan)["warnings"]


async def test_an_unreachable_lamp_is_not_deleted_from_the_bridge() -> None:
    """The bridge resets a lamp when it deletes it, which needs the lamp to hear it. An unreachable lamp
    was deleted anyway: gone from the bridge, still bound to the Hue network, to reset by hand."""
    plan = _plan()
    backend = MockBackend()
    backend.reachable = False
    runner, _ = _runner(plan, backend)
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    item = _first(plan)
    assert ("delete", "Lamp A") not in backend.calls
    assert item["state"] == "failed" and item["failed_step"] == "remove_from_hue"
    assert item.get("error_code") == "hue_unreachable" and not item.get("removed_from_hue")


@pytest.mark.parametrize(("status", "expected"), [("connected", True), ("disconnected", False),
                                                  ("connectivity_issue", False), ("unidirectional_incoming", False)])
async def test_the_backend_asks_the_bridge_whether_the_device_is_reachable(hass: HomeAssistant, status: str,
                                                                          expected: bool) -> None:
    class Api:
        async def request(self, method: str, path: str, **kwargs):
            assert (method, path) == ("get", "clip/v2/resource/zigbee_connectivity")
            return [{"id": "zc0", "owner": {"rid": "other", "rtype": "device"}, "status": "connected"},
                    {"id": "zc1", "owner": {"rid": "dev1", "rtype": "device"}, "status": status}]

    backend = HABackend(hass, bridges={"e": Api()}, backup=None)
    assert await backend.hue_device_reachable({"bridge": "e", "hue_device_id": "dev1"}) is expected


# --- 3. nothing is deleted before ZHA has accepted to open the pairing -------------------------------------

async def test_zha_must_open_the_pairing_before_anything_is_deleted() -> None:
    """zha.permit was called after the DELETE: with ZHA down, the device was already gone from the bridge."""
    plan = _plan()
    backend = MockBackend()
    backend.permit_fails = True
    runner, _ = _runner(plan, backend)
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    item = _first(plan)
    assert ("delete", "Lamp A") not in backend.calls
    assert item["state"] == "failed" and not item.get("removed_from_hue")
    assert "zha.permit failed" in item["error"]


# --- 4. skipping a device already deleted: confirmed, and tracked --------------------------------------------

async def _deleted_not_joined(plan: dict) -> tuple[Runner, MockBackend, dict]:
    backend = MockBackend(joins=False)
    runner, _ = _runner(plan, backend, join_timeout=0.05)
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert runner.run["status"] == "timeout"
    return runner, backend, _first(plan)


async def test_skipping_a_device_already_deleted_needs_a_confirmation_and_is_tracked() -> None:
    """One call skipped a device deleted from the bridge and not joined: it then counted as done, with
    nothing saying it was in neither network."""
    plan = _plan()
    runner, _, item = await _deleted_not_joined(plan)
    assert item.get("removed_from_hue") is True
    assert controls(plan, runner.run)["items"][item["id"]]["skip"].get("deleted") is True
    with pytest.raises(RunError) as err:
        runner.skip(item["id"])
    assert err.value.code == "confirm_skip_deleted" and item["state"] == "waiting_pairing"
    runner.skip(item["id"], confirm_deleted=True)
    assert item["state"] == "skipped" and item.get("orphan") is True


async def test_including_the_room_again_puts_an_orphan_back_in_the_queue() -> None:
    """A device skipped during the run kept `excluded: False`, so "include all" saw nothing to change and
    left it skipped for ever."""
    plan = _plan()
    runner, backend, item = await _deleted_not_joined(plan)
    try:
        runner.skip(item["id"], confirm_deleted=True)
    except TypeError:  # 0.7.6: no confirmation
        runner.skip(item["id"])
    assert item["state"] == "skipped"
    assert set_room(plan, "Room", included=True) == [item["id"]]
    assert item["state"] == "pending" and not item.get("orphan")
    backend.present, backend.joins = False, True  # it is no longer on the bridge: paired again, never deleted twice
    await runner.migrate()  # nothing left to delete: nothing to confirm
    await runner.wait()
    assert item["state"] == "restored" and backend.calls.count(("delete", "Lamp A")) == 1


async def test_the_skip_command_accepts_the_confirmation(hass: HomeAssistant, home, fake_bridge,  # noqa: F811
                                                         hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    await _cmd(ws, "plan/generate")
    current = (await _cmd(ws, "state"))["result"]["to_migrate"][0]
    msg = await _cmd(ws, "run/skip", item_id=current, confirm_deleted=True)
    assert msg["success"] is False and msg["error"]["code"] == "not_started", msg  # refused by the run, not by the schema


# --- 5. what the restore left undone reaches the user -------------------------------------------------------

class LeftUndone(MockBackend):
    """ZHA device joined, but the restore could not put everything back."""

    async def restore(self, item):
        await super().restore(item)
        return {"renamed": [], "manual": ["sensor.lamp_a_power"], "conflicts": [{"from": "light.lct001", "to": "light.lamp_a"}]}

    async def restore_light(self, item):
        await super().restore_light(item)
        return {"entity_id": "light.lct001", "error": "HomeAssistantError: not ready"}

    async def verify(self, item):
        await super().verify(item)
        return {"in_zha": True, "name_ok": False, "area_ok": False, "entities": 2}


async def test_what_the_restore_left_undone_is_reported_on_the_device_and_in_the_recap() -> None:
    """restore_result, light_restore and verify_result were stored and read nowhere: an entity id left to
    rename by hand, or a name that did not apply, showed as a plain success."""
    plan = _plan()
    item = _first(plan)
    item["ha"] = {"name": "Lamp A", "area": "Salon", "entity_ids": ["light.lamp_a", "sensor.lamp_a_power"]}
    runner, _ = _runner(plan, LeftUndone())
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True, batch="one")
    await runner.wait()
    assert item["state"] == "restored"
    issues = {i["code"]: i for i in item.get("issues") or []}
    assert set(issues) == {"entity_ids_manual", "entity_id_conflicts", "name_not_applied", "area_not_applied",
                           "light_state_not_restored"}
    assert issues["entity_ids_manual"]["ids"] == ["sensor.lamp_a_power"]
    assert issues["entity_id_conflicts"]["pairs"] == [{"from": "light.lct001", "to": "light.lamp_a"}]
    assert issues["name_not_applied"]["expected"] == "Lamp A" and issues["area_not_applied"]["expected"] == "Salon"
    assert runner.run["last_batch"].get("issues") == [{"device": "Lamp A", "id": item["id"], "issues": item["issues"]}]


async def test_a_clean_device_has_no_issue() -> None:
    plan = _plan()
    runner, _ = _runner(plan, MockBackend())
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True, batch="one")
    await runner.wait()
    assert _first(plan).get("issues") == [] and runner.run["last_batch"].get("issues") == []


class SettingsDown(MockBackend):
    async def apply_settings(self, item):
        raise RuntimeError("zha said no")


async def test_a_setting_that_cannot_be_written_is_reported_and_does_not_fail_the_device() -> None:
    """A failed attribute write failed the whole device, already deleted from Hue and joined to ZHA, and
    its automations were never proposed."""
    plan = _plan()
    runner, _ = _runner(plan, SettingsDown())
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    item = _first(plan)
    assert item["state"] == "restored"
    assert [i["code"] for i in item.get("issues") or []] == ["settings_failed"]
    assert "zha said no" in item["issues"][0]["error"]


class WrongReadBack(MockBackend):
    async def apply_settings(self, item):
        return {"powerup": {"written": 2, "notes": [], "read_back": {"start_up_on_off": 1, "start_up_current_level": 255}}}


async def test_a_setting_read_back_with_another_value_is_reported() -> None:
    """The value read back from the device after the write was stored, never compared."""
    plan = _plan()
    item = _first(plan)
    item["settings"] = {"powerup": {"on": {"mode": "previous"}, "dimming": {"mode": "previous"}}, "motion_sensitivity": None}
    runner, _ = _runner(plan, WrongReadBack())
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert item.get("issues") == [{"code": "settings_mismatch", "names": ["start_up_on_off"]}]


class RulesNotLoaded(MockBackend):
    async def create_rules(self, proposals, modes=None):
        return {"created": [], "not_loaded": [p["id"] for p in proposals], "conflicts": [], "adopted": {}, "kept": []}


async def test_automations_home_assistant_did_not_load_are_not_reported_as_created() -> None:
    """Written to automations.yaml, rejected at the reload: the recap still said "created"."""
    plan = _plan()
    backend = RulesNotLoaded()
    backend.rules = {"Lamp A": [{"id": "hue2zha_a", "alias": "A", "config": {"alias": "A"}}]}
    runner, _ = _runner(plan, backend)
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True, batch="one")
    await runner.wait()
    item = _first(plan)
    assert [r["outcome"] for r in item["rules"]["auto_results"]] == ["not_loaded"]
    assert {"code": "rules_not_loaded", "ids": ["hue2zha_a"]} in (item.get("issues") or [])
    recap = runner.run["last_batch"]["rules"]
    assert recap["created"] == [] and [r["reason"] for r in recap["left"]] == ["not_loaded"]


# --- 6. the reference backup is the one taken before the first deletion -----------------------------------

async def test_a_backup_taken_once_devices_are_migrated_does_not_become_the_reference(
        hass: HomeAssistant, home, fake_bridge, hass_ws_client) -> None:  # noqa: F811
    """A backup made in the middle of a migration no longer holds the devices already deleted from the
    bridge; it replaced the plan's backup, and their automations could no longer be generated."""
    ws = await hass_ws_client(hass)
    await _cmd(ws, "plan/generate")
    first = (await _cmd(ws, "backup/create"))["result"]["id"]
    mgr = hass.data["hue2zha"]
    assert mgr.plan["backup_id"] == first
    next(i for i in mgr.plan["items"].values() if i["name"] == "Lampe chambre")["state"] = "restored"
    with patch("custom_components.hue2zha.manager.async_create_backup", AsyncMock(return_value={"id": "later"})):
        assert (await _cmd(ws, "backup/create"))["success"]
    assert mgr.plan["backup_id"] == first

    later = [{"id": "later"}, {"id": first}]  # newest first, as list_backups returns them
    with patch("custom_components.hue2zha.manager.list_backups", return_value=later):
        plan = (await _cmd(ws, "plan/generate"))["result"]["plan"]
    assert plan["backup_id"] == first  # a new plan of the same migration keeps its reference too


# --- 7. the wait and the pairing window ------------------------------------------------------------------

def test_the_wait_never_outlives_the_pairing_window() -> None:
    """The panel counted 300 s while ZHA closes the pairing after 254 s: 46 s of waiting for nothing."""
    default = inspect.signature(Runner.__init__).parameters["join_timeout"].default
    assert default <= backend_mod.PERMIT_DURATION


# --- 8. a retry after the join starts again from what is left to do ---------------------------------------

class VerifyFailsOnce(MockBackend):
    failed = False

    async def verify(self, item):
        if not self.failed:
            self.failed = True
            raise RuntimeError("the device is no longer in ZHA")
        return await super().verify(item)


async def test_a_retry_after_the_join_neither_reopens_the_pairing_nor_puts_the_old_light_state_back() -> None:
    """Retry started again from "pending": the network was opened again for a device already in ZHA,
    and the state read before the DELETE was applied a second time over whatever the lamp was doing."""
    plan = _plan()
    backend = VerifyFailsOnce()
    runner, _ = _runner(plan, backend)
    await runner.start(**REAL)
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    item = _first(plan)
    assert item["state"] == "failed" and item["failed_step"] == "verify"
    backend.present = False  # deleted at the first attempt
    runner.retry(item["id"])
    assert controls(plan, runner.run)["migrate"]["confirm_remove"] is False  # nothing left to delete
    await runner.migrate()
    await runner.wait()
    assert item["state"] == "restored"
    assert backend.calls.count(("permit", "Lamp A")) == 1 and backend.calls.count(("restore_light", "Lamp A")) == 1
