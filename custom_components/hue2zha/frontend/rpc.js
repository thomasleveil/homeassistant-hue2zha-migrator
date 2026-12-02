// Calls to the hue2zha/* WebSocket commands: timeout, busy flags, error reporting, toasts.
import { esc } from "./util.js";

// Long operations (bridge GET, backup file) get a longer client-side timeout.
const LONG = new Set(["backup/create", "backup/import", "audit/run", "audit/apply", "plan/generate", "run/start", "run/migrate", "run/rules_apply", "rules/list", "rules/create", "device/settings"]);
// Error code -> the button that fixes it.
const ERR_ACTIONS = { plan_in_progress: "reset_plan", run_active: "reset_plan", no_backup: "backup", low_battery_ack: "goto_ack",
  failed_device: "goto_current", not_current: "goto_current", mid_step: "goto_current", running: "goto_run",
  review: "goto_run", confirm_remove_required: "goto_run", confirm_skip_deleted: "goto_current" };

export const RpcMixin = (Base) => class extends Base {
  _withTimeout(promise, ms) {
    let timer;
    const timeout = new Promise((_, reject) => { timer = setTimeout(() => reject({ code: "timeout", seconds: Math.round(ms / 1000) }), ms); });
    return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
  }

  async _call(type, data = {}, { busy = null, quiet = false } = {}) {
    if (busy) { if (this._busy.has(busy)) return undefined; this._busy.add(busy); this._render(); }
    try {
      const ms = LONG.has(type) ? this.timeouts.long : this.timeouts.default;
      const res = await this._withTimeout(this._hass.connection.sendMessagePromise({ type: `hue2zha/${type}`, ...data }), ms);
      if (res && res.plan !== undefined) this._state = res;
      return res;
    } catch (e) {
      console.error(`hue2zha/${type} failed`, e);
      this._report(type, e);
      if (!quiet) this._toast("error", this._errorText(e), this._errorExtra(e));
      return undefined;
    } finally {
      if (busy) this._busy.delete(busy);
      this._render();
    }
  }

  _errorText(e) {
    const errs = this.t.errors;
    const code = e && e.code;
    if (code === "timeout") return errs.timeout(e.seconds);
    const title = errs[code] || errs.unknown_error;
    const detail = e && e.message ? ` — ${e.message}` : (typeof e === "string" ? ` — ${e}` : "");
    return `${title}${detail}`;
  }

  // Never a dead end: every error says what to do and offers the matching button.
  _errorExtra(e) {
    const t = this.t, code = e && e.code;
    const act = ERR_ACTIONS[code] || "diagnostics";
    return `<div class="help">${esc(t.err_help[code] || t.err_help.default)}</div>`
      + this._btn(act, t.err_actions[act], { tip: t.tips[act] || t.err_actions[act] });
  }

  // Client-side failures (timeouts, refused commands) also go to the server operation log.
  _report(type, e) {
    if (type === "client/log" || !this._hass) return;
    const context = { command: type, code: (e && e.code) || null, seconds: (e && e.seconds) || undefined };
    try {
      this._hass.connection.sendMessagePromise({ type: "hue2zha/client/log", level: "error", message: this._errorText(e), context })
        .catch(() => {});
    } catch (_err) { /* never fail on logging */ }
  }

  _toast(kind, html, extra = "") {
    const id = ++this._seq;
    this._toasts = [...this._toasts.slice(-3), { id, kind, html: `${esc(html)}${extra}` }];
    if (kind === "success") setTimeout(() => { this._toasts = this._toasts.filter((x) => x.id !== id); this._render(); }, 15000);
    this._render();
  }
};
