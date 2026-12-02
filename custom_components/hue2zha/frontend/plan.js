// Section 2: the migration plan table (rooms, reorder, exclude, keep last) and what a device row says about itself.
import { iconOf } from "./icons.js";
import { esc } from "./util.js";

export const PlanMixin = (Base) => class extends Base {
  _roomInfo(key) {
    return (this._state?.rooms || []).find((r) => (r.room ?? "") === key);
  }

  async _onlyRoom(room, key) {
    const res = await this._call("plan/only_room", { room }, { busy: `only_room:room:${key}` });
    if (!res) return;
    // exactly the devices of this room still to migrate; started devices of other rooms are mentioned apart
    const ids = res.to_migrate || res.execution_order, items = res.plan.items;
    const inRoom = ids.filter((id) => (items[id].room ?? "") === key), elsewhere = ids.filter((id) => (items[id].room ?? "") !== key);
    this._toast("success", esc(this.t.only_room_done(room ?? this.t.no_room, inRoom.length))
      + (elsewhere.length ? esc(this.t.only_room_elsewhere(elsewhere.length, elsewhere.map((id) => items[id].name).join(", "))) : ""));
  }

  async _resetPlan() {
    if (!confirm(this.t.confirm_reset)) return;
    const res = await this._call("plan/reset", { confirm: true }, { busy: "reset_plan" });
    if (res) this._toast("success", this.t.reset_done);
  }

  _generateBtn(label, tip) {
    const env = this._env, ctl = this._state.plan ? this._ctl("generate") : { enabled: true };
    const disabled = !env.can_backup || !ctl.enabled;
    return this._btn("generate", label, { disabled, tip, why: !env.can_backup ? this._why("no_hue") : this._why(ctl.reason) });
  }

  _planSection() {
    const t = this.t, st = this._state, plan = st.plan;
    if (!plan) return `<section id="plan"><h2>${t.plan}</h2><p>${t.no_plan}</p>${this._generateBtn(t.generate, t.tips.generate)}</section>`;
    const exec = new Set(st.execution_order);
    const pos = Object.fromEntries(st.execution_order.map((id, i) => [id, i + 1]));
    const locked = this._runActive;
    const itemCtl = (st.controls && st.controls.items) || {};
    const started = !["idle", "done"].includes(st.run.status);
    let lastRoom;
    const rows = plan.order.map((id) => {
      const it = plan.items[id];
      const head = it.room !== lastRoom ? this._roomHeader(it.room) : "";
      lastRoom = it.room;
      const editable = it.state === "pending" || it.state === "skipped";
      const can = editable && !locked;
      const why = !editable ? this._why("not_editable") : this._why("run_in_progress_edit");
      const warn = it.warnings.map((w) => `<span class="tag warn">${esc(t.warnings[w] || w)}</span>`).join(" ");
      const reason = it.exclusion_reason ? `<span class="tag">${esc(t.reasons[it.exclusion_reason] || it.exclusion_reason)}</span>` : "";
      const battery = it.battery != null ? `${it.battery}\u00a0%` : t.none;
      const sim = st.simulation && st.simulation.items[id];
      const timeout = st.run.status === "timeout" && st.run.current === id && it.state === "waiting_pairing";  // the row follows the run status
      const stateLabel = timeout ? t.run_status.timeout : t.states[it.state] || it.state;
      const orphan = it.orphan ? `<br><span class="tag orphan"><ha-icon icon="mdi:alert-octagon-outline"></ha-icon> ${esc(t.orphan)}</span>` : "";
      const nIssues = (it.issues || []).length;
      const issueTag = nIssues ? `<br><span class="tag issue"><ha-icon icon="mdi:alert-circle-outline"></ha-icon> ${esc(t.issues_title(nIssues))}</span>` : "";
      const simTag = sim && sim.state !== it.state ? ` <span class="tag sim" title="${esc(t.tips.sim_tag)}">${t.sim_tag}${t.colon} ${esc(t.states[sim.state] || sim.state)}</span>` : "";
      const ic = itemCtl[id];
      const requeue = it.orphan ? this._btn("requeue", t.requeue, { id, disabled: locked, tip: t.tips.requeue, why: this._why("run_in_progress_edit") }) : "";
      const runBtns = ic && (started || it.state === "failed") ? `
          ${it.state === "failed" ? this._btn("retry", t.retry, { id, disabled: !ic.retry.enabled, tip: t.tips.retry, why: this._why(ic.retry.reason) }) : ""}
          ${this._btn("skip", t.skip, { id, disabled: !ic.skip.enabled, tip: t.tips.skip, why: this._why(ic.skip.reason) })}` : "";
      return `${head}<tr data-id="${esc(id)}" draggable="${can}" class="${exec.has(id) ? "" : "dim"} ${st.run.current === id ? "current" : ""}">
        <td title="${esc(can ? t.drag : why)}">${can ? "☰ " : ""}${pos[id] || t.none}</td>
        <td><ha-icon class="dev" icon="${esc(iconOf(it))}"></ha-icon> <b>${esc(it.name)}</b><br><small>${esc(it.model_id)} · ${esc(it.bridge_title)}</small> ${warn} ${reason}${this._issues(it)}</td>
        <td data-label="${esc(t.col_room)}">${esc(it.room || t.none)}</td>
        <td data-label="${esc(t.col_kind)}">${esc(t.categories[it.category] || it.category)}<br><small>${esc(t.roles[it.role] || it.role)}</small></td>
        <td data-label="${esc(t.col_battery)}">${battery}</td>
        <td data-label="${esc(t.col_state)}"><span class="state ${esc(it.state)}${timeout ? " timeout" : ""}">${esc(stateLabel)}</span>${orphan}${issueTag}${simTag}${it.error ? `<br><small class="err">${esc((t.item_errors || {})[it.error_code] || it.error)}</small>` : ""}</td>
        <td class="actions">
          ${this._btn("up", "▲", { id, disabled: !can, tip: t.tips.up, why })}
          ${this._btn("down", "▼", { id, disabled: !can, tip: t.tips.down, why })}
          ${this._box("excluded", t.excluded, { checked: it.excluded, disabled: !can, tip: t.tips.excluded, why, attrs: `data-id="${esc(id)}"` })}
          ${this._box("keep_last", t.keep_last, { checked: it.keep_last, disabled: !can, tip: t.tips.keep_last, why, attrs: `data-id="${esc(id)}"` })}
          ${this._btn("details", t.details, { id, tip: t.tips.details })}
          ${runBtns}${requeue}
        </td></tr>
        ${this._open.has(id) ? `<tr class="details"><td></td><td colspan="6"><ol>${this._steps(it)}</ol></td></tr>` : ""}`;
    }).join("");
    const excluded = plan.order.length - st.execution_order.length;
    return `<section id="plan"><h2>${t.plan}</h2>
      <p>${st.execution_order.length} ${t.to_migrate}, ${excluded} ${t.skipped_n}. ${t.rooms}${t.colon} ${plan.room_order.map((r) => esc(r ?? t.none)).join(" → ")}</p>
      ${st.requires_low_battery_ack ? `<p class="warn ${plan.acks.low_battery ? "" : "ack-needed"}">${this._box("ack", ` ${t.ack_low}`, { checked: plan.acks.low_battery, disabled: locked, tip: t.tips.ack, why: this._why("run_in_progress_edit") })}</p>` : ""}
      ${this._generateBtn(t.regenerate, t.tips.regenerate)}
      <table><thead><tr><th>${t.col_order}</th><th>${t.col_name}</th><th>${t.col_room}</th><th>${t.col_kind}</th>
        <th>${t.col_battery}</th><th>${t.col_state}</th><th>${t.col_actions}</th></tr></thead><tbody>${rows}</tbody></table></section>`;
  }

  // Header row above the devices of a room (consecutive in the plan order): select-all box (tri-state),
  // counter and "migrate only this room". Counters cover the whole room.
  _roomHeader(room) {
    const t = this.t, key = room ?? "", info = this._roomInfo(key);
    if (!info) return "";
    const locked = info.selection === "locked", busy = this._busy.has(`room:room:${key}`), active = this._runActive;
    const why = locked ? t.room_locked : this._why("run_in_progress_edit");
    return `<tr class="room" data-room="${esc(key)}"><td colspan="7">
      ${this._box("room", `<b>${esc(room ?? t.no_room)}</b>`, { checked: info.selection === "all", disabled: locked || busy || active, tip: t.room_all, why,
        attrs: `data-room="${esc(key)}" ${info.selection === "mixed" ? "data-indeterminate" : ""}` })} ${busy ? '<span class="spinner"></span>' : ""}
      <span class="tag">${info.included}/${info.total} ${t.to_migrate}</span>
      ${this._btn("only_room", t.only_room, { room: key, disabled: locked || active, tip: t.only_room_title, why })}
    </td></tr>`;
  }

  _issueText(i) {
    const f = this.t.issues[i.code];
    try { return f ? f(i) : String(i.code); } catch (_e) { return String(i.code); }
  }

  // What the restore left undone, in plain words (text and icon, never colour alone).
  _issues(it) {
    const list = it.issues || [];
    if (!list.length) return "";
    return `<div class="issues"><b><ha-icon icon="mdi:alert-circle-outline"></ha-icon> ${esc(this.t.issues_title(list.length))}</b>
      <ul>${list.map((i) => `<li>${esc(this._issueText(i))}</li>`).join("")}</ul></div>`;
  }

  // Where the failed device is: nothing was deleted yet (still on Hue), or it is already off the bridge.
  _where(it) {
    const t = this.t, step = ["check_backup", "remove_from_hue", "permit_join", "wait_join", "restore", "settings", "rules", "verify"].indexOf(it.failed_step);
    if (it.removed_from_hue || step > 1) return t.where_removed;
    return step >= 0 ? t.where_hue : "";
  }

  _steps(item) {
    const t = this.t;
    return item.steps.map((s) => `<li>${esc((t.steps[s.code] || (() => s.code))(s.params))}</li>`).join("");
  }
};
