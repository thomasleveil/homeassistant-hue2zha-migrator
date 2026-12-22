"""Operation log: one JSON object per line in <config>/hue2zha/logs/hue2zha.jsonl (rotated).

Every websocket command, runner event, backend step and Hue bridge / ZHA call is recorded with
an ISO timestamp, the run id, the device, the step, its input/output, its duration and, on error,
the exception and its traceback. Secrets are masked before writing (see `scrub`). Writing happens
in a background thread so the event loop never blocks on the disk.
"""

from __future__ import annotations

import json
import platform
import queue
import re
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

LOG_DIR = "logs"
LOG_NAME = "hue2zha.jsonl"
MAX_BYTES = 2_000_000
BACKUP_COUNT = 5
MAX_STR = 4000
SECRET_KEYS = re.compile(r"(api[_-]?key|application[_-]?key|token|password|secret|authorization|username|cookie)",
                         re.IGNORECASE)
V1_KEY_IN_URL = re.compile(r"/api/[A-Za-z0-9_-]{16,}")
PACKAGES = ("aiohue", "zha", "zigpy", "bellows", "zigpy-znp", "zigpy-deconz", "zigpy-xbee", "zigpy-zigate")


def scrub(value: Any, depth: int = 0) -> Any:
    """Copy of value with secret fields masked, v1 keys removed from URLs and long strings cut."""
    if depth > 12:
        return "…"
    if isinstance(value, dict):
        return {str(k): "***" if SECRET_KEYS.search(str(k)) else scrub(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        out = [scrub(v, depth + 1) for v in items[:200]]
        return out + [f"… {len(items) - 200} more"] if len(items) > 200 else out
    if isinstance(value, str):
        value = V1_KEY_IN_URL.sub("/api/***", value)
        return value if len(value) <= MAX_STR else value[:MAX_STR] + "…"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return scrub(repr(value), depth + 1)


def device_ref(item: dict | None) -> dict | None:
    if not item:
        return None
    return {k: item.get(k) for k in ("id", "name", "room", "mac", "model_id", "state") if k in item}


def summarize(result: Any) -> Any:
    """Small description of a result: counts for lists, keys for big dicts."""
    if isinstance(result, list):
        return {"items": len(result)}
    if isinstance(result, dict) and len(json.dumps(result, default=str)) > MAX_STR:
        return {"keys": sorted(result)[:50]}
    return result


class OpLog:
    def __init__(self, directory: Path | str, *, max_bytes: int = MAX_BYTES, backup_count: int = BACKUP_COUNT,
                 session: str | None = None) -> None:
        self.directory = Path(directory)
        self.path = self.directory / LOG_NAME
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.session = session or uuid.uuid4().hex[:12]
        self._queue: queue.Queue = queue.Queue()
        self._seq = 0
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # --- lifecycle --------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread:
            return
        self._thread = threading.Thread(target=self._worker, name="hue2zha-oplog", daemon=True)
        self._thread.start()

    def flush(self, timeout: float = 5.0) -> None:
        """Wait until every queued entry is on disk (blocking: call it from an executor in HA)."""
        if not self._thread:
            return
        done = threading.Event()
        self._queue.put(done)
        done.wait(timeout)

    def stop(self) -> None:
        if self._thread:
            self._queue.put(None)
            self._thread.join(5)
            self._thread = None

    def files(self) -> list[Path]:
        return sorted(self.directory.glob(f"{LOG_NAME}*"))

    # --- writing ----------------------------------------------------------------------------------
    def log(self, op: str, **fields: Any) -> None:
        with self._lock:
            self._seq += 1
            seq = self._seq
        entry = {"ts": datetime.now(UTC).isoformat(), "session": self.session, "seq": seq, "op": op,
                 "level": fields.pop("level", "info")}
        entry |= {k: v for k, v in fields.items() if v is not None}
        try:
            line = json.dumps(scrub(entry), ensure_ascii=False, default=str)
        except (TypeError, ValueError) as err:  # never let logging break an operation
            line = json.dumps({"ts": entry["ts"], "op": op, "level": "error", "error": f"unserializable: {err}"})
        if self._thread:
            self._queue.put(line)

    @contextmanager
    def timed(self, op: str, **fields: Any):
        """Log one operation with its duration; `out` receives output fields set by the caller."""
        out: dict[str, Any] = {}
        start = time.monotonic()
        try:
            yield out
        except BaseException as err:
            self.log(op, **(fields | out | {"ok": False, "level": "error", "duration_ms": _ms(start),
                                            "error": f"{type(err).__name__}: {err}",
                                            "traceback": traceback.format_exc()}))
            raise
        self.log(op, **({"ok": True} | fields | out | {"duration_ms": _ms(start)}))

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            if isinstance(item, threading.Event):
                item.set()
                continue
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                data = (item + "\n").encode()
                if self.path.exists() and self.path.stat().st_size + len(data) > self.max_bytes:
                    self._rotate()
                with self.path.open("ab") as fh:
                    fh.write(data)
            except OSError:
                pass  # a full or read-only disk must not break the migration

    def _rotate(self) -> None:
        last = self.path.with_name(f"{LOG_NAME}.{self.backup_count}")
        last.unlink(missing_ok=True)
        for i in range(self.backup_count - 1, 0, -1):
            src = self.path.with_name(f"{LOG_NAME}.{i}")
            if src.exists():
                src.rename(self.path.with_name(f"{LOG_NAME}.{i + 1}"))
        self.path.rename(self.path.with_name(f"{LOG_NAME}.1"))


def _ms(start: float) -> float:
    return round((time.monotonic() - start) * 1000, 1)


# --- wrappers -------------------------------------------------------------------------------------

class LoggingHueApi:
    """aiohue bridge facade logging every request: method, resource, outcome. Never the key."""

    def __init__(self, api: Any, oplog: OpLog | None, *, bridge: str | None = None, run_id: str | None = None) -> None:
        self._api = api
        self._oplog = oplog
        self._bridge = bridge
        self._run_id = run_id

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        if self._oplog is None:
            return await self._api.request(method, path, **kwargs)
        body = kwargs.get("json")
        with self._oplog.timed("bridge_api", bridge=self._bridge, run_id=self._run_id, method=method.upper(),
                               resource=path, input=body) as out:
            try:
                result = await self._api.request(method, path, **kwargs)
            except Exception as err:
                out["status"] = getattr(err, "status", None) or getattr(err, "code", None)
                raise
            out["output"] = summarize(result)
            return result

    def __getattr__(self, name: str) -> Any:
        return getattr(self._api, name)


class LoggedBackend:
    """Wraps a runner backend (dry-run or real): one log entry per step, with run, device and mode."""

    STEPS = ("backup_contains", "hue_device_present", "hue_device_reachable", "light_state", "remove_from_hue", "permit_join", "wait_joined", "restore",
             "restore_light",
             "apply_settings", "create_rules", "verify")

    def __init__(self, backend: Any, oplog: OpLog | None, run: dict) -> None:
        self._backend = backend
        self._oplog = oplog
        self._run = run
        self.dry_run = backend.dry_run

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._backend, name)
        if name not in self.STEPS or self._oplog is None:
            return attr

        async def call(item: dict, *args: Any, **kwargs: Any) -> Any:
            with self._oplog.timed("backend", run_id=self._run.get("run_id"), dry_run=self.dry_run, step=name,
                                   device=device_ref(item)) as out:
                result = await attr(item, *args, **kwargs)
                out["output"] = summarize(result)
                return result

        return call


async def async_versions(hass) -> dict[str, Any]:
    """Versions useful to diagnose: Home Assistant, this integration, Python and the Zigbee/Hue libs."""
    from homeassistant.const import __version__ as ha_version
    from homeassistant.loader import async_get_integration

    versions: dict[str, Any] = {"homeassistant": ha_version, "python": platform.python_version()}
    for domain, key in (("hue2zha", "integration"), ("hue", "hue_integration"), ("zha", "zha_integration")):
        try:
            integ = await async_get_integration(hass, domain)
            versions[key] = str(integ.version) if integ.version else "core"
            if domain != "hue2zha":
                versions[f"{key}_requirements"] = list(integ.requirements)
        except Exception:  # noqa: BLE001
            versions[key] = None

    def _packages() -> dict[str, str | None]:
        found: dict[str, str | None] = {"platform": platform.platform()}  # reads files: not in the event loop
        for name in PACKAGES:
            try:
                found[name] = metadata.version(name)
            except metadata.PackageNotFoundError:
                found[name] = None
        return found

    versions |= await hass.async_add_executor_job(_packages)
    return versions
