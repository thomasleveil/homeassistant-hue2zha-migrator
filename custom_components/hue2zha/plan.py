"""Migration plan: generation, user edits and the per-device state machine.

Pure module (no Home Assistant import). A plan is a JSON-serialisable dict so it can be
stored as is in .storage and sent to the panel.
"""

from __future__ import annotations

import copy
import functools
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any, Concatenate, NamedTuple, cast

from .devices import MANUAL_PAIRING, REGISTRY, green_power_ieee, is_hue
from .domain import (  # the state sets are importable from here too
    EDITABLE,
    IN_PROGRESS,
    MIGRATED,
    TERMINAL,
    HistoryEntry,
    Plan,
    PlanItem,
    Step,
)
from .icons import icon_for

PLAN_VERSION = 1
LOW_BATTERY_THRESHOLD = 5  # one threshold for every device type (t475u)
ROUTER_CATEGORIES = {"light", "plug", "router_other"}
GREEN_POWER_CATEGORIES = {"green_power", "hue_tap"}  # no battery, no IEEE: last of their room

STATES = ("pending", "backup_done", "removing_from_hue", "waiting_pairing", "joined_zha", "configured",
          "restored", "failed", "skipped")
TRANSITIONS: dict[str, set[str]] = {
    "pending": {"backup_done", "skipped", "failed"},
    "backup_done": {"removing_from_hue", "skipped", "failed"},
    "removing_from_hue": {"waiting_pairing", "failed"},
    "waiting_pairing": {"joined_zha", "skipped", "failed"},
    "joined_zha": {"configured", "failed"},  # configured: name, area, entity IDs and settings restored
    "configured": {"restored", "failed"},  # restored: automations reviewed (created or left for later), verified
    "restored": set(),
    "failed": {"pending", "skipped"},  # skipped: the user gives up on it (state left to check by hand)
    "skipped": {"pending"},
}
# zigbee_connectivity statuses of a device the bridge cannot talk to (anything but "connected")
UNREACHABLE = {"connectivity_issue", "disconnected", "unidirectional_incoming"}


class PlanError(ValueError):
    """Invalid edit of the plan."""

    code = "plan_error"


class InvalidTransition(PlanError):
    """State change not allowed by TRANSITIONS."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def transition(item: PlanItem, state: str, *, now: str | None = None, error: str | None = None,
               note: str | None = None) -> PlanItem:
    if state not in TRANSITIONS.get(item["state"], set()):
        raise InvalidTransition(f"{item['id']}: {item['state']} -> {state}")
    item["state"] = state
    item["error"] = error if state == "failed" else None
    entry: HistoryEntry = {"state": state, "at": now or _now()}
    if note:
        entry["note"] = note
    if error:
        entry["error"] = error
    item["history"].append(entry)
    return item


# --- generation -----------------------------------------------------------------------------------

def _is_hue(dev: dict) -> bool:
    return is_hue(dev.get("manufacturer"))


def _category(dev: dict) -> str:
    """Plan category of a normalized device: that of its family (devices/)."""
    return REGISTRY.profile_for(dev).category


def _pairing(dev: dict, category: str) -> dict:
    return REGISTRY.pairing(category, hue=_is_hue(dev)).as_dict()


def _low_battery(dev: dict, threshold: int) -> bool:
    bat = dev.get("battery") or {}
    if not bat:
        return False
    level = bat.get("battery_level")
    if level is not None:
        return level < threshold
    # no level reported: fall back on the Hue state
    return bat.get("battery_state") in ("low", "critical")


def _steps(dev: dict, item: dict, norm: dict, title: str, ha: dict | None) -> list[Step]:
    steps: list[Step] = [
        {"code": "check_backup", "params": {}},
        {"code": "remove_from_hue", "params": {"bridge": title}},
        {"code": "pairing", "params": dict(item["pairing"])},
        {"code": "wait_join", "params": {"mac": dev["mac"]}},
    ]
    if ha:
        steps.append({"code": "restore", "params": {
            "name": ha.get("name"), "area": ha.get("area"), "entity_ids": list(ha.get("entity_ids") or [])}})
    sw = next((s for s in norm.get("switches", []) if s["device"] == dev["id"] and s.get("behavior")), None)
    if sw:
        steps.append({"code": "recreate_buttons", "params": {
            "behavior": sw["behavior"]["name"],
            "buttons": [{"control_id": b["control_id"], "where": [w["name"] for w in b["where"]],
                         "events": {k: v["type"] for k, v in b["events"].items()}} for b in sw["buttons"]]}})
    motion = [m["name"] for m in norm.get("motion_behaviors", []) if dev["id"] in m.get("source_devices", [])]
    if motion:
        steps.append({"code": "recreate_motion", "params": {"behaviors": motion}})
    lights = set(dev.get("lights") or [])
    scenes = sorted({s["name"] for s in norm.get("scenes", []) if lights & {a["light"] for a in s["actions"]}})
    if scenes:
        steps.append({"code": "recreate_scenes", "params": {"scenes": scenes}})
    if ha and (ha.get("automations") or ha.get("scripts")):
        steps.append({"code": "review_automations", "params": {
            "automations": list(ha.get("automations") or []), "scripts": list(ha.get("scripts") or [])}})
    return steps


def _item(bridge: dict, dev: dict, zha_macs: set[str], threshold: int) -> PlanItem:
    mac = (dev.get("mac") or dev.get("zgp_source_id") or "").lower() or None
    ha = (bridge.get("ha") or {}).get(mac) if mac else None
    category = _category(dev)
    item: dict[str, Any] = {
        "id": f"{bridge['entry_id']}:{dev['id']}", "bridge": bridge["entry_id"], "bridge_title": bridge["title"],
        "hue_device_id": dev["id"], "mac": mac, "name": dev.get("name"), "model_id": dev.get("model_id"),
        "product_name": dev.get("product_name"), "manufacturer": dev.get("manufacturer"),
        "room": dev.get("room"), "role": dev["role"], "category": category,
        "battery": (dev.get("battery") or {}).get("battery_level"),
        "battery_state": (dev.get("battery") or {}).get("battery_state"),
        "ha": ha, "excluded": False, "exclusion_reason": None, "keep_last": False,
        "warnings": [], "state": "pending", "error": None, "history": [],
        "pairing": _pairing(dev, category),
        "icon": icon_for(dev.get("model_id"), dev.get("archetype"), category),
        "settings": {"powerup": dev.get("powerup"), "motion_sensitivity": dev.get("motion_sensitivity")},
    }
    item["needs_user_action"] = item["pairing"]["method"] in MANUAL_PAIRING
    if category == "green_power":
        item["excluded"], item["exclusion_reason"] = True, "green_power_not_handled"
    elif category == "hue_tap":
        # opt-in: it needs ZHA on one of its channels and is not validated on a real Tap. A source id outside the
        # range of the ZHA quirk (or not read as expected) would join with no button entity: kept out.
        switch = REGISTRY.green_power_switch(dev.get("model_id"))
        covered = bool(switch and switch.covers(dev.get("zgp_source_id")))
        item["excluded"], item["exclusion_reason"] = True, "hue_tap_opt_in" if covered else "hue_tap_unrecognized"
        if covered:
            item["mac"] = green_power_ieee(dev.get("zgp_source_id"))  # the address ZHA registers it under
    elif mac and mac in zha_macs:
        item["excluded"], item["exclusion_reason"] = True, "already_in_zha"
    if item["excluded"]:
        item["state"] = "skipped"
    if _low_battery(dev, threshold):
        item["warnings"].append("low_battery")
    if dev.get("zigbee_status") in UNREACHABLE:  # one warning: the bridge cannot reset what it cannot reach
        item["warnings"].append("connectivity_issue")
    if not ha and category not in GREEN_POWER_CATEGORIES:
        item["warnings"].append("no_ha_device")
    item["steps"] = _steps(dev, item, bridge["norm"], bridge["title"], ha)
    return cast(PlanItem, item)  # built key by key above: every PlanItem key is set


def build_plan(bridges: list[dict], *, coordinator_area: str | None = None, zha_macs=(),
               low_battery_threshold: int = LOW_BATTERY_THRESHOLD, now: str | None = None) -> Plan:
    """Default plan: rooms from the coordinator's outwards, routers then battery devices per room.

    bridges: [{"entry_id", "title", "norm": normalize(...), "ha": {mac: ha_view}}]
    """
    zha = {m.lower() for m in zha_macs}
    items: list[PlanItem] = []
    for bridge in bridges:
        for dev in bridge["norm"]["devices"]:
            if dev["role"] in ("bridge", "non_zigbee"):
                continue
            items.append(_item(bridge, dev, zha, low_battery_threshold))

    routers: dict[str | None, int] = {}
    for it in items:
        routers.setdefault(it["room"], 0)
        routers[it["room"]] += it["category"] in ROUTER_CATEGORIES
    coord = (coordinator_area or "").casefold()
    room_order = sorted(routers, key=lambda r: (r is None, (r or "").casefold() != coord or not coord,
                                                -routers[r], (r or "").casefold()))
    rank = {r: i for i, r in enumerate(room_order)}

    def kind(it: PlanItem) -> int:
        if it["category"] in ROUTER_CATEGORIES:
            return 0
        return 2 if it["category"] in GREEN_POWER_CATEGORIES else 1

    items.sort(key=lambda it: (rank[it["room"]], kind(it), (it["name"] or "").casefold(), it["id"]))
    return {
        "version": PLAN_VERSION, "created_at": now or _now(), "backup_id": None,
        "acks": {"low_battery": False}, "room_order": room_order,
        "order": [it["id"] for it in items], "items": {it["id"]: it for it in items},
    }


# --- user edits -----------------------------------------------------------------------------------

def execution_order(plan: Plan) -> list[str]:
    """Ids to migrate, in order: the plan order with "keep last" items moved to the end."""
    ids = [i for i in plan["order"] if not plan["items"][i]["excluded"]]
    return [i for i in ids if not plan["items"][i]["keep_last"]] + [i for i in ids if plan["items"][i]["keep_last"]]


class Split(NamedTuple):
    """Hue device ids, for the automations generated from the backup."""

    migrated: set[str]  # in ZHA (configured or restored), plus the devices about to finish
    remaining: set[str]  # still to migrate after those: their Hue side stays as it is


def split_migrated(plan: Plan, finishing: Iterable[str] = ()) -> Split:
    """Which devices count as migrated and which are still to come, once the items `finishing` are done.

    One answer for the simulation, the real run (finishing: the current device) and the batch helpers
    (finishing: the whole queue). A device in "configured" other than one finishing is in both sets:
    MIGRATED holds it, TERMINAL does not (only the current device is ever in that state).
    """
    done = set(finishing)
    items = plan["items"]
    migrated = {it["hue_device_id"] for it in items.values() if it["state"] in MIGRATED or it["id"] in done}
    remaining = {items[i]["hue_device_id"] for i in execution_order(plan)
                 if items[i]["state"] not in TERMINAL and i not in done}
    return Split(migrated, remaining)


def to_migrate(plan: Plan) -> list[str]:
    """Execution order without the devices already finished (migrated or skipped)."""
    return [i for i in execution_order(plan) if plan["items"][i]["state"] not in TERMINAL]


def low_battery_items(plan: Plan) -> list[str]:
    """Devices to migrate whose battery is low: the reason why Start asks for the confirmation."""
    return [i for i in execution_order(plan) if "low_battery" in plan["items"][i]["warnings"]]


def requires_low_battery_ack(plan: Plan) -> bool:
    return bool(low_battery_items(plan))


def _editable(plan: Plan, item_id: str) -> PlanItem:
    if item_id not in plan["items"]:
        raise PlanError(f"unknown item {item_id}")
    item = plan["items"][item_id]
    if item["state"] not in EDITABLE:
        raise PlanError(f"{item_id} already started ({item['state']})")
    return item


def _keeps_current[**P, R](edit: Callable[Concatenate[Plan, P], R]) -> Callable[Concatenate[Plan, P], R]:
    """Plan edit that may bring a device back into the queue: nothing is put ahead of a device in progress.

    The device a run has begun on (backup done ... configured, or failed) is the current one, the first of
    the queue, and the run, its review and its retry all act on "the current device". An edit that would make
    another device current (including one skipped earlier, taking "keep last" off one) is tried on a copy
    and refused whole: the plan is never left half edited. With nothing in progress, the edit is free.
    (move and reorder need no such check: they refuse to change the position of a started device.)
    """

    @functools.wraps(edit)
    def guarded(plan: Plan, *args: P.args, **kwargs: P.kwargs) -> R:
        current = next(iter(to_migrate(plan)), None)
        if current is None or plan["items"][current]["state"] not in IN_PROGRESS:
            return edit(plan, *args, **kwargs)
        trial = copy.deepcopy(plan)
        edit(trial, *args, **kwargs)  # an edit refused for another reason raises here, before any change
        if next(iter(to_migrate(trial)), None) != current:
            raise PlanError(f"{plan['items'][current]['name']!r} is being migrated: finish or skip it first, "
                            "no device can be placed ahead of it")
        return edit(plan, *args, **kwargs)

    return guarded


def reorder(plan: Plan, order: list[str]) -> Plan:
    if len(order) != len(plan["order"]) or set(order) != set(plan["order"]):
        raise PlanError("order must be a permutation of the plan items")
    for old, new in zip(plan["order"], order, strict=True):
        if old != new:
            _editable(plan, old)
            _editable(plan, new)
    plan["order"] = list(order)
    return plan


def move(plan: Plan, item_id: str, delta: int) -> Plan:
    _editable(plan, item_id)
    order = plan["order"]
    i = order.index(item_id)
    j = max(0, min(len(order) - 1, i + delta))
    new = order[:i] + order[i + 1:]
    new.insert(j, item_id)
    return reorder(plan, new)


@_keeps_current
def set_flags(plan: Plan, item_id: str, *, excluded: bool | None = None, keep_last: bool | None = None) -> Plan:
    return _set_flags(plan, item_id, excluded=excluded, keep_last=keep_last)


def _set_flags(plan: Plan, item_id: str, *, excluded: bool | None = None, keep_last: bool | None = None) -> Plan:
    item = _editable(plan, item_id)
    if excluded is False and item["exclusion_reason"] in LOCKED_OUT:
        raise PlanError(f"{item['name']!r} cannot be migrated by hue2zha ({item['exclusion_reason']})")
    if keep_last is not None:
        item["keep_last"] = bool(keep_last)
    if excluded is not None:
        item["excluded"] = bool(excluded)
        if excluded and item["state"] == "pending":
            transition(item, "skipped", note="excluded by user")
            item["exclusion_reason"] = "hue_tap_opt_in" if item.get("category") == "hue_tap" else "user"
        elif not excluded and item["state"] == "skipped":
            transition(item, "pending", note="included by user")
            item["exclusion_reason"] = None
            item.pop("orphan", None)  # back in the queue: paired again, the bridge no longer has it
    return plan


# --- per-room selection ---------------------------------------------------------------------------

# Green Power devices hue2zha does not migrate; "green_power_unsupported": plans stored by 0.9.2 and earlier.
LOCKED_OUT = {"green_power_not_handled", "hue_tap_unrecognized", "green_power_unsupported"}
AUTO_EXCLUSIONS = LOCKED_OUT | {"already_in_zha"}
OPT_IN = {"hue_tap_opt_in"}  # excluded until the user includes this very device: room selections leave it out


def _selectable(item: PlanItem) -> bool:
    """The user may include/exclude it: not started, and not excluded automatically."""
    return item["state"] in EDITABLE and item["exclusion_reason"] not in AUTO_EXCLUSIONS


def _in_room_selection(item: PlanItem) -> bool:
    """A room's "select all" acts on it: selectable, and not an opt-in device the user has not chosen."""
    return _selectable(item) and not (item["excluded"] and item["exclusion_reason"] in OPT_IN)


def _rooms_in_order(plan: Plan) -> list[str | None]:
    rooms = list(plan.get("room_order") or [])
    for item_id in plan["order"]:
        room = plan["items"][item_id]["room"]
        if room not in rooms:
            rooms.append(room)
    return rooms


def room_summary(plan: Plan) -> list[dict[str, Any]]:
    """Per room: counters and the state of its "select all" box (all / none / mixed / locked)."""
    summary = []
    for room in _rooms_in_order(plan):
        items = [plan["items"][i] for i in plan["order"] if plan["items"][i]["room"] == room]
        if not items:
            continue
        selectable = [it for it in items if _in_room_selection(it)]
        chosen = sum(not it["excluded"] for it in selectable)
        selection = ("locked" if not selectable else "all" if chosen == len(selectable)
                     else "none" if chosen == 0 else "mixed")
        summary.append({
            "room": room, "total": len(items), "included": sum(not it["excluded"] for it in items),
            "eligible": len(selectable), "locked": sum(it["state"] not in EDITABLE for it in items),
            # excluded without the user's choice: auto exclusions, and opt-in devices not chosen
            "auto_excluded": sum(it["exclusion_reason"] in AUTO_EXCLUSIONS | OPT_IN for it in items),
            "selection": selection,
        })
    return summary


def _room_ids(plan: Plan, room: str | None) -> list[str]:
    ids = [i for i in plan["order"] if plan["items"][i]["room"] == room]
    if not ids:
        raise PlanError(f"unknown room {room!r}")
    return ids


def _apply(plan: Plan, ids: list[str], *, excluded: bool) -> list[str]:
    changed = []
    for item_id in ids:
        item = plan["items"][item_id]
        # a device skipped during the run is "skipped" without being excluded: including puts it back too
        if _in_room_selection(item) and (item["excluded"] != excluded or (not excluded and item["state"] == "skipped")):
            _set_flags(plan, item_id, excluded=excluded)
            changed.append(item_id)
    return changed


@_keeps_current
def set_room(plan: Plan, room: str | None, *, included: bool) -> list[str]:
    """Include or exclude every selectable device of a room. Returns the ids that changed."""
    ids = _room_ids(plan, room)
    if not any(_in_room_selection(plan["items"][i]) for i in ids):
        raise PlanError(f"no device of room {room!r} can be changed (started or excluded automatically)")
    return _apply(plan, ids, excluded=not included)


@_keeps_current
def only_room(plan: Plan, room: str | None) -> list[str]:
    """Migrate only this room: include its selectable devices, exclude every other selectable device."""
    ids = _room_ids(plan, room)
    if not any(_in_room_selection(plan["items"][i]) for i in ids):
        raise PlanError(f"no device of room {room!r} can be migrated (started or excluded automatically)")
    others = [i for i in plan["order"] if plan["items"][i]["room"] != room]
    return _apply(plan, ids, excluded=False) + _apply(plan, others, excluded=True)
