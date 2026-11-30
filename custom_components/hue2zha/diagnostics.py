"""Diagnostic report: a zip with the operation logs, the plan, the state and the versions.

Meant to be attached to a GitHub issue or handed to an AI agent. By default MAC/IEEE addresses,
Hue/HA identifiers and IP addresses are replaced by stable tokens (mac-1, uuid-2, id-3, ip-1…):
the same value gets the same token in every file, so the report stays coherent. Device and room
names are kept (they help the diagnosis). Hue application keys are always removed.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import UTC, datetime
from http import HTTPStatus

from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView

from .const import DOMAIN

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("uuid", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)),
    ("mac", re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}(?:[0-9a-f]{2}[:-]{1}){0,2}[0-9a-f]{2}\b", re.IGNORECASE)),
    ("id", re.compile(r"\b[0-9a-f]{32}\b", re.IGNORECASE)),                # HA device / entry ids
    ("id", re.compile(r"\b[0-9A-HJKMNP-TV-Z]{26}\b")),                     # ULID config entry ids
    ("mac", re.compile(r"\b[0-9a-f]{16}\b", re.IGNORECASE)),               # IEEE / Hue bridge id without colons
    ("ip", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
]

README = """hue2zha diagnostic report
=========================

Generated: {generated}
Pseudonymized: {pseudo} (MAC/IEEE addresses, identifiers and IP addresses replaced by stable tokens)

Files
- versions.json  Home Assistant, hue2zha, Hue/ZHA integrations, Python and library versions.
- state.json     run status and log, environment (Hue/ZHA found or not), rooms, backups list.
- plan.json      the migration plan: devices, order, exclusions, per-device states and history.
- logs/          operation log, JSON Lines (one object per line): every panel command, run event,
                 migration step and Hue bridge / ZHA call, with timestamp, run_id, device, step,
                 input/output, duration and errors with traceback.

How to use it
- GitHub issue: attach this zip to a new issue (template "Bug report") and describe what you did,
  what you expected and what happened.
- AI agent: give it this zip and the text above; ask it to read logs/*.jsonl from the end, look
  for entries with "ok": false or "level": "error", and to relate them to plan.json/state.json.

Never contained: Hue application keys, Home Assistant tokens.
"""


def pseudonymize(texts: dict[str, str], *, secrets=()) -> dict[str, str]:
    """Replace addresses and identifiers with tokens, consistently across all the texts."""
    mapping: dict[tuple[str, str], str] = {}
    counters: dict[str, int] = {}

    def token(kind: str, raw: str) -> str:
        key = (kind, raw.lower().replace("-", ":") if kind == "mac" else raw.lower())
        if key not in mapping:
            counters[kind] = counters.get(kind, 0) + 1
            mapping[key] = f"{kind}-{counters[kind]}"
        return mapping[key]

    out = {}
    for name, text in texts.items():
        text = remove_secrets(text, secrets)
        for kind, pattern in PATTERNS:
            text = pattern.sub(lambda m, k=kind: token(k, m.group(0)), text)
        out[name] = text
    return out


def remove_secrets(text: str, secrets) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def hue_secrets(hass) -> list[str]:
    return [str(e.data.get("api_key")) for e in hass.config_entries.async_entries("hue") if e.data.get("api_key")]


async def async_build_report(hass, *, pseudonymized: bool = True) -> bytes:
    from .oplog import async_versions

    mgr = hass.data[DOMAIN]
    state = await mgr.async_state()
    plan = state.pop("plan", None)
    versions = await async_versions(hass)
    await hass.async_add_executor_job(mgr.oplog.flush)
    generated = datetime.now(UTC).isoformat()
    secrets = hue_secrets(hass)

    def _build() -> bytes:
        texts: dict[str, str] = {
            "versions.json": json.dumps(versions, indent=2, ensure_ascii=False),
            "state.json": json.dumps(state, indent=2, ensure_ascii=False, default=str),
            "plan.json": json.dumps(plan, indent=2, ensure_ascii=False, default=str),
        }
        for path in mgr.oplog.files():
            texts[f"logs/{path.name}"] = path.read_text(encoding="utf-8", errors="replace")
        texts = pseudonymize(texts, secrets=secrets) if pseudonymized else {
            k: remove_secrets(v, secrets) for k, v in texts.items()}
        texts["README.txt"] = README.format(generated=generated, pseudo="yes" if pseudonymized else "no")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, text in texts.items():
                zf.writestr(name, text)
        return buf.getvalue()

    return await hass.async_add_executor_job(_build)


class DiagnosticsView(HomeAssistantView):
    url = "/api/hue2zha/diagnostics"
    name = "api:hue2zha:diagnostics"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        if not request["hass_user"].is_admin:
            return web.Response(status=HTTPStatus.UNAUTHORIZED)
        hass = request.app[KEY_HASS]
        pseudo = request.query.get("pseudonymize", "1") != "0"
        data = await async_build_report(hass, pseudonymized=pseudo)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        hass.data[DOMAIN].oplog.log("diagnostics_export", pseudonymized=pseudo, output={"bytes": len(data)})
        return web.Response(body=data, content_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="hue2zha_diagnostics_{stamp}.zip"'})
