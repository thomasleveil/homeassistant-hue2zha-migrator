"""Real adapters of the ports in `..ports`: the only code calling aiohue, ZHA and the Home Assistant APIs.

An adapter translates one port method into the real calls and logs each call to the oplog; it holds no
migration logic (that is `..backend.HABackend`).
"""

from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from typing import Any

from ..oplog import OpLog


def logged_call(oplog: OpLog | None, run_id: str | None, op: str, call: str,
                **fields: Any) -> AbstractContextManager[dict]:
    """One oplog entry for a real Home Assistant / ZHA call (timed, outcome recorded); nothing without oplog."""
    if oplog is None:
        return nullcontext({})
    return oplog.timed(op, call=call, run_id=run_id, dry_run=False, **fields)
