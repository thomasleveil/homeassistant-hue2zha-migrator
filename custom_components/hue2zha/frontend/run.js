// Section 3 and the sticky status bar: start, migrate, buttons of the current point of the run, countdown, log.
import { iconOf } from "./icons.js";
import { esc } from "./util.js";

export const RunMixin = (Base) => class extends Base {
  async _start(opener) {
    if (!this._dry) { this._openBatch(true, opener); return; }  // real: the batch dialog is the only confirmation
    await this._call("run/start", { dry_run: true }, { busy: "start" });
  }

  // Real mode: the single click on "Migrate this device" is the confirmation of the deletion from the
  // bridge (checked again by the server). The pairing gesture needs no click: it is detected.
  async _migrate(opener) {
    const v = this._runView(), mig = v.c("migrate");
    if (!v.dry && v.run.status === "ready" && !v.run.batch) { this._openBatch(false, opener); return; }  // real: one dialog for the batch
    await this._call("run/migrate", { confirm_remove: Boolean(mig.confirm_remove) }, { busy: "migrate" });  // wait again, simulation
  }

  _runView() {
    const t = this.t, st = this._state, plan = st.plan, run = st.run;
    const idle = ["idle", "done"].includes(run.status);
    const dry = idle && !st.simulation ? this._dry : run.dry_run;
    const pr = st.progress || { steps: [], done: [], next: [], total: st.execution_order.length };
    const helpKey = run.status === "ready" && run.paused_reason === "restart" ? "restart"
      : run.status === "done" && run.dry_run && st.simulation ? "done_sim" : run.status;
    return { t, st, plan, run, pr, idle, dry, helpKey, cur: this._current(), c: (n) => this._ctl(n) };
  }

  // Why Start is disabled, in words, with the devices concerned (t474u: a low battery in the room, the
  // checkbox in another section and the reason only in the tooltip of a disabled button).
  _startWhy(start) {
    const t = this.t, w = t.start_why[start.reason];
    if (!w) return "";
    if (start.reason !== "low_battery_ack") return w;
    const items = (start.items || []).map((id) => this._item(id)).filter(Boolean);
    return w(items.length, start.threshold ?? 5, items.map((it) => `${it.name} (${it.battery ?? "?"} %)`).join(", "));
  }

  _startBlocked(start) {
    const t = this.t, text = this._startWhy(start) || this._why(start.reason);
    if (!text) return "";
    const plan = this._state.plan;
    const fix = { low_battery_ack: "goto_ack", no_backup: this._env.can_backup ? "backup" : "goto_backup", nothing_to_migrate: "goto_plan", run_active: "reset_plan" }[start.reason];
    const label = { goto_backup: t.start_fix.no_backup }[fix] || t.start_fix[start.reason];
    return `<div class="why-start" id="why-start" role="status" aria-live="polite"><b>${esc(t.start_blocked(t.start))}</b> ${esc(text)}
      ${start.reason === "low_battery_ack" ? `<div class="ack-inline">${this._box("ack", ` ${t.ack_low}`, { checked: plan.acks.low_battery, tip: t.tips.ack })}</div>` : ""}
      ${fix ? this._btn(fix, label, { tip: t.tips[fix] || label }) : ""}</div>`;
  }

  _left(run) {
    if (!run.wait || !run.wait.deadline) return null;
    return Math.max(0, Math.round((Date.parse(run.wait.deadline) - Date.now()) / 1000));
  }

  _countdown(run) {
    const left = this._left(run);
    if (left === null) return "";
    return `<span class="countdown" data-deadline="${esc(run.wait.deadline)}">${esc(left ? this.t.wait_left(left) : this.t.wait_over)}</span>`;
  }

  // Ticks the countdowns only (no full render, so nothing under the pointer moves).
  _tick() {
    const els = this.shadowRoot.querySelectorAll("[data-deadline]");
    if (!els.length) { clearInterval(this._timer); this._timer = null; return; }
    els.forEach((el) => {
      const left = Math.max(0, Math.round((Date.parse(el.dataset.deadline) - Date.now()) / 1000));
      el.textContent = left ? this.t.wait_left(left) : this.t.wait_over;
    });
  }

  // The buttons of the current point of the outer loop (same set in the status bar and in section 3).
  _actions(v, { compact = false } = {}) {
    const t = this.t, st = v.run.status, id = v.pr.item, out = [];
    const mig = v.c("migrate");
    if (st === "ready" && id) {
      const resume = mig.resume;
      out.push(this._btn("migrate", `<ha-icon icon="mdi:play"></ha-icon> ${resume ? t.resume_this : t.migrate_this}`,
        { disabled: !mig.enabled, tip: resume ? t.tips.migrate_resume : t.tips.migrate, why: this._why(mig.reason), cls: "primary" }));
    }
    if (st === "timeout") out.push(this._btn("migrate", `<ha-icon icon="mdi:timer-refresh-outline"></ha-icon> ${t.wait_again}`,
      { disabled: !mig.enabled, tip: t.tips.wait_again, why: this._why(mig.reason), cls: "primary" }));
    if (st === "running" && v.c("stop").enabled) out.push(this._btn("stop", t.stop_wait, { tip: t.tips.stop }));
    if (["running", "review"].includes(st) && v.run.batch) {
      const b = v.c("batch_stop");
      out.push(this._btn("batch_stop", `<ha-icon icon="mdi:stop-circle-outline"></ha-icon> ${v.run.batch.stop ? t.batch_stopping : t.batch_stop}`,
        { disabled: !b.enabled, tip: t.tips.batch_stop, why: this._why(b.reason) }));
    }
    if (st === "failed" && id) {
      const r = this._itemCtl(id, "retry");
      out.push(this._btn("retry", `<ha-icon icon="mdi:refresh"></ha-icon> ${t.retry}`, { id, disabled: !r.enabled, tip: t.tips.retry, why: this._why(r.reason), cls: "primary" }));
    }
    if (st === "review") {
      const r = v.c("rules");
      out.push(this._btn("rules_apply", `<ha-icon icon="mdi:robot-outline"></ha-icon> ${t.create_rules}`, { disabled: !r.enabled, tip: t.tips.create_rules, why: this._why(r.reason), cls: "primary" }));
      out.push(this._btn("rules_later", t.rules_later, { disabled: !r.enabled, tip: t.tips.rules_later, why: this._why(r.reason) }));
    }
    if (["ready", "timeout", "failed"].includes(st) && id) {
      const s = this._itemCtl(id, "skip");
      if (s.enabled || !compact) out.push(this._btn("skip", t.skip_this, { id, disabled: !s.enabled, tip: t.tips.skip_current, why: this._why(s.reason) }));
    }
    return out.join("");
  }

  // On the row of a failed / timed-out step: the same retry as the top of the card (t477u: the top
  // one was not seen), and for the pairing, the gesture of this model as a reminder.
  _rowRetry(v, cur, s) {
    const t = this.t, out = [];
    const pairing = ["wait_join", "pairing"].includes(s.code) && cur.pairing && cur.pairing.method !== "not_supported";
    if (pairing) out.push(`<div class="gesture-reminder"><b>${esc(t.gesture_reminder)}</b> ${esc(t.steps.pairing(cur.pairing))}</div>`);
    if (s.status === "timeout" && v.run.status === "timeout") {
      const mig = v.c("migrate");
      out.push(this._btn("migrate", `<ha-icon icon="mdi:timer-refresh-outline"></ha-icon> ${t.wait_again}`,
        { disabled: !mig.enabled, tip: t.tips.wait_again, why: this._why(mig.reason), cls: "primary" }));
    } else if (s.status === "failed") {
      const r = this._itemCtl(cur.id, "retry");
      if (r) out.push(this._btn("retry", `<ha-icon icon="mdi:refresh"></ha-icon> ${pairing ? t.wait_again : t.retry}`,
        { id: cur.id, disabled: !r.enabled, tip: t.tips.retry, why: this._why(r.reason), cls: "primary" }));
    }
    return out.length ? `<div class="row-retry">${out.join("")}</div>` : "";
  }

  _logLine(e) {
    const t = this.t;
    const what = t.log_events[e.event] ? t.log_events[e.event](e) : e.event;
    const detail = typeof e.detail === "string" ? e.detail : "";
    return `<li><small>${esc(new Date(e.at).toLocaleTimeString(this._lang))}</small> ${esc(what)}${detail && e.event !== "transition" ? ` — ${esc(detail)}` : ""}</li>`;
  }

  // Compact sticky status bar (not a numbered section): mode, device N/M, a mini stepper, the countdown, the actions.
  _runBar() {
    if (!this._hasRun()) return "";
    const v = this._runView(), t = v.t, cur = v.pr.item ? this._item(v.pr.item) : null;
    const active = v.pr.steps.find((s) => ["active", "failed", "timeout"].includes(s.status));
    const mini = v.pr.steps.map((s) => `<span class="mini ${s.status}" title="${esc(`${this._stepLabel(s.code)} — ${t.step_status[s.status]}`)}">${this._stepIcon(s)}</span>`).join("");
    const done = v.pr.done.length;
    return `<div class="run-bar ${v.dry ? "sim" : "real"}" role="status">
      <div class="mode-banner ${v.dry ? "sim" : "real"}">${v.dry ? t.banner_sim : t.banner_real}</div>
      <div class="bar-line"><b>${esc(t.run_status[v.run.status] || v.run.status)}</b>
        <progress max="${v.pr.total || 1}" value="${done}" aria-label="${esc(t.all_done(done, v.pr.total))}"></progress>
        ${cur && v.run.status !== "done" ? `${esc(t.device_n(v.pr.index || "?", v.pr.total))} · ${esc(t.done_n(done))}` : esc(t.all_done(done, v.pr.total))}
        ${v.run.batch ? `<span class="tag">${esc(t.batch_progress(Math.min(v.run.batch.total, v.run.batch.ids.filter((i) => ["restored", "skipped"].includes((this._item(i) || {}).state)).length + 1), v.run.batch.total))}</span>` : ""}
        ${cur && v.run.status !== "done" ? `· <ha-icon class="dev" icon="${esc(iconOf(cur))}"></ha-icon> <b>${esc(cur.name)}</b> <span class="minis">${mini}</span>
          ${active ? `<small>${esc(this._stepLabel(active.code))}</small>` : ""} ${v.run.status === "running" ? this._countdown(v.run) : ""}` : ""}
        <span class="bar-actions">${this._actions(v, { compact: true })}${this._btn("goto_run", t.bar_details, { tip: t.tips.goto_run })}</span></div>
      <div class="bar-line"><span class="run-help">${esc(t.run_help[v.helpKey] || "")}</span></div>
    </div>`;
  }

  // 3. Run: options before Start; then the outer loop (device card, queue) with the inner stepper; the log.
  _runSection() {
    const t = this.t, st = this._state;
    if (!st.plan) return `<section class="run none"><h2>${t.run}</h2><p class="hint">${t.run_needs_plan}</p></section>`;
    if (!this._env.can_run) this._dry = true;
    const v = this._runView();
    const start = v.c("start");
    const options = v.idle ? `<div class="options">
        ${this._box("dry", ` ${t.dry_run}`, { checked: v.dry, disabled: !this._env.can_run, tip: t.tips.dry, why: this._why("no_zha_real") })}
        ${this._btn("start", `<ha-icon icon="mdi:play"></ha-icon> ${t.start}`, { disabled: !start.enabled, tip: start.note === "ends_simulation" ? t.tips.start_ends_sim : t.tips.start, why: this._startWhy(start) || this._why(start.reason), cls: "primary" })}
      </div>${start.enabled ? "" : this._startBlocked(start)}` : "";
    const done = v.run.status === "done" ? `<p class="ok-msg">${v.run.dry_run ? t.done_sim : t.done_real}</p>` : "";
    const recent = (v.run.log || []).slice(-5).reverse().map((e) => this._logLine(e)).join("");
    const full = (v.run.log || []).slice(-40).reverse().map((e) => this._logLine(e)).join("");
    const extra = [
      v.c("simulation") === true ? this._btn("end_simulation", t.end_simulation, { disabled: !v.c("end_simulation").enabled, tip: t.tips.end_simulation, why: this._why(v.c("end_simulation").reason) }) : "",
      !v.idle || v.c("generate").reason === "plan_in_progress" ? this._btn("reset_plan", t.reset_plan, { disabled: !v.c("reset_plan").enabled, tip: t.tips.reset_plan, why: this._why(v.c("reset_plan").reason) }) : "",
    ].join("");
    return `<section class="run ${v.dry ? "sim" : "real"}" id="run">
      <h2>${t.run}</h2>
      <div class="mode-banner ${v.dry ? "sim" : "real"}">${v.dry ? t.banner_sim : t.banner_real}</div>
      ${options}
      <p>${t.status}${t.colon} <b>${esc(t.run_status[v.run.status] || v.run.status)}</b> — <span class="run-help">${esc(t.run_help[v.helpKey] || "")}</span></p>
      ${done}
      ${v.run.status !== "running" && v.run.last_batch ? this._batchRecap(v.run.last_batch) : ""}
      ${!v.idle ? this._deviceCard(v) : ""}
      ${this._queue(v)}
      ${extra ? `<div class="buttons">${extra}</div>` : ""}
      ${!v.dry || !st.simulation ? this._migratedBlock() : ""}
      ${this._leftoversBlock()}
      ${recent ? `<h3>${t.recent}</h3><ul class="log recent">${recent}</ul>
        <details><summary>${t.log}</summary><ul class="log">${full}</ul></details>` : ""}
    </section>`;
  }
};
