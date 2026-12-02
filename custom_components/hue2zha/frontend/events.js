// DOM events of the shadow root: clicks (data-act dispatch), changes, drag and drop of plan rows.

export const EventsMixin = (Base) => class extends Base {
  _onClick(ev) {
    const el = ev.target.closest && ev.target.closest("[data-act]");
    if (!el || el.disabled || el.tagName === "INPUT" || el.tagName === "SELECT" || el.tagName === "A") return;
    const { act, id } = el.dataset;
    const room = el.dataset.room === "" ? null : el.dataset.room;
    const actions = {
      only_room: () => this._onlyRoom(room, el.dataset.room),
      diagnostics: () => this._diagnostics(),
      backup: () => this._backup(),
      download: () => this._download(id),
      close_toast: () => { this._toasts = this._toasts.filter((x) => String(x.id) !== id); this._render(); },
      use_backup: () => this._call("plan/backup", { backup_id: id }, { busy: `use_backup:${id}` }),
      generate: () => this._call("plan/generate", {}, { busy: "generate" }),
      up: () => this._call("plan/move", { item_id: id, delta: -1 }, { busy: `up:${id}` }),
      down: () => this._call("plan/move", { item_id: id, delta: 1 }, { busy: `down:${id}` }),
      details: () => { this._open.has(id) ? this._open.delete(id) : this._open.add(id); this._render(); },
      start: () => this._start(el),
      migrate: () => this._migrate(el),
      stop: () => this._call("run/stop", {}, { busy: "stop" }),
      batch_ok: () => this._batchOk(id),
      batch_cancel: () => { if (!el.classList.contains("modal-backdrop") || ev.target === el) this._closeBatch(); },
      skip_cancel: () => { if (!el.classList.contains("modal-backdrop") || ev.target === el) this._closeBatch(); },
      skip_ok: () => this._skipOk(),
      requeue: () => this._call("plan/flags", { item_id: id, excluded: false }, { busy: `requeue:${id}` }),
      batch_stop: () => this._call("run/batch_stop", {}, { busy: "batch_stop" }),
      gesture_done: () => this._call("run/gesture_done", {}, { busy: "gesture_done" }),
      rules_apply: () => this._applyRules(),
      rules_later: () => this._call("run/rules_later", {}, { busy: "rules_later" }),
      rules_list: () => this._loadRules(),
      rules_create: () => this._createRules([id]),
      rule_mode: () => this._ruleMode(id),
      audit_run: () => this._runAudit(),
      audit_plan: () => this._call("plan/generate", { backup_id: this._auditId() }, { busy: "audit_plan" }),
      reapply: () => this._reapply(),
      skip: () => this._skip(id, el),
      retry: () => this._call("run/retry", { item_id: id }, { busy: `retry:${id}` }),
      end_simulation: () => this._call("run/end_simulation", {}, { busy: "end_simulation" }),
      reset_plan: () => this._resetPlan(),
      goto_current: () => this._scrollTo(this._state?.run?.current, true),
      goto_run: () => { const r = this.shadowRoot.getElementById("run"); if (r) r.scrollIntoView({ behavior: "smooth", block: "start" }); },
      goto_ack: () => { const b = this.shadowRoot.querySelector('section:not(#run) [data-act="ack"]') || this.shadowRoot.querySelector('[data-act="ack"]'); if (b) { b.scrollIntoView({ block: "center" }); b.focus(); } },
      goto_plan: () => { const s = this.shadowRoot.getElementById("plan"); if (s) s.scrollIntoView({ behavior: "smooth", block: "start" }); },
      goto_backup: () => { const s = this.shadowRoot.getElementById("backup"); if (s) s.scrollIntoView({ behavior: "smooth", block: "start" }); },
    };
    actions[act]?.();
  }

  _onChange(ev) {
    const el = ev.target;
    const { act, id } = el.dataset;
    if (act === "room") {
      const key = el.dataset.room, info = this._roomInfo(key);
      // Mixed or empty selection -> include everything; fully selected -> exclude everything.
      this._call("plan/room", { room: key === "" ? null : key, included: !info || info.selection !== "all" }, { busy: `room:room:${key}` });
    } else if (act === "excluded" || act === "keep_last") this._call("plan/flags", { item_id: id, [act]: el.checked });
    else if (act === "ack") this._call("plan/ack", { low_battery: el.checked });
    else if (act === "batch_step" && this._batchDlg) this._batchDlg.step = el.checked;
    else if (act === "dry") { this._dry = el.checked; this._render(); }
    else if (act === "pseudo") { this._pseudo = el.checked; }
    else if (act === "audit_backup") { this._auditBackup = el.value; this._audit = null; this._render(); }
    else if (act === "audit_import") this._importBackup(el);
  }

  _onDrop(ev) {
    ev.preventDefault();
    const row = ev.target.closest && ev.target.closest("tr[data-id]");
    const src = ev.dataTransfer.getData("text/plain");
    if (!row || !src || row.dataset.id === src || !this._state?.plan) return;
    const order = [...this._state.plan.order];
    order.splice(order.indexOf(src), 1);
    order.splice(order.indexOf(row.dataset.id), 0, src);
    this._call("plan/reorder", { order });
  }
};
