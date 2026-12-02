// Audit of a backup against the current Home Assistant: import, run, devices table, summary.
import { iconOf } from "./icons.js";
import { esc } from "./util.js";

export const AuditMixin = (Base) => class extends Base {
  _auditId() {
    const ids = (this._state?.backups || []).map((b) => b.id);
    return ids.includes(this._auditBackup) ? this._auditBackup : (this._state?.plan?.backup_id && ids.includes(this._state.plan.backup_id) ? this._state.plan.backup_id : ids[0]);
  }

  async _runAudit() {
    const res = await this._call("audit/run", { backup_id: this._auditId() }, { busy: "audit_run" });
    if (res) { this._audit = res; this._render(); }
  }

  async _importBackup(input) {
    const file = input.files && input.files[0];
    if (!file) return;
    const content = await file.text();
    const res = await this._call("backup/import", { content, filename: file.name }, { busy: "audit_import" });
    input.value = "";
    if (res) { this._auditBackup = res.id; this._audit = null; this._toast("success", esc(this.t.audit_imported(res.id))); await this._call("state"); }
  }

  _auditTag(status) {
    const cls = { identical: "ok", different: "warn", missing: "warn", conflict: "err" }[status] || "";
    return `<span class="tag ${cls}">${esc(this.t.audit_status[status] || status)}</span>`;
  }

  // What exists already in Home Assistant for one generated automation, and what each action would do.
  _auditBlock(a) {
    if (!a) return "";
    const t = this.t, out = [];
    const others = a.automations.filter((m) => !m.same_id);
    if (others.length) out.push(`<div><small>${t.audit_on_remote}${t.colon} ${others.map((m) => `<b>${esc(m.alias || m.id)}</b> <code>${esc(m.entity_id || m.id)}</code>`).join(", ")} — ${t.audit_hand_made}</small></div>`);
    if (a.duplicate) out.push(`<div class="warn" role="alert">⚠ ${esc(t.audit_duplicate(a.automations.length))}</div>`);
    const mapped = Object.entries(a.helpers.mapped || {});
    if (mapped.length) out.push(`<div><small>${t.audit_helpers_mapped}${t.colon} ${mapped.map(([g, h]) => `<code>${esc(h)}</code>`).join(", ")}</small></div>`);
    if ((a.helpers.missing || []).length && a.status !== "disabled") out.push(`<div><small>${t.audit_helpers_missing}${t.colon} ${a.helpers.missing.map((h) => `<code>${esc(h)}</code>`).join(", ")}</small></div>`);
    for (const sc of a.scenes.filter((x) => x.status !== "identical")) {
      const bits = [];
      if (sc.added_by_user.length) bits.push(`${t.audit_user_added}${t.colon} ${sc.added_by_user.map(esc).join(", ")}`);
      if (Object.keys(sc.changed).length) bits.push(`${t.audit_changed}${t.colon} ${Object.entries(sc.changed).map(([e, d]) => `${esc(e)} (${Object.keys(d.backup).map((k) => `${esc(k)} ${esc(JSON.stringify(d.ha[k]))} → ${esc(JSON.stringify(d.backup[k]))}`).join(", ")})`).join("; ")}`);
      if (sc.removed.length) bits.push(`${t.audit_removed}${t.colon} ${sc.removed.map(esc).join(", ")}`);
      out.push(`<div><small>${esc(sc.name || sc.id)} ${this._auditTag(sc.status)} ${bits.join(" · ")}</small></div>`);
    }
    if ((a.config_diff || []).length) out.push(`<details><summary>${t.audit_diff}</summary><pre>${esc(a.config_diff.join("\n"))}</pre></details>`);
    return out.join("");
  }

  _auditField(f) {
    if (!f || f.status === "identical") return esc(f && f.ha);
    return `${esc(f.ha ?? "—")} ${this._auditTag(f.status)}<br><small>${esc(this.t.audit_pick)}${this.t.colon} ${esc(f.backup ?? "—")}</small>`;
  }

  _auditSection() {
    const t = this.t, st = this._state, backups = st.backups || [], cur = this._auditId(), a = this._audit;
    const off = st.run?.status === "running";
    const options = backups.map((b) => `<option value="${esc(b.id)}" ${b.id === cur ? "selected" : ""}>${esc(b.id)} — ${esc(new Date(b.created_at).toLocaleString(this._lang))}${b.imported ? " (import)" : ""}</option>`).join("");
    const head = `<div class="buttons">
        ${backups.length ? `<label>${t.audit_pick}${t.colon} <select data-act="audit_backup" title="${esc(t.audit_pick)}" aria-label="${esc(t.audit_pick)}">${options}</select></label>` : `<span class="hint">${t.audit_no_backup}</span>`}
        <label class="file">${t.audit_import}${t.colon} <input type="file" accept=".json,application/json" data-act="audit_import" title="${esc(t.tips.audit_import)}" aria-label="${esc(t.audit_import)}"></label>
        ${this._btn("audit_run", t.audit_run, { disabled: !backups.length, tip: t.tips.audit_run, cls: "primary" })}
        ${this._btn("audit_plan", t.audit_plan, { disabled: !backups.length || off, tip: t.tips.audit_plan, why: this._why("running") })}</div>`;
    let body = "";
    if (a && a.backup_id === cur) {
      const rows = a.devices.map((d) => {
        const diff = d.settings.filter((x) => x.status !== "identical"), same = d.settings.length - diff.length;
        return `<tr><td><ha-icon icon="${esc(iconOf(d))}"></ha-icon> ${esc(d.name.backup)} ${this._auditTag(d.status)}<br><small>${esc(d.hue_name)}${d.room ? ` · ${esc(d.room)}` : ""}</small></td>
          <td data-label="${esc(t.audit_cols.where)}">${esc(t.audit_where[d.where] || d.where)}${d.still_on_hue && d.where === "zha" ? ` <span class="tag warn">${esc(t.audit_where.hue)}</span>` : ""}</td>
          <td data-label="${esc(t.audit_cols.name)}">${this._auditField(d.name)}</td><td data-label="${esc(t.audit_cols.area)}">${this._auditField(d.area)}</td>
          <td data-label="${esc(t.audit_cols.settings)}">${same ? `<small>${esc(t.audit_settings_ok(same))}</small>` : ""}${diff.map((x) => `<div><small>${esc(x.name)}${t.colon} ${esc(x.ha ?? "—")} → ${esc(x.backup)}</small> ${this._auditTag(x.status)}</div>`).join("")}</td></tr>`;
      }).join("");
      const extra = [...a.extra.automations.map((x) => `automation ${x}`), ...a.extra.scenes.map((x) => `scene ${x}`)];
      body = `<p>${esc(t.audit_devices)}${t.colon} ${esc(t.audit_summary(a.summary.devices))}${Object.keys(a.summary.rules).length ? ` · ${esc(t.audit_rules)}${t.colon} ${esc(t.audit_summary(a.summary.rules))}` : ""}</p>
        <h3>${t.audit_devices}</h3><table class="audit-devices"><thead><tr><th>${t.audit_cols.device}</th><th>${t.audit_cols.where}</th><th>${t.audit_cols.name}</th><th>${t.audit_cols.area}</th><th>${t.audit_cols.settings}</th></tr></thead><tbody>${rows}</tbody></table>
        <h3>${t.audit_rules}</h3>${a.rules.length ? `<ul class="rules-list">${a.rules.map((p) => this._ruleItem(p, "audit", off)).join("")}</ul>` : `<p class="hint">${t.rules_none}</p>`}
        <h3>${t.audit_extra}</h3>${extra.length ? `<ul>${extra.map((x) => `<li><code>${esc(x)}</code></li>`).join("")}</ul>` : `<p class="hint">${t.audit_none}</p>`}`;
    }
    return `<section id="audit"><h2>${t.audit_title}</h2><p class="hint">${t.audit_intro}</p>${head}${body}</section>`;
  }
};
