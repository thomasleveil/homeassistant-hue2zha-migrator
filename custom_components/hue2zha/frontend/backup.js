// Section 1: create and download backups, choose the one the plan uses.
import { esc } from "./util.js";

export const BackupMixin = (Base) => class extends Base {
  async _backup() {
    const meta = await this._call("backup/create", {}, { busy: "backup" });
    if (!meta) return;
    this._toast("success", this.t.backup_done(meta.id), ` ${this._btn("download", this.t.download, { id: meta.id, tip: this.t.tips.toast_download })}`);
    await this._call("state", {}, { quiet: true });
  }

  async _download(id) {
    try {
      const resp = await this._hass.fetchWithAuth(`/api/hue2zha/backups/${encodeURIComponent(id)}`);
      if (!resp.ok) throw { code: "unknown_error", message: `HTTP ${resp.status}` };
      const url = URL.createObjectURL(await resp.blob());
      const a = document.createElement("a");
      a.href = url; a.download = `${id}.json`; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      this._toast("error", this._errorText(e), this._errorExtra(e));
    }
  }

  _backupSection() {
    const t = this.t, st = this._state;
    const rows = (st.backups || []).map((b) => `
      <li><b>${esc(b.id)}</b> — ${esc(new Date(b.created_at).toLocaleString(this._lang))}, ${esc(b.bridges.join(", "))},
        ${esc(t.backup_meta(b.resources, (b.size / 1024).toFixed(0)))}
        ${this._btn("download", t.download, { id: b.id, tip: t.tips.download })}
        ${st.plan && st.plan.backup_id === b.id ? `<span class="tag ok">${t.use_backup}</span>`
          : st.plan ? this._btn("use_backup", t.select, { id: b.id, tip: t.tips.use_backup, disabled: this._runActive, why: this._why("run_in_progress_edit") }) : ""}
      </li>`).join("");
    return `<section id="backup"><h2>${t.backup}</h2>
      ${this._btn("backup", t.create_backup, { disabled: !this._env.can_backup, tip: t.tips.backup, why: this._why("no_hue") })}
      ${rows ? `<ul>${rows}</ul>` : `<p class="warn">${t.no_backup}</p>`}</section>`;
  }
};
