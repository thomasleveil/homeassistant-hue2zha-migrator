// Modal dialogs (batch confirmation, skip confirmation): focus on open, trap, Escape, focus back to the opener.
import { iconOf } from "./icons.js";
import { esc } from "./util.js";

export const DialogsMixin = (Base) => class extends Base {
  // Real mode: ONE in-panel dialog per batch (Thomas: a native confirm per device, with 50 devices, is a
  // pain; and it does not follow the theme). It lists the devices; then they chain without asking again.
  // Focus goes to Cancel, never to a button that deletes (a stray Enter must not migrate the batch). From
  // "Migrate this device" (start = false) the one-device choice is the primary one.
  _openBatch(start, opener) {
    const st = this._state, ids = st.to_migrate || st.execution_order || [];
    if (!ids.length) return;
    this._batchDlg = { start, ids, step: false };
    this._openModal(opener, "batch_cancel");
  }

  _closeBatch() { this._batchDlg = null; this._skipDlg = null; this._render(); this._focusOpener(); }

  _ref(el) {
    const q = (v) => String(v).replace(/["\\]/g, "\\$&");
    const sel = `${el.tagName.toLowerCase()}[data-act="${q(el.dataset.act)}"]${el.dataset.id ? `[data-id="${q(el.dataset.id)}"]` : ""}`;
    return { sel, idx: [...this.shadowRoot.querySelectorAll(sel)].indexOf(el) };
  }

  _byRef(r) { return r && r.idx >= 0 ? this.shadowRoot.querySelectorAll(r.sel)[r.idx] : null; }

  _openModal(opener, focusAct) {
    this._openerRef = opener && opener.dataset && opener.dataset.act ? this._ref(opener) : null;
    this._render();
    const first = this.shadowRoot.querySelector(`.modal [data-act="${focusAct}"]`);
    if (first) first.focus();
  }

  _focusOpener() {
    const r = this._openerRef; this._openerRef = null;
    if (!r) return;
    let el = this._byRef(r);
    if (!el || el.disabled) {  // the opener is gone (the device moved on): land on the run section
      el = this.shadowRoot.getElementById("run");
      if (el) el.setAttribute("tabindex", "-1");
    }
    if (el) el.focus({ preventScroll: true });
  }

  _onKey(e) {
    const m = this.shadowRoot.querySelector(".modal");
    if (!m) return;
    if (e.key === "Escape") { e.preventDefault(); this._closeBatch(); return; }
    if (e.key !== "Tab") return;
    const f = [...m.querySelectorAll('button, input, select, a[href]')].filter((x) => !x.disabled && x.getClientRects().length);
    if (!f.length) return;
    const cur = this.shadowRoot.activeElement, i = f.indexOf(cur);
    if (e.shiftKey ? i <= 0 : i === f.length - 1 || i < 0) { e.preventDefault(); (e.shiftKey ? f[f.length - 1] : f[0]).focus(); }
  }

  _skip(id, opener) {
    if (!this._itemCtl(id, "skip").deleted) return this._call("run/skip", { item_id: id }, { busy: `skip:${id}` });
    this._skipDlg = { id };  // already off Hue: skipping leaves the device in neither network, so it is confirmed
    this._openModal(opener, "skip_cancel");
    return undefined;
  }

  async _skipOk() {
    const d = this._skipDlg;
    if (!d) return;
    this._closeBatch();
    await this._call("run/skip", { item_id: d.id, confirm_deleted: true }, { busy: `skip:${d.id}` });
  }

  _skipDialog() {
    const d = this._skipDlg;
    if (!d) return "";
    const t = this.t, it = this._item(d.id);
    if (!it) return "";
    return `<div class="modal-backdrop" data-act="skip_cancel"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="skip-title" aria-describedby="skip-msg">
      <h2 id="skip-title">${esc(t.skip_title(it.name))}</h2><p id="skip-msg">${esc(t.skip_deleted_msg(it.name))}</p>
      <div class="buttons">${this._btn("skip_cancel", t.skip_cancel, { tip: t.tips.skip_cancel, cls: "primary" })}${this._btn("skip_ok", t.skip_anyway, { id: d.id, tip: t.tips.skip_ok })}</div></div></div>`;
  }

  async _batchOk(mode) {
    const dlg = this._batchDlg;
    if (!dlg) return;
    this._closeBatch();
    if (dlg.start && !(await this._call("run/start", { dry_run: false, confirm: "MIGRATE" }, { busy: "start" }))) return;
    // the helpers of the batch's automations, created now (standard API, only the missing ones): the
    // automations then apply without a review (t478u)
    if (!dlg.step) {
      let helpers = [];
      try { helpers = (await this._withTimeout(this._hass.connection.sendMessagePromise({ type: "hue2zha/batch/helpers" }), this.timeouts.default)).helpers || []; }
      catch (e) { this._report("batch/helpers", e); }
      if (helpers.length && !(await this._withHelpers([{ helpers }], "migrate"))) return;
    }
    await this._call("run/migrate", { confirm_remove: true, batch: mode, step_by_step: Boolean(dlg.step) }, { busy: "migrate" });
  }

  _batchDialog() {
    const dlg = this._batchDlg;
    if (!dlg) return "";
    const t = this.t, items = this._state.plan.items, first = items[dlg.ids[0]];
    const rows = dlg.ids.map((id) => { const it = items[id];
      return `<li class="batch-item"><ha-icon icon="${esc(iconOf(it))}"></ha-icon> <b>${esc(it.name)}</b> <small>${esc([it.room, it.model_id].filter(Boolean).join(" · "))}</small>
        <span class="tag ${it.needs_user_action ? "human" : ""}">${esc(!["pending", "backup_done"].includes(it.state) ? t.batch_resume : it.needs_user_action ? t.batch_gesture : t.batch_auto)}</span></li>`; }).join("");
    const n = dlg.ids.length;
    const all = this._btn("batch_ok", t.batch_all(n), { id: "all", tip: t.tips.batch_all, cls: dlg.start ? "primary danger" : "" });
    const one = this._btn("batch_ok", t.batch_one(first.name), { id: "one", tip: t.tips.batch_one, cls: dlg.start ? "" : "primary danger" });
    const buttons = n > 1 ? (dlg.start ? all + one : one + all)
      : this._btn("batch_ok", t.batch_single, { id: "one", tip: t.tips.batch_all, cls: "primary danger" });
    return `<div class="modal-backdrop" data-act="batch_cancel"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="batch-title">
      <h2 id="batch-title">${esc(t.batch_title(n))}</h2><p>${esc(t.batch_intro)}</p>
      <ol class="batch-list">${rows}</ol><p class="hint">${esc(t.batch_stop_hint)}</p>
      <label class="batch-step"><input type="checkbox" data-act="batch_step" ${dlg.step ? "checked" : ""}> <b>${esc(t.batch_step)}</b> <small>— ${esc(t.batch_step_hint)}</small></label>
      <div class="buttons">${buttons}${this._btn("batch_cancel", t.batch_cancel, { tip: t.tips.batch_cancel })}</div></div></div>`;
  }
};
