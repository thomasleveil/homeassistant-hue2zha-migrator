// Automations: helpers, the review of the proposals during the run, the list of the migrated devices' automations and its Create / Adopt / Update / Replace modes.
import { esc } from "./util.js";

export const AutomationsMixin = (Base) => class extends Base {
  // Helpers (input_number / input_datetime / input_boolean) used by the automations: created with the
  // standard helper API (as in Settings > Helpers), only when missing, never with an initial value. A helper
  // of 0.9.3 or earlier under its old name (legacy_entity_id) is kept: the audit maps the automation to it.
  async _ensureHelpers(props) {
    const states = this._hass.states || {};
    const todo = [...new Map(props.flatMap((p) => p.helpers || []).map((h) => [h.entity_id, h])).values()]
      .filter((h) => !states[h.entity_id] && !(h.legacy_entity_id && states[h.legacy_entity_id]));
    for (const h of todo) {
      await this._withTimeout(this._hass.connection.sendMessagePromise({ type: `${h.domain}/create`, name: h.name, ...h.config }), this.timeouts.default);
      if (h.value !== null && h.value !== undefined && this._hass.callService) await this._hass.callService(h.domain, "set_value", { entity_id: h.entity_id, value: h.value });
    }
    return todo.length;
  }

  async _withHelpers(props, busy) {
    if (this._state?.run?.dry_run && busy === "rules_apply") return true;
    this._busy.add(busy); this._render();
    try { await this._ensureHelpers(props); return true; } catch (e) {
      this._report("helpers/create", e); this._toast("error", this._errorText(e), this._errorExtra(e)); return false;
    } finally { this._busy.delete(busy); this._render(); }
  }

  async _applyRules() {
    if (!(await this._withHelpers(this._state?.run?.review || [], "rules_apply"))) return;
    await this._call("run/rules_apply", {}, { busy: "rules_apply" });
  }

  async _reapply() {
    if (!confirm(this.t.confirm_reapply)) return;
    const res = await this._call("device/settings", {}, { busy: "reapply" });
    if (res) this._toast("success", esc(this.t.reapplied(Object.keys(res.result || {}).length)));
  }

  async _loadRules() {
    const res = await this._call("rules/list", {}, { busy: "rules_list" });
    if (res) { this._rulesList = res.rules; this._render(); }
  }

  async _createRules(ids) {
    const names = (this._rulesList || []).filter((p) => ids.includes(p.id)).map((p) => p.config.alias);
    if (!confirm(this.t.confirm_rules(names))) return;
    if (!(await this._withHelpers((this._rulesList || []).filter((p) => ids.includes(p.id)), `rules_create:${ids[0]}`))) return;
    const res = await this._call("rules/create", { ids }, { busy: `rules_create:${ids[0]}` });
    if (res) { this._toast("success", esc(this.t.rules_done(ids.length))); await this._loadRules(); }
  }

  // id = "<scope>|<proposal id>|<mode>", scope: rules (migrated devices of the plan) or audit (a backup)
  async _ruleMode(key) {
    const [scope, pid, mode] = key.split("|");
    const t = this.t, list = scope === "audit" ? (this._audit?.rules || []) : (this._rulesList || []);
    const p = list.find((x) => x.id === pid);
    if (!p) return;
    const a = p.audit || { automations: [], scenes: [], helpers: { mapped: {} } };
    const foreign = a.automations.filter((m) => !m.same_id);
    const own = (foreign[0] || a.automations[0] || {}).alias || (foreign[0] || {}).id || p.config.alias;
    const userAdded = a.scenes.flatMap((sc) => sc.added_by_user || []);
    const text = mode === "adopt" ? t.confirm_mode.adopt(p.config.alias, own)
      : mode === "update" ? t.confirm_mode.update(p.config.alias, own, userAdded)
      : mode === "replace" ? t.confirm_mode.replace(p.config.alias, foreign.map((m) => m.alias || m.id), userAdded)
      : t.confirm_mode.create(p.config.alias);
    if (!confirm(text)) return;
    const busy = `rule_mode:${key}`;
    if (mode !== "adopt") {
      const mapped = a.helpers.mapped || {};
      const helpers = (p.helpers || []).filter((h) => mode === "replace" || !mapped[h.entity_id]);
      if (!(await this._withHelpers([{ helpers }], busy))) return;
    }
    const modes = mode === "create" ? {} : { [pid]: mode };
    const res = scope === "audit"
      ? await this._call("audit/apply", { backup_id: this._audit.backup_id, ids: [pid], modes }, { busy })
      : await this._call("rules/create", { ids: [pid], modes }, { busy });
    if (!res) return;
    this._toast("success", esc(t.mode_done(res.result || {})));
    if (scope === "audit") { this._audit = res.audit; this._render(); } else await this._loadRules();
  }

  _ruleActions(p, scope, off) {
    const t = this.t, a = p.audit;
    if (!a) return p.disabled ? "" : this._btn("rules_create", t.rules_create_one, { id: p.id, disabled: off, tip: t.tips.create_rules, why: this._why("running") });
    if (p.adopted) return `<span class="tag ok">${esc(t.audit_already)}</span>`;
    return a.actions.map((m) => this._btn("rule_mode", t.rule_modes[m], { id: `${scope}|${p.id}|${m}`, disabled: off, tip: t.tips.rule_modes[m], why: this._why("running"),
      cls: m === "create" || (m === "adopt" && a.status === "conflict") ? "primary" : "" })).join(" ")
      || (a.status === "identical" ? `<span class="tag ok">${esc(t.audit_already)}</span>` : "");
  }

  _ruleItem(p, scope, off) {
    const t = this.t;
    return `<li><b>${esc(p.config.alias)}</b> ${p.audit ? this._auditTag(p.audit.status) : ""}${!p.audit && p.created ? `<span class="tag ok">${t.rules_created}</span>` : ""}${!p.audit && p.disabled ? `<span class="tag">${t.rules_disabled}</span>` : ""}
      ${(p.notes || []).length ? `<small>${esc(p.notes.map((n) => this._noteText(n)).join(" "))}</small>` : ""}
      <div class="audit">${this._auditBlock(p.audit)}</div>
      <div class="buttons">${this._ruleActions(p, scope, off)}</div>
      <details><summary>${t.yaml}</summary><pre>${esc(p.yaml)}</pre></details></li>`;
  }

  _noteText(code) {
    const t = this.t;
    return t.notes[code] || t.note_unsupported(code);
  }

  _review(v) {
    const t = this.t, props = v.run.review || [];
    const names = Object.fromEntries(Object.values(v.plan.items).map((it) => [it.hue_device_id, it.name]));
    const cards = props.map((p) => `<div class="proposal">
        <b>${esc(p.config.alias)}</b> — <small>${esc(p.source_on_hue ? t.review_hue : t.review_zha)}</small>
        <div><small>${t.review_devices}${t.colon} ${esc(p.devices.map((d) => names[d] || d).join(", "))}
          · ${esc(t.review_scenes(p.scenes.length))}${p.scenes.length ? `${this.t.colon} ${esc(p.scenes.map((s) => s.name).join(", "))}` : ""}</small></div>
        ${(p.helpers || []).length ? `<div><small>${esc(t.review_helpers((p.helpers || []).length))}</small></div>` : ""}
        ${p.notes.length ? `<ul class="notes">${p.notes.map((n) => `<li>${esc(this._noteText(n))}</li>`).join("")}</ul>` : ""}
        ${p.audit ? `<div class="audit">${this._auditTag(p.audit.status)}${p.audit.status === "conflict" ? `<div class="warn" role="alert">${esc(t.review_conflict)}</div>` : ""}${this._auditBlock(p.audit)}</div>` : ""}
        <details><summary>${t.yaml}</summary><pre>${esc(p.yaml)}</pre></details></div>`).join("");
    return `<div class="review"><h3>${esc(t.review_title(props.length))}</h3><p class="hint">${t.review_intro}</p>${cards}
      <div class="buttons">${this._actions(v)}</div></div>`;
  }

  // Already migrated devices (real plan): settings again, automations created later or again.
  _migratedBlock() {
    const t = this.t, st = this._state;
    const migrated = Object.values(st.plan.items).filter((it) => ["configured", "restored"].includes(it.state));
    if (!migrated.length) return "";
    const off = st.run.status === "running";
    const list = this._rulesList ? (this._rulesList.length ? `<ul class="rules-list">${this._rulesList.map((p) => this._ruleItem(p, "rules", off)).join("")}</ul>`
      : `<p class="hint">${t.rules_none}</p>`) : "";
    return `<div class="migrated"><h3>${t.migrated_title} (${migrated.length})</h3>
      ${this._btn("reapply", t.reapply_settings, { disabled: off, tip: t.tips.reapply, why: this._why("running") })}
      ${this._btn("rules_list", t.rules_list, { tip: t.tips.rules_list })}${list}</div>`;
  }
};
