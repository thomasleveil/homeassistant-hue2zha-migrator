"""The data of a migration: the plan, its items, the run. Read this to know which keys exist.

Pure module (no Home Assistant import). These are TypedDicts, not classes: the dicts are stored as JSON in
.storage/hue2zha, sent to the panel as they are and deep-copied for a simulation, so their runtime shape
is plain dict. A key marked NotRequired appears only once the step that writes it has run.
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict

# --- item states (the state machine itself is plan.TRANSITIONS) ---------------------------------------

TERMINAL = frozenset({"restored", "skipped"})  # the queue is done with it (migrated, or given up)
EDITABLE = frozenset({"pending", "skipped"})  # not started: the user may reorder, include or exclude it
# a real run has begun on it: between "backup done" and "restored", failed included
IN_PROGRESS = frozenset({"backup_done", "removing_from_hue", "waiting_pairing", "joined_zha", "configured",
                         "failed"})
MIGRATED = frozenset({"configured", "restored"})  # in ZHA with its name, area and settings back


class HistoryEntry(TypedDict):
    """One state change of an item (plan.transition)."""

    state: str
    at: NotRequired[str]  # ISO time; absent on the entries written by the 0.3 simulation clean-up
    note: NotRequired[str]
    error: NotRequired[str]


class Step(TypedDict):
    """One line of the device's checklist shown in the panel (code + params for the translation)."""

    code: str
    params: dict[str, Any]


class Pairing(TypedDict):
    """How the device is reset and paired (devices.Pairing.as_dict)."""

    method: str
    fallback: list[str]


class ItemSettings(TypedDict):
    """Device settings read from the bridge, written again once in ZHA."""

    powerup: dict[str, Any] | None
    motion_sensitivity: Any


class HaView(TypedDict, total=False):
    """The Home Assistant device of the Hue device (ha.ha_device_view, detailed)."""

    device_id: str
    name: str | None
    area: str | None
    entity_ids: list[str]
    automations: list[str]
    scripts: list[str]
    entities: list[dict[str, Any]]


class Issue(TypedDict):
    """Something the restore left undone (issues.collect). `code` says which keys come with it."""

    code: str
    ids: NotRequired[list[str]]  # entity_ids_manual, rules_not_loaded
    pairs: NotRequired[list[Any]]  # entity_id_conflicts
    expected: NotRequired[str | None]  # name_not_applied, area_not_applied
    error: NotRequired[str]  # light_state_not_restored, settings_failed
    names: NotRequired[list[str]]  # settings_mismatch


class AutoResult(TypedDict):
    """Outcome of one generated automation applied without a review (runner._auto_rules)."""

    id: str
    alias: str | None
    outcome: str  # created | adopted | conflict | different | helpers_missing | not_loaded
    existing: str | None  # the automation already in Home Assistant it was matched with


class ItemRules(TypedDict):
    """The generated automations of a migrated device."""

    status: str  # none | created | conflict | later
    ids: list[str]
    conflicts: NotRequired[list[str]]  # ids left as is: another automation already fires on the remote
    not_loaded: NotRequired[list[str]]  # written, then rejected by Home Assistant at the reload
    auto: NotRequired[bool]  # applied with the safe defaults, without a review
    auto_results: NotRequired[list[AutoResult]]


class PlanItem(TypedDict):
    """One device to migrate, keyed "<bridge entry id>:<hue device id>"."""

    id: str
    bridge: str  # Hue config entry id
    bridge_title: str
    hue_device_id: str
    mac: str | None  # IEEE, lower case; a Green Power device: its source id, which is its ZHA address
    name: str | None
    model_id: str | None
    product_name: str | None
    manufacturer: str | None
    room: str | None
    role: str
    category: str  # family category (devices/): light, plug, switch, motion, green_power...
    battery: int | None
    battery_state: str | None
    ha: HaView | None
    excluded: bool
    # user | already_in_zha | hue_tap_opt_in | hue_tap_unrecognized | green_power_not_handled
    # (green_power_unsupported: plans stored by 0.9.2 and earlier)
    exclusion_reason: str | None
    keep_last: bool  # moved to the end of the execution order
    warnings: list[str]  # low_battery, connectivity_issue, no_ha_device
    state: str  # one of plan.STATES
    error: str | None  # set only in "failed"
    history: list[HistoryEntry]
    pairing: Pairing
    icon: str | None
    settings: ItemSettings
    needs_user_action: bool  # pairing needs a physical gesture
    steps: list[Step]
    # written by the run
    removed_from_hue: NotRequired[bool]  # deleted from the bridge (or found absent): never undone
    join_proof: NotRequired[str]  # "detected" (real) or "simulated": the device was seen in ZHA
    pre_state: NotRequired[dict[str, Any] | None]  # light state read before the DELETE, put back after the join
    failed_step: NotRequired[str]  # runner.STEPS code where it failed
    error_code: NotRequired[str | None]  # the failing error's code, for the panel's message
    orphan: NotRequired[bool]  # skipped after its deletion from Hue, never in ZHA: in neither network
    restore_result: NotRequired[Any]  # backend.restore: renames, manual ids, conflicts
    light_restore: NotRequired[Any]  # backend.restore_light (an "error" key: to try again)
    settings_result: NotRequired[Any]  # backend.apply_settings (an "error" key: failed)
    verify_result: NotRequired[Any]  # backend.verify
    rules: NotRequired[ItemRules]
    issues: NotRequired[list[Issue]]  # what the restore left undone (issues.collect)


class PlanAcks(TypedDict):
    low_battery: bool  # the user accepted to migrate devices whose battery is low


class Plan(TypedDict):
    version: int
    created_at: str
    backup_id: str | None  # the reference backup: automations and checks are generated from it
    acks: PlanAcks
    room_order: list[str | None]
    order: list[str]  # item ids in the user's order (keep_last applied by plan.execution_order)
    items: dict[str, PlanItem]
    source: NotRequired[str]  # bridge | backup: where the plan was generated from
    adopted: NotRequired[dict[str, str]]  # proposal id -> id of the automation already in HA kept for it


# --- run --------------------------------------------------------------------------------------------

class LogEntry(TypedDict):
    """One line of the run log (runner._log), capped at runner.LOG_MAX."""

    at: str
    event: str
    item: NotRequired[str]
    name: NotRequired[str | None]
    state: NotRequired[str]
    detail: NotRequired[Any]


class Batch(TypedDict):
    """Devices confirmed once at the batch click, chained without asking again."""

    ids: list[str]
    total: int
    stop: bool  # "stop after the current device" requested
    mode: str  # all | one
    step: bool  # step by step: a pause before each device and at each review


class Wait(TypedDict):
    """The pairing wait of the current device."""

    started_at: str
    timeout: float
    deadline: str
    needs_gesture: bool
    gesture_reported: bool
    stopped: NotRequired[bool]  # set when the wait ended: stopped by the user (True) or timed out


class RecapRules(TypedDict):
    created: list[dict[str, Any]]
    adopted: list[dict[str, Any]]
    left: list[dict[str, Any]]


class RecapIssues(TypedDict):
    device: str | None
    id: str
    issues: list[Issue]


class BatchRecap(TypedDict):
    """End of a batch (runner._recap)."""

    total: int
    done: int
    stopped: bool
    step_by_step: bool
    rules: RecapRules
    issues: list[RecapIssues]


class Run(TypedDict):
    # idle -> ready -> running -> ready ... -> done; stops: timeout, failed, review
    status: str
    dry_run: bool
    current: str | None  # item id the run is on
    log: list[LogEntry]
    phase: str | None  # runner.STEPS code being executed
    wait: Wait | None
    batch: Batch | None
    review: list[dict[str, Any]] | None  # generated automations waiting for the user's review
    last_batch: BatchRecap | None
    run_id: NotRequired[str]
    paused_reason: NotRequired[str | None]  # "restart": Home Assistant stopped during the run
    step_by_step: NotRequired[bool]
