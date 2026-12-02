// The device card of the run: its stepper, the mini steps and the queue of devices.
import { STEP_ICONS, iconOf } from "./icons.js";
import { esc } from "./util.js";

export const StepperMixin = (Base) => class extends Base {
  _stepLabel(code) {
    return this.t.step_names[code] || code;
  }

  _stepIcon(s, sim = false) {
    if (s.status === "active") return '<span class="spinner big" role="img"></span>';
    if (sim && s.status === "done") return '<ha-icon icon="mdi:check-circle-outline"></ha-icon>';
    const icon = { done: "mdi:check-circle", failed: "mdi:close-circle", timeout: "mdi:timer-alert-outline", skipped: "mdi:minus-circle-outline" }[s.status]
      || STEP_ICONS[s.code] || "mdi:circle-outline";
    return `<ha-icon icon="${icon}"></ha-icon>`;
  }

  // Inner loop: one row per step (to do / in progress / done / failed), the human points marked.
  _stepper(v, cur) {
    const t = this.t;
    const rows = v.pr.steps.map((s) => {
      let detail = "";
      if (s.code === "wait_join" && (s.status === "active" || s.status === "timeout") && cur) {
        const w = v.run.wait || {};
        const g = v.c("gesture_done");
        // a gesture is needed: stop with a call to action; green only when ZHA sees the device (real)
        const cta = cur.needs_user_action ? `<div class="cta" role="alert"><b>${t.cta_title}</b>${t.colon} ${esc(t.steps.pairing(cur.pairing))}
            <div><span class="spinner"></span> ${v.dry ? t.cta_detect_sim : t.cta_detect} ${this._countdown(v.run)}</div>
            ${w.gesture_reported ? `<div class="hint">${t.gesture_reported}</div>` : ""}
            ${this._btn("gesture_done", v.dry ? t.gesture_done_sim : t.gesture_done_real, { disabled: !g.enabled, tip: t.tips.gesture_done, why: this._why(g.reason), cls: "primary" })}</div>`
          : `<div>${esc(t.steps.pairing(cur.pairing))}</div><div class="hint">${t.wait_auto} ${this._countdown(v.run)}</div>`;
        detail = s.status === "active"
          ? cta
          : `<div class="warn">${esc(v.run.wait && v.run.wait.stopped ? t.stopped_msg : t.timeout_msg(cur))}</div>${this._rowRetry(v, cur, s)}`;
      } else if (s.status === "failed" && cur) {
        const where = this._where(cur);
        detail = `<div class="err">${esc(t.failed_msg(this._stepLabel(s.code), cur.error))}</div>${where ? `<div class="where"><ha-icon icon="mdi:map-marker-outline"></ha-icon> ${esc(where)}</div>` : ""}${this._rowRetry(v, cur, s)}`;
      }
      const human = s.human ? `<span class="tag human">${esc(t.human[s.human])}</span>` : "";
      const auto = s.auto ? `<span class="tag auto">${esc(t.auto[s.auto] || s.auto)}</span>` : "";
      const sim = v.dry && s.status === "done";
      return `<li class="step ${s.status}${sim ? " sim" : ""}" data-step="${s.code}" data-status="${s.status}">
        <span class="dot">${this._stepIcon(s, sim)}</span>
        <div class="body"><span class="name">${esc(this._stepLabel(s.code))}</span> ${human}${auto}
          <small class="st">${esc(sim ? t.step_status.simulated : t.step_status[s.status] || s.status)}</small>${detail}</div></li>`;
    }).join("");
    return `<ol class="stepper">${rows}</ol>`;
  }

  // Outer loop: the device being migrated (N/M), its actions, then the queue.
  _deviceCard(v) {
    const t = this.t, cur = v.pr.item ? this._item(v.pr.item) : null;
    if (!cur) return "";
    const kind = t.categories[cur.category] || cur.category || "";
    const method = t.pairing_short[cur.pairing && cur.pairing.method] || (cur.pairing && cur.pairing.method) || "";
    const paused = v.run.status === "ready" && v.run.batch && v.run.batch.step;
    const intro = v.run.status === "ready" ? `<p class="hint">${paused ? esc(t.step_paused) : v.dry ? t.ready_sim : t.ready_real}</p>` : "";
    return `<div class="device-card" data-item="${esc(cur.id)}">
      <div class="dc-head"><span class="dc-n">${esc(t.device_n(v.pr.index || "?", v.pr.total))}</span>
        <ha-icon class="dc-icon" icon="${esc(iconOf(cur))}"></ha-icon>
        <div><div class="dc-name">${esc(cur.name)}</div>
          <small>${esc(cur.room || t.no_room)} · ${esc(kind)} · ${esc(cur.model_id || "")} · ${t.pairing_label}${t.colon} ${esc(method)}</small></div>
        ${this._btn("goto_current", `<ha-icon icon="mdi:table-search"></ha-icon>`, { tip: t.tips.goto_current })}</div>
      ${intro}${this._issues(cur)}
      ${v.run.status === "review" ? "" : `<div class="buttons">${this._actions(v)}</div>`}
      ${this._stepper(v, cur)}
      ${v.run.status === "review" ? this._review(v) : ""}
    </div>`;
  }

  _queue(v) {
    const t = this.t;
    const chip = (id, cls) => {
      const it = this._item(id);
      if (!it) return "";
      const mark = cls === "done" ? (it.state === "skipped" ? "mdi:debug-step-over" : "mdi:check") : "";
      const bad = cls === "done" && (it.issues || []).length, orphan = cls === "done" && it.orphan;
      const note = orphan ? t.orphan : bad ? t.issues_short : "";
      return `<span class="chip ${cls} ${esc(it.state)}${bad ? " has-issues" : ""}${orphan ? " orphan" : ""}" title="${esc(`${it.name} — ${t.states[it.state] || it.state}${note ? `, ${note}` : ""}`)}">
        ${mark ? `<ha-icon icon="${mark}"></ha-icon>` : ""}<ha-icon class="dev" icon="${esc(iconOf(it))}"></ha-icon>${esc(it.name)}
        ${note ? `<small class="chip-note"><ha-icon class="issue-icon" icon="${orphan ? "mdi:alert-octagon-outline" : "mdi:alert-circle-outline"}"></ha-icon> ${esc(note)}</small>` : ""}</span>`;
    };
    const next = v.pr.next.slice(0, 8).map((id) => chip(id, "next")).join("") + (v.pr.next.length > 8 ? `<span class="chip">${t.more_n(v.pr.next.length - 8)}</span>` : "");
    const done = v.pr.done.slice(-8).map((id) => chip(id, "done")).join("");
    if (!next && !done) return "";
    return `<div class="queue">${done ? `<div><b>${t.queue_done}</b> ${done}</div>` : ""}${next ? `<div><b>${t.queue_next}</b> ${next}</div>` : ""}</div>`;
  }
};
