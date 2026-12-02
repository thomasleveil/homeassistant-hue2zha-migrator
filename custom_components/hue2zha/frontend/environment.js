// Banner shown while Hue or ZHA is missing or not loaded.
import { esc } from "./util.js";

export const EnvironmentMixin = (Base) => class extends Base {
  _emptySection() {
    const t = this.t, env = this._env;
    if (!env.problems.length) return "";
    const lines = env.problems.map((p) => {
      if (p === "no_hue") return `<p>${t.empty.no_hue}</p><a class="cta" href="/_my_redirect/config_flow_start?domain=hue">${t.empty.add_hue}</a>`;
      if (p === "hue_not_loaded") return `<p>${t.empty.hue_not_loaded} ${env.hue.not_loaded.map((e) => `<b>${esc(e.title)}</b> (${esc(e.state)})`).join(", ")}</p>
        <a class="cta" href="/config/integrations/integration/hue">${t.empty.open_hue}</a>`;
      if (p === "hue_v1_only") return `<p>${t.empty.hue_v1_only}</p><a class="cta" href="/config/integrations/integration/hue">${t.empty.open_hue}</a>`;
      if (p === "no_zha") return `<p>${t.empty.no_zha}</p><a class="cta" href="/_my_redirect/config_flow_start?domain=zha">${t.empty.add_zha}</a>`;
      if (p === "zha_not_loaded") return `<p>${t.empty.zha_not_loaded}</p><a class="cta" href="/config/integrations/integration/zha">${t.empty.open_zha}</a>`;
      return `<p>${esc(p)}</p>`;
    }).join("");
    return `<section class="empty ${env.can_backup ? "soft" : ""}">${lines}</section>`;
  }
};
