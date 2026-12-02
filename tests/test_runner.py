"""Two loops: the outer one over the devices (the user decides: migrate or skip), the inner one over the
steps of a device, chained automatically. The user is only needed to confirm the deletion from the Hue
bridge (the "Migrate" click) and for the physical gesture (detected, never clicked); plus one review of
the generated automations (button / motion rules) per device that owns them. Pure, mocked backend."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.hue2zha.normalize import normalize
from custom_components.hue2zha.plan import build_plan, set_flags
from custom_components.hue2zha.runner import DryRunBackend, RunError, Runner, controls, new_run, progress

from .hue_factory import HueHome


class MockBackend:
    """Stands for the real backend (dry_run False); records every mutation instead of doing it."""

    dry_run = False

    def __init__(self, present: bool = True, fail_on: str | None = None, joins: bool = True) -> None:
        self.calls: list[tuple[str, str]] = []
        self.present = present
        self.fail_on = fail_on  # device name whose deletion fails
        self.joins = joins
        self.joined = asyncio.Event()  # set by the test to simulate the join event (when joins is None)
        self.rules: dict[str, list[dict]] = {}

    async def backup_contains(self, item):
        return True

    async def hue_device_present(self, item):
        return self.present

    reachable = True  # False: the bridge has lost the device (zigbee_connectivity is not "connected")
    channel: int | None = 11  # the Zigbee channel of the ZHA network (None: it cannot be read)

    async def zigbee_channel(self):
        return self.channel

    async def hue_device_reachable(self, item):
        return self.reachable

    async def remove_from_hue(self, item):
        if self.fail_on == item["name"]:
            raise RuntimeError("bridge said no")
        self.calls.append(("delete", item["name"]))

    permit_fails = False  # True: ZHA refuses to open the pairing (radio down, integration unloaded)

    async def permit_join(self, item):
        if self.permit_fails:
            raise RuntimeError("zha.permit failed")
        self.calls.append(("permit", item["name"]))

    async def wait_joined(self, item, timeout):
        self.calls.append(("wait", item["name"]))
        if self.joins is True:
            return True
        if self.joins is False:
            await asyncio.sleep(timeout)
            return False
        try:
            await asyncio.wait_for(self.joined.wait(), timeout)
            return True
        except TimeoutError:
            return False

    async def restore(self, item):
        self.calls.append(("restore", item["name"]))
        return {"renamed": []}

    light_states: dict | None = None

    async def light_state(self, item):
        self.calls.append(("light_state", item["name"]))
        return (self.light_states or {}).get(item["name"])

    async def restore_light(self, item):
        self.calls.append(("restore_light", item["name"]))
        return {"restored": item.get("pre_state")}

    async def apply_settings(self, item):
        self.calls.append(("settings", item["name"]))
        return {"powerup": "ok"}

    async def rules_for(self, item, plan):
        return self.rules.get(item["name"], [])

    conflicts: tuple = ()

    modes: dict | None = None

    async def create_rules(self, proposals, modes=None):
        self.calls.append(("create_rules", ",".join(p["id"] for p in proposals)))
        self.modes = dict(modes or {})
        modes = self.modes
        adopted = {p["id"]: (p.get("audit") or {}).get("automations", [{}])[0].get("id") for p in proposals if modes.get(p["id"]) == "adopt"}
        kept = [p["id"] for p in proposals if modes.get(p["id"]) == "keep"]
        skip = set(adopted) | set(kept)
        return {"created": [p["id"] for p in proposals if p["id"] not in self.conflicts and p["id"] not in skip],
                "conflicts": [p["id"] for p in proposals if p["id"] in self.conflicts], "adopted": adopted, "kept": kept}

    async def verify(self, item):
        self.calls.append(("verify", item["name"]))
        return {"in_zha": True}


def _plan(low_battery: bool = False) -> dict:
    h = HueHome()
    h.light("Lamp A", "Room")
    h.light("Lamp B", "Room")
    h.dimmer("Dimmer", "Room", battery=2 if low_battery else 80)
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    plan["backup_id"] = "b1"
    return plan


def _runner(plan, backend, **kw) -> tuple[Runner, list[dict]]:
    events: list[dict] = []
    runner = Runner(plan, new_run(), lambda dry_run: backend if not dry_run else DryRunBackend(join_delay=0),
                    save=lambda: None, notify=events.append, join_timeout=kw.pop("join_timeout", 0.2), **kw)
    return runner, events


def _states(plan) -> list[str]:
    return [plan["items"][i]["state"] for i in plan["order"]]


def _first(plan) -> dict:
    return plan["items"][plan["order"][0]]


async def test_start_shows_the_first_device_and_does_nothing_else() -> None:
    plan = _plan()
    backend = MockBackend()
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    assert runner.run["status"] == "ready" and runner.run["current"] == plan["order"][0]
    assert backend.calls == [] and _states(plan) == ["pending"] * 3


async def test_migrate_chains_every_automatic_step_without_any_click() -> None:
    plan = _plan()
    backend = MockBackend()
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert _first(plan)["state"] == "restored"
    # this assertion used to pin the DELETE before zha.permit: a ZHA that refuses pairing was only found out
    # once the device was gone from the bridge. Pairing is opened first, then the device is deleted.
    assert backend.calls == [("light_state", "Lamp A"), ("permit", "Lamp A"), ("delete", "Lamp A"), ("wait", "Lamp A"),
                             ("restore", "Lamp A"), ("restore_light", "Lamp A"), ("settings", "Lamp A"), ("verify", "Lamp A")]
    # back to the outer loop: the next device waits for the user's decision
    assert runner.run["status"] == "ready" and runner.run["current"] == plan["order"][1]


async def test_real_deletion_needs_the_confirmation_of_the_migrate_click() -> None:
    plan = _plan()
    backend = MockBackend()
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    with pytest.raises(RunError) as err:
        await runner.migrate()
    assert err.value.code == "confirm_remove_required" and backend.calls == []


async def test_simulation_runs_the_same_chain_and_simulates_the_join() -> None:
    plan = _plan()
    runner, _ = _runner(plan, MockBackend())
    await runner.start()  # simulation by default; no confirmation needed
    for _ in range(3):
        await runner.migrate()
        await _settle()
        if runner.run.get("wait"):  # the Dimmer: the simulated gesture is the user's "done" click
            runner.gesture_done()
        await runner.wait()
    assert runner.run["status"] == "done" and _states(plan) == ["restored"] * 3
    would = [e["detail"] for e in runner.run["log"] if e["event"] == "would"]
    assert any(d.startswith("delete clip/v2/resource/device/") for d in would)
    assert any("wait" in d and "ZHA" in d for d in would)


async def test_pairing_wait_has_a_spinner_a_deadline_and_continues_on_its_own() -> None:
    plan = _plan()
    backend = MockBackend(joins=None)
    runner, _ = _runner(plan, backend, join_timeout=5)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    for _ in range(50):
        await asyncio.sleep(0)
    assert runner.run["status"] == "running" and runner.run["phase"] == "wait_join"
    assert runner.run["wait"]["timeout"] == 5 and runner.run["wait"]["deadline"]
    steps = {s["code"]: s["status"] for s in progress(plan, runner.run)["steps"]}
    assert steps["remove_from_hue"] == "done" and steps["wait_join"] == "active" and steps["restore"] == "todo"
    backend.joined.set()  # the device joined ZHA: detected, nothing to click
    await runner.wait()
    assert _first(plan)["state"] == "restored" and runner.run["wait"] is None


async def test_join_timeout_then_wait_again_or_skip() -> None:
    plan = _plan()
    backend = MockBackend(joins=False)
    runner, _ = _runner(plan, backend, join_timeout=0.05)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert runner.run["status"] == "timeout" and _first(plan)["state"] == "waiting_pairing"
    assert runner.run["log"][-1]["event"] == "join_timeout"
    steps = {s["code"]: s["status"] for s in progress(plan, runner.run)["steps"]}
    assert steps["wait_join"] == "timeout"

    backend.joins = True
    await runner.migrate()  # "wait again": pairing is opened again (no second deletion, no confirmation)
    await runner.wait()
    assert _first(plan)["state"] == "restored"
    assert backend.calls.count(("delete", "Lamp A")) == 1 and backend.calls.count(("permit", "Lamp A")) == 2

    backend.joins = False
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    # deleted from the bridge but never joined. This used to be one unconfirmed call that left the device in
    # neither network and counted it as done: it now needs an explicit confirmation and is tracked.
    with pytest.raises(RunError) as err:
        runner.skip(plan["order"][1])
    assert err.value.code == "confirm_skip_deleted"
    runner.skip(plan["order"][1], confirm_deleted=True)
    assert plan["items"][plan["order"][1]]["state"] == "skipped" and runner.run["status"] == "ready"
    assert plan["items"][plan["order"][1]]["orphan"] is True


async def test_stop_waiting() -> None:
    plan = _plan()
    backend = MockBackend(joins=None)
    runner, _ = _runner(plan, backend, join_timeout=30)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    for _ in range(50):
        await asyncio.sleep(0)
    runner.stop()
    await runner.wait()
    assert runner.run["status"] == "timeout" and runner.run["wait"]["stopped"] is True


async def test_failure_marks_the_failed_step_then_retry_goes_back_to_the_decision() -> None:
    plan = _plan()
    backend = MockBackend(fail_on="Lamp A")
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    item = _first(plan)
    assert runner.run["status"] == "failed" and item["state"] == "failed" and "bridge said no" in item["error"]
    assert item["failed_step"] == "remove_from_hue"
    steps = {s["code"]: s["status"] for s in progress(plan, runner.run)["steps"]}
    assert steps["check_backup"] == "done" and steps["remove_from_hue"] == "failed"
    backend.fail_on = None
    runner.retry(item["id"])
    assert item["state"] == "pending" and runner.run["status"] == "ready" and "failed_step" not in item


async def test_generated_automations_are_reviewed_once_then_created() -> None:
    plan = _plan()
    backend = MockBackend()
    proposal = {"id": "hue2zha_b1", "alias": "Hue → ZHA: Dimmer", "config": {}, "notes": []}
    backend.rules = {"Dimmer": [proposal]}
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all", step_by_step=True)  # review only step by step (t478u)
    await runner.wait()
    for _ in range(2):  # the lamps: no review (step by step: a pause before each device)
        await runner.migrate()
        await runner.wait()
    dimmer = plan["items"][plan["order"][2]]
    assert runner.run["status"] == "review" and dimmer["state"] == "configured"
    assert runner.run["review"] == [proposal]
    steps = {s["code"]: s for s in progress(plan, runner.run)["steps"]}
    assert steps["rules"]["status"] == "active" and steps["rules"]["human"] == "review"
    await runner.apply_rules()
    await runner.wait()
    assert ("create_rules", "hue2zha_b1") in backend.calls
    assert dimmer["state"] == "restored" and dimmer["rules"]["status"] == "created"
    assert runner.run["status"] == "done"


async def test_automations_can_be_left_for_later() -> None:
    plan = _plan()
    set_flags(plan, plan["order"][0], excluded=True)
    set_flags(plan, plan["order"][1], excluded=True)
    backend = MockBackend()
    backend.rules = {"Dimmer": [{"id": "hue2zha_b1", "alias": "x", "config": {}, "notes": []}]}
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all", step_by_step=True)
    await runner.wait()
    await runner.skip_rules()
    await runner.wait()
    dimmer = plan["items"][plan["order"][2]]
    assert dimmer["state"] == "restored" and dimmer["rules"]["status"] == "later"
    assert not any(c[0] == "create_rules" for c in backend.calls)


async def test_human_points_for_a_light_are_only_the_migrate_click() -> None:
    """A light (deletion resets it): one click, everything else automatic. A battery device: the same
    click, then the gesture shown while the join is detected (still no click)."""
    plan = _plan()
    backend = MockBackend()
    runner, events = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    for _ in range(3):
        await runner.migrate(confirm_remove=True)
        await runner.wait()
    assert runner.run["status"] == "done"
    waiting_for_user = {e["run"]["status"] for e in events} & {"ready", "timeout", "failed", "review"}
    assert waiting_for_user == {"ready"}  # only the outer loop decision
    gesture = [s for s in progress(plan, runner.run, plan["order"][2])["steps"] if s["human"] == "gesture"]
    assert [s["code"] for s in gesture] == ["wait_join"]


async def test_already_removed_and_restart_never_resumes_alone() -> None:
    plan = _plan()
    set_flags(plan, plan["order"][2], excluded=True)
    backend = MockBackend(present=False)
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert ("delete", "Lamp A") not in backend.calls  # already gone from the bridge: no second delete

    for legacy in ("running", "step_ready", "paused", "waiting_user"):
        restored = Runner(plan, new_run() | {"status": legacy, "mode": "auto"}, lambda d: backend,
                          save=lambda: None, notify=lambda e: None)
        assert restored.run["status"] == "ready", legacy
        assert restored.run["paused_reason"] == "restart" and "mode" not in restored.run


async def _settle() -> None:
    for _ in range(50):
        await asyncio.sleep(0)


def _only_dimmer() -> dict:
    plan = _plan()
    set_flags(plan, plan["order"][0], excluded=True)
    set_flags(plan, plan["order"][1], excluded=True)
    return plan


async def test_deletion_is_automatic_never_shown_as_a_manual_step() -> None:
    plan = _only_dimmer()
    runner, _ = _runner(plan, MockBackend(joins=None), join_timeout=5)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    await _settle()
    steps = {s["code"]: s for s in progress(plan, runner.run)["steps"]}
    assert steps["remove_from_hue"]["human"] is None and steps["remove_from_hue"]["auto"] == "api"
    assert steps["wait_join"]["human"] == "gesture"
    runner.halt()


async def test_simulated_gesture_stops_until_the_user_says_it_is_done() -> None:
    """Simulation: the step needing a gesture never turns green by itself (it used to after 3 s)."""
    plan = _only_dimmer()
    runner, _ = _runner(plan, MockBackend(), join_timeout=5)
    await runner.start()
    await runner.migrate()
    await _settle()
    await asyncio.sleep(0.05)  # longer than the simulated join delay
    assert runner.run["status"] == "running" and runner.run["phase"] == "wait_join"
    assert runner.run["wait"]["needs_gesture"] is True
    steps = {s["code"]: s["status"] for s in progress(plan, runner.run)["steps"]}
    assert steps["wait_join"] == "active" and steps["restore"] == "todo"
    assert controls(plan, runner.run)["gesture_done"]["enabled"]
    runner.gesture_done()
    await runner.wait()
    dimmer = plan["items"][plan["order"][2]]
    assert dimmer["state"] == "restored"
    steps = {s["code"]: s for s in progress(plan, runner.run, dimmer["id"])["steps"]}
    assert steps["wait_join"]["proof"] == "simulated"  # shown apart, never as a real detection


async def test_real_gesture_is_proven_by_the_join_only() -> None:
    """Real mode: "done" opens the pairing again, the step stays active until ZHA sees the device."""
    plan = _only_dimmer()
    backend = MockBackend(joins=None)
    runner, _ = _runner(plan, backend, join_timeout=5)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    await _settle()
    runner.gesture_done()
    await _settle()
    dimmer = plan["items"][plan["order"][2]]
    assert dimmer["state"] == "waiting_pairing" and runner.run["status"] == "running"
    assert backend.calls.count(("permit", "Dimmer")) == 2 and runner.run["wait"]["gesture_reported"] is True
    backend.joined.set()
    await runner.wait()
    assert dimmer["state"] == "restored"
    steps = {s["code"]: s for s in progress(plan, runner.run, dimmer["id"])["steps"]}
    assert steps["wait_join"]["proof"] == "detected"


async def test_gesture_done_refused_without_a_gesture_to_wait_for() -> None:
    plan = _plan()
    runner, _ = _runner(plan, MockBackend())
    await runner.start(dry_run=False, confirm="MIGRATE")
    with pytest.raises(RunError) as err:
        runner.gesture_done()
    assert err.value.code == "no_gesture"


async def test_start_preconditions() -> None:
    plan = _plan(low_battery=True)
    plan["backup_id"] = None
    runner, _ = _runner(plan, MockBackend())
    with pytest.raises(RunError, match="backup"):
        await runner.start()
    plan["backup_id"] = "b1"
    with pytest.raises(RunError, match="low_battery"):
        await runner.start()
    plan["acks"]["low_battery"] = True
    with pytest.raises(RunError, match="confirm"):
        await runner.start(dry_run=False)


async def test_an_automation_already_on_the_remote_is_a_conflict_left_to_the_user() -> None:
    """Made by hand before: nothing written in the inner loop, the device ends with rules status conflict
    (adopt / update / replace offered in "Automations of the migrated devices")."""
    plan = _plan()
    set_flags(plan, plan["order"][0], excluded=True)
    set_flags(plan, plan["order"][1], excluded=True)
    backend = MockBackend()
    backend.conflicts = ("hue2zha_b1",)
    backend.rules = {"Dimmer": [{"id": "hue2zha_b1", "alias": "x", "config": {}, "notes": []}]}
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all", step_by_step=True)
    await runner.wait()
    await runner.apply_rules()
    await runner.wait()
    dimmer = plan["items"][plan["order"][2]]
    assert dimmer["state"] == "restored"
    assert dimmer["rules"] == {"status": "conflict", "ids": ["hue2zha_b1"], "conflicts": ["hue2zha_b1"]}
    assert any(e["event"] == "rules_conflict" for e in runner.run["log"])


# --- batches: one confirmation for N devices, then they chain (Thomas: 50 devices = 50 confirmations) -----

async def test_real_batch_chains_every_device_after_a_single_confirmation() -> None:
    plan = _plan()
    backend = MockBackend()
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all")
    assert runner.run["batch"]["ids"] == plan["order"] and runner.run["batch"]["total"] == 3
    await runner.wait()
    assert _states(plan) == ["restored"] * 3 and runner.run["status"] == "done"
    assert [c[1] for c in backend.calls if c[0] == "delete"] == ["Lamp A", "Lamp B", "Dimmer"]
    assert runner.run["batch"] is None
    assert [e["event"] for e in runner.run["log"] if e["event"].startswith("batch")] == ["batch_start", "batch_next", "batch_next", "batch_end"]


async def test_a_batch_needs_the_deletion_confirmed_once() -> None:
    plan = _plan()
    runner, _ = _runner(plan, MockBackend())
    await runner.start(dry_run=False, confirm="MIGRATE")
    with pytest.raises(RunError) as err:
        await runner.migrate(batch="all")
    assert err.value.code == "confirm_remove_required"


async def test_a_single_device_is_a_batch_of_one() -> None:
    plan = _plan()
    runner, _ = _runner(plan, MockBackend())
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="one")
    await runner.wait()
    assert _states(plan) == ["restored", "pending", "pending"] and runner.run["status"] == "ready"
    assert runner.run["batch"] is None


async def test_stop_the_batch_between_two_devices() -> None:
    plan = _plan()
    backend = MockBackend(joins=None)  # the first device waits for its join: time to click Stop
    runner, _ = _runner(plan, backend, join_timeout=5)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all")
    for _ in range(50):
        await asyncio.sleep(0)
    assert controls(plan, runner.run)["batch_stop"]["enabled"] is True
    runner.stop_batch()
    assert runner.run["batch"]["stop"] is True and controls(plan, runner.run)["batch_stop"]["reason"] == "batch_stopping"
    backend.joined.set()
    await runner.wait()
    assert _states(plan) == ["restored", "pending", "pending"]  # the current device is finished, never cut
    assert runner.run["status"] == "ready" and runner.run["batch"] is None
    assert any(e["event"] == "batch_end" and e["detail"] == {"stopped": True, "done": 1} for e in runner.run["log"])


async def test_step_by_step_pauses_at_the_review_and_before_each_device() -> None:
    """t478u: a human in the loop only step by step: the review, and a pause before each device."""
    plan = _plan()
    backend = MockBackend()
    backend.rules = {"Lamp A": [{"id": "hue2zha_a", "alias": "a", "config": {}, "notes": []}]}
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all", step_by_step=True)
    await runner.wait()
    assert runner.run["status"] == "review" and runner.run["batch"] is not None
    steps = {s["code"]: s for s in progress(plan, runner.run)["steps"]}
    assert steps["rules"]["human"] == "review"
    await runner.apply_rules()
    await runner.wait()
    assert _states(plan) == ["restored", "pending", "pending"]
    assert runner.run["status"] == "ready" and runner.run["batch"] is not None  # paused before Lamp B
    assert controls(plan, runner.run)["migrate"]["confirm_remove"] is False  # the batch dialog confirmed it
    await runner.migrate()
    await runner.wait()
    assert _states(plan) == ["restored", "restored", "pending"] and runner.run["status"] == "ready"
    await runner.migrate()
    await runner.wait()
    assert _states(plan) == ["restored"] * 3 and runner.run["status"] == "done"
    assert runner.run["last_batch"]["step_by_step"] is True


def _audited(pid: str, status: str, *, diff: bool = False, missing: tuple = (), hand: str | None = None) -> dict:
    autos = [{"id": hand or pid, "alias": f"{pid} existing", "same_id": hand is None}] if status in ("conflict", "identical", "different") else []
    return {"id": pid, "alias": f"Hue → ZHA: {pid}", "config": {}, "notes": [],
            "audit": {"id": pid, "status": status, "automations": autos, "config_diff": [{"x": 1}] if diff else [],
                      "helpers": {"present": [], "mapped": {}, "missing": list(missing)}}}


async def test_batch_applies_the_automations_with_safe_defaults_without_pausing() -> None:
    """t478u: no review in a normal batch. New: created; one that already matches: adopted; a hand-made
    or edited one that differs: kept as is (never replaced, never disabled) and reported."""
    plan = _plan()
    backend = MockBackend()
    backend.rules = {"Lamp A": [_audited("new", "missing"), _audited("same", "identical"),
                                _audited("hand_same", "conflict", hand="my_button"),
                                _audited("hand_diff", "conflict", diff=True, hand="my_remote"),
                                _audited("edited", "different", diff=True),
                                _audited("no_helper", "missing", missing=("input_number.x",))]}
    runner, events = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all")
    await runner.wait()
    assert "review" not in {e["run"]["status"] for e in events}
    assert _states(plan) == ["restored"] * 3 and runner.run["status"] == "done"
    assert backend.modes == {"same": "adopt", "hand_same": "adopt", "hand_diff": "keep", "edited": "keep", "no_helper": "keep"}
    assert not {"update", "replace"} & set(backend.modes.values())
    lamp = _first(plan)
    assert lamp["rules"]["status"] == "conflict" and lamp["rules"]["auto"] is True
    assert plan["adopted"] == {"same": "same", "hand_same": "my_button"}
    recap = runner.run["last_batch"]
    assert recap["step_by_step"] is False and recap["total"] == 3 and recap["done"] == 3
    assert [r["id"] for r in recap["rules"]["created"]] == ["new"]
    assert [r["id"] for r in recap["rules"]["adopted"]] == ["same", "hand_same"]
    assert {r["id"]: r["reason"] for r in recap["rules"]["left"]} == {"hand_diff": "conflict", "edited": "different", "no_helper": "helpers_missing"}
    assert all(r["device"] == "Lamp A" for k in ("created", "adopted", "left") for r in recap["rules"][k])
    steps = {s["code"]: s for s in progress(plan, runner.run, plan["order"][2])["steps"]}
    assert steps["rules"]["human"] is None and steps["wait_join"]["human"] == "gesture"  # the gesture still blocks


async def test_a_new_batch_clears_the_previous_recap() -> None:
    plan = _plan()
    runner, _ = _runner(plan, MockBackend())
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="one")
    await runner.wait()
    assert runner.run["last_batch"]["total"] == 1
    await runner.migrate(confirm_remove=True, batch="all")
    assert runner.run["last_batch"] is None
    await runner.wait()
    assert runner.run["last_batch"]["total"] == 2


async def test_no_batch_no_stop_button() -> None:
    plan = _plan()
    runner, _ = _runner(plan, MockBackend())
    assert controls(plan, runner.run)["batch_stop"] == {"enabled": False, "reason": "no_batch"}


# --- t473u: after a one-room batch, another room: Start greyed (real HA state: reason low_battery_ack) ------

def _two_rooms(low_battery_in_b: bool) -> dict:
    h = HueHome()
    h.light("Lamp A", "Séjour")
    h.light("Lamp K", "Cuisine")
    h.dimmer("Dimmer K", "Cuisine", battery=2 if low_battery_in_b else 80)
    plan = build_plan([{"entry_id": "e", "title": "Hue", "norm": normalize(h.resources), "ha": {}}])
    plan["backup_id"] = "b1"
    return plan


@pytest.mark.parametrize("low_battery", [False, True])
async def test_after_a_one_room_batch_another_room_can_be_started(low_battery: bool) -> None:
    from custom_components.hue2zha.plan import only_room

    plan = _two_rooms(low_battery)
    only_room(plan, "Séjour")
    runner, _ = _runner(plan, MockBackend())
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all")
    await runner.wait()
    assert runner.run["status"] == "done" and runner.run["batch"] is None and runner.run["wait"] is None
    only_room(plan, "Cuisine")
    start = controls(plan, runner.run)["start"]
    if not low_battery:
        assert start == {"enabled": True, "reason": None}
        return
    # the only refusal left is the low-battery confirmation, with the devices that need it (shown by the panel)
    dimmer = next(i for i, it in plan["items"].items() if it["name"] == "Dimmer K")
    assert start == {"enabled": False, "reason": "low_battery_ack", "items": [dimmer], "threshold": 5}
    plan["acks"]["low_battery"] = True
    assert controls(plan, runner.run)["start"]["enabled"] is True
    await runner.start(dry_run=False, confirm="MIGRATE")
    assert runner.run["status"] == "ready" and runner.run["current"] in {i for i, it in plan["items"].items() if it["room"] == "Cuisine"}


# --- t480u: a reset Hue bulb comes back on when it joins ZHA: put back the state it had before the DELETE ------

async def test_the_light_state_before_the_deletion_is_put_back_after_the_join() -> None:
    plan = _plan()
    backend = MockBackend()
    backend.light_states = {"Lamp A": {"on": False}, "Lamp B": {"on": True, "brightness": 128, "color_temp_kelvin": 2700}}
    runner, _ = _runner(plan, backend)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True, batch="all")
    await runner.wait()
    a, b = (plan["items"][i] for i in plan["order"][:2])
    assert a["pre_state"] == {"on": False} and b["pre_state"]["brightness"] == 128
    names = [c for c in backend.calls if c[1] == "Lamp A"]
    assert names.index(("light_state", "Lamp A")) < names.index(("delete", "Lamp A"))  # read before the DELETE
    assert names.index(("restore", "Lamp A")) < names.index(("restore_light", "Lamp A")) < names.index(("settings", "Lamp A"))
    assert a["light_restore"] == {"restored": {"on": False}}


async def test_a_resumed_device_keeps_the_state_read_before_its_deletion() -> None:
    plan = _plan()
    set_flags(plan, plan["order"][1], excluded=True)
    set_flags(plan, plan["order"][2], excluded=True)
    backend = MockBackend(joins=False)
    backend.light_states = {"Lamp A": {"on": False}}
    runner, _ = _runner(plan, backend, join_timeout=0.05)
    await runner.start(dry_run=False, confirm="MIGRATE")
    await runner.migrate(confirm_remove=True)
    await runner.wait()
    assert runner.run["status"] == "timeout"
    backend.light_states = {"Lamp A": {"on": True}}  # the reset bulb is on now: never read again
    backend.joins = True
    await runner.migrate()
    await runner.wait()
    assert _first(plan)["pre_state"] == {"on": False}
    assert [c for c in backend.calls if c[0] == "light_state"] == [("light_state", "Lamp A")]
