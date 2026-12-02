// The render loop: rebuilds the whole shadow DOM from the state with one innerHTML, then restores focus and scroll.
import { PANEL_CSS } from "./css.js";
import { hueIconsLoaded } from "./icons.js";
import { esc } from "./util.js";

export const RenderMixin = (Base) => class extends Base {
  _render() {
    if (!this._hass) return;
    const t = this.t;
    this._fit();
    const ae = this.shadowRoot.activeElement;
    const keep = ae && ae.closest && ae.closest(".modal") && ae.dataset.act ? this._ref(ae) : null;  // a state push must not drop focus out of an open dialog
    const body = this._state
      ? this._emptySection() + this._runBar() + this._backupSection() + this._planSection() + this._runSection() + this._auditSection() + this._diagSection() + this._batchDialog() + this._skipDialog()
      : `<p><span class="spinner"></span> ${t.busy}</p>`;
    const toasts = this._toasts.map((x) => `<div class="toast ${x.kind}" role="${x.kind === "error" ? "alert" : "status"}">
      <span>${x.html}</span><button class="x" data-act="close_toast" data-id="${x.id}" title="${esc(t.tips.close)}" aria-label="${esc(t.tips.close)}">×</button></div>`).join("");
    this.shadowRoot.innerHTML = `<style>${PANEL_CSS}</style>
    <h1>${t.title}</h1><p>${t.intro}</p>
    <p class="hint">${hueIconsLoaded() ? t.icons_hue : t.icons_mdi}</p>
    ${body}
    <div class="toasts">${toasts}</div>`;
    // `indeterminate` is a property only (no HTML attribute).
    this.shadowRoot.querySelectorAll("input[data-indeterminate]").forEach((b) => { b.indeterminate = true; });
    if (keep) { const el = this._byRef(keep) || this.shadowRoot.querySelector('.modal [data-act$="_cancel"]'); if (el) el.focus({ preventScroll: true }); }
    // Follow the device being processed: scroll once each time it changes, to the instruction block when a
    // gesture is needed (the row of the table is far from it), else to its row.
    const run = this._state?.run;
    if (run && run.current && !["idle", "done"].includes(run.status)) {
      const cta = this.shadowRoot.querySelector("section#run .cta");
      if (cta && !keep) {
        if (this._lastCta !== run.current) { this._lastCta = this._lastScrolled = run.current; this.dataset.scrolledTo = "cta"; cta.scrollIntoView({ block: "center" }); }
      } else if (!cta) this._scrollTo(run.current);
    }
    if (this.shadowRoot.querySelector("[data-deadline]") && !this._timer) this._timer = setInterval(() => this._tick(), 1000);
  }
};
