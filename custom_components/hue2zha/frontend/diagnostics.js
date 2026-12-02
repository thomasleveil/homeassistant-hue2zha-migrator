// Diagnostics export and its section of the page.
import { esc } from "./util.js";

export const DiagnosticsMixin = (Base) => class extends Base {
  async _diagnostics() {
    const key = "diagnostics";
    if (this._busy.has(key)) return;
    this._busy.add(key); this._render();
    try {
      const resp = await this._hass.fetchWithAuth(`/api/hue2zha/diagnostics?pseudonymize=${this._pseudo ? 1 : 0}`);
      if (!resp.ok) throw { code: "unknown_error", message: `HTTP ${resp.status}` };
      const url = URL.createObjectURL(await resp.blob());
      const a = document.createElement("a");
      a.href = url; a.download = `hue2zha_diagnostics_${new Date().toISOString().replace(/[:.]/g, "-")}.zip`; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      this._report("diagnostics", e);
      this._toast("error", this._errorText(e), `<div class="help">${esc(this.t.err_help.default)}</div>`);
    } finally {
      this._busy.delete(key); this._render();
    }
  }

  _diagSection() {
    const t = this.t;
    return `<section class="diag"><h2>${t.diag}</h2><p class="hint">${t.diag_help}</p>
      ${this._box("pseudo", ` ${t.diag_pseudo}`, { checked: this._pseudo, tip: t.tips.pseudo })}<br>
      ${this._btn("diagnostics", t.diag_export, { tip: t.tips.diagnostics })}</section>`;
  }
};
