// hue2zha panel: backup, migration plan (reorder / exclude / keep last), run with live progress.
// Plain web component, no build step. Talks to the hue2zha/* WebSocket commands (admin only).
//
// This file is the entry point (the URL Home Assistant loads). The page is split into native ES modules
// next to it, one per part of the page; each one is a mixin, a function that takes a class and returns a
// subclass with the methods of that part. The panel class composes them. Imports are relative, so every
// module is loaded from the same versioned directory as this file (see _async_register_panel in
// __init__.py): a change in any file of this folder reaches a browser that has the old version.
import { stringsFor } from "./i18n/index.js";
import { RpcMixin } from "./rpc.js";
import { DiagnosticsMixin } from "./diagnostics.js";
import { WidgetsMixin } from "./widgets.js";
import { AccessorsMixin } from "./accessors.js";
import { EnvironmentMixin } from "./environment.js";
import { BackupMixin } from "./backup.js";
import { PlanMixin } from "./plan.js";
import { RunMixin } from "./run.js";
import { StepperMixin } from "./stepper.js";
import { DialogsMixin } from "./dialogs.js";
import { AuditMixin } from "./audit.js";
import { AutomationsMixin } from "./automations.js";
import { RecapMixin } from "./recap.js";
import { EventsMixin } from "./events.js";
import { RenderMixin } from "./render.js";

const PanelBase = [
  RpcMixin,
  DiagnosticsMixin,
  WidgetsMixin,
  AccessorsMixin,
  EnvironmentMixin,
  BackupMixin,
  PlanMixin,
  RunMixin,
  StepperMixin,
  DialogsMixin,
  AuditMixin,
  AutomationsMixin,
  RecapMixin,
  EventsMixin,
  RenderMixin,
].reduce((base, mixin) => mixin(base), HTMLElement);

class Hue2ZhaPanel extends PanelBase {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._state = null;
    this._toasts = [];
    this._busy = new Set();
    this._open = new Set();
    this._dry = true;
    this._pseudo = true;
    this._seq = 0;
    this.timeouts = { default: 30000, long: 180000 };
    // Listeners on the shadow root are attached once. (Assigning root.onclick does nothing:
    // ShadowRoot has no on* event handler properties, which made every button inert.)
    const root = this.shadowRoot;
    root.addEventListener("click", (e) => this._onClick(e));
    root.addEventListener("change", (e) => this._onChange(e));
    root.addEventListener("dragstart", (e) => {
      const r = e.target.closest && e.target.closest("tr[data-id]");
      if (r) e.dataTransfer.setData("text/plain", r.dataset.id);
    });
    root.addEventListener("dragover", (e) => e.preventDefault());
    root.addEventListener("keydown", (e) => this._onKey(e));
    // the layout follows the panel's own width (the sidebar takes room too), not the window's
    if (typeof ResizeObserver !== "undefined") this._ro = new ResizeObserver(() => this._fit());
    root.addEventListener("drop", (e) => this._onDrop(e));
  }

  connectedCallback() { if (this._ro) this._ro.observe(this); }

  // Phone layout under 640 px of panel width: stacked table rows, 44 px targets (attribute `compact`).
  _fit() { this.toggleAttribute("compact", this.clientWidth > 0 && this.clientWidth < 640); }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._init();
  }

  set narrow(_v) {}

  set panel(_v) {}

  get _lang() {
    return this._hass?.language || "en";
  }

  get t() {
    return stringsFor(this._hass?.language || "en");
  }

  async _init() {
    this._render();
    await this._call("state");
    try {
      this._unsub = await this._hass.connection.subscribeMessage(() => this._call("state", {}, { quiet: true }), { type: "hue2zha/subscribe" });
    } catch (e) {
      this._toast("error", this._errorText(e));
    }
  }

  disconnectedCallback() {
    if (this._ro) this._ro.disconnect();
    if (this._unsub) this._unsub();
    clearInterval(this._timer);
    this._timer = null;
  }
}

customElements.define("hue2zha-panel", Hue2ZhaPanel);
