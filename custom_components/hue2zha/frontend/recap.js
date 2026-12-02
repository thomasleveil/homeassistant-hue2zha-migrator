// What is left after the run: recap of a batch and Hue leftovers.
import { esc } from "./util.js";

export const RecapMixin = (Base) => class extends Base {
  _leftoversBlock() {
    const t = this.t, lo = this._state.leftovers;
    const beh = (lo && lo.behaviors) || [];
    if (!lo || (!lo.empty_groups.length && !lo.orphan_scenes.length && !beh.length)) return "";
    return `<details class="leftovers"><summary>${t.leftovers_title} (${lo.empty_groups.length + lo.orphan_scenes.length + beh.length})</summary>
      <p class="hint">${t.leftovers_help}</p>
      ${lo.empty_groups.length ? `<p><b>${t.empty_groups}</b>${t.colon} ${esc(lo.empty_groups.map((g) => g.name).join(", "))}</p>` : ""}
      ${lo.orphan_scenes.length ? `<p><b>${t.orphan_scenes}</b>${t.colon} ${esc(lo.orphan_scenes.map((s) => `${s.group} / ${s.name}`).join(", "))}</p>` : ""}
      ${beh.length ? `<p><b>${t.behaviors_unsupported}</b>${t.colon} ${esc(beh.map((b) => `${b.name} (${t.behavior_reasons[b.reason] || b.reason}${b.enabled ? "" : `, ${t.rules_disabled}`})`).join(", "))}</p>` : ""}
    </details>`;
  }

  // End of a batch (t478u): what the safe defaults did with the automations, to review later.
  _batchRecap(b) {
    const t = this.t, r = b.rules || { created: [], adopted: [], left: [] };
    const row = (x, why) => `<li><b>${esc(x.device)}</b> — ${esc(x.alias || x.id)}${x.existing ? ` <small>(${esc(t.recap_existing)}${t.colon} <code>${esc(x.existing)}</code>)</small>` : ""}${why ? `<div><small>${esc(why)}</small></div>` : ""}</li>`;
    const group = (title, list, cls, why) => list.length ? `<div class="recap-group ${cls}"><h4>${esc(title)}</h4><ul>${list.map((x) => row(x, why && why(x))).join("")}</ul></div>` : "";
    const any = r.created.length + r.adopted.length + r.left.length, iss = b.issues || [];
    const issues = iss.length ? `<div class="recap-group issues"><h4><ha-icon icon="mdi:alert-circle-outline"></ha-icon> ${esc(t.issues_recap(iss.length))}</h4>
      <ul>${iss.map((d) => `<li><b>${esc(d.device)}</b><ul>${(d.issues || []).map((i) => `<li>${esc(this._issueText(i))}</li>`).join("")}</ul></li>`).join("")}</ul></div>` : "";
    return `<div class="batch-recap" role="status"><h3>${esc(t.recap_title(b.done, b.total))}${b.stopped ? ` <small>— ${esc(t.recap_stopped)}</small>` : ""}</h3>
      ${issues}
      ${any ? group(t.recap_left(r.left.length), r.left, "left", (x) => t.recap_reasons[x.reason] || x.reason)
        + group(t.recap_created(r.created.length), r.created, "created") + group(t.recap_adopted(r.adopted.length), r.adopted, "adopted")
        : `<p class="hint">${esc(t.recap_none)}</p>`}
      ${any ? `<div class="buttons">${this._btn("rules_list", `<ha-icon icon="mdi:robot-outline"></ha-icon> ${t.recap_review}`, { tip: t.tips.rules_list })}</div>` : ""}</div>`;
  }
};
