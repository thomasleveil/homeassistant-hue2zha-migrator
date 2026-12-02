// Small HTML builders shared by every part of the page: buttons and checkboxes with tooltip and accessible name.
import { esc } from "./util.js";

export const WidgetsMixin = (Base) => class extends Base {
  // Every control gets a tooltip (title) and an accessible name (aria-label): what it does and,
  // when disabled, why (" — reason").
  _tipText(tip, disabled, why) {
    return disabled && why ? `${tip} — ${why}` : tip;
  }

  _btn(act, label, { id = null, room = undefined, disabled = false, tip = "", why = "", cls = "" } = {}) {
    const key = id ? `${act}:${id}` : room !== undefined ? `${act}:room:${room}` : act;
    const busy = this._busy.has(key);
    const title = busy ? `${tip} — ${this.t.busy}` : this._tipText(tip, disabled, why);
    const name = String(label).replace(/<[^>]*>/g, "");
    return `<button data-act="${act}" ${cls ? `class="${cls}"` : ""} ${id ? `data-id="${esc(id)}"` : ""} ${room !== undefined ? `data-room="${esc(room)}"` : ""}
      title="${esc(title)}" aria-label="${esc(`${name}: ${title}`)}"
      ${disabled || busy ? "disabled" : ""} ${busy ? 'aria-busy="true"' : ""}>${busy ? '<span class="spinner"></span>' : ""}${label}</button>`;
  }

  _box(act, label, { checked = false, disabled = false, tip = "", why = "", attrs = "", extra = "" } = {}) {
    const title = this._tipText(tip, disabled, why);
    const name = String(label).replace(/<[^>]*>/g, "");
    return `<label title="${esc(title)}"><input type="checkbox" data-act="${act}" ${attrs} title="${esc(title)}"
      aria-label="${esc(`${name}: ${title}`)}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}>${extra}${label}</label>`;
  }
};
