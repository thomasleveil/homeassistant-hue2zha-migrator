// Read-only views of the state pushed by the server (environment, controls, current device) and the scroll to a device.

export const AccessorsMixin = (Base) => class extends Base {
  get _env() {
    return this._state?.environment || { problems: [], can_backup: true, can_run: true, hue: { loaded: [], not_loaded: [] }, zha: {} };
  }

  _ctl(name) {
    const c = this._state?.controls;
    return (c && c[name]) || { enabled: false, reason: "no_plan" };
  }

  _why(reason) {
    return this.t.why[reason] || reason || "";
  }

  get _runActive() {
    return this._state?.run?.status === "running";
  }

  _current() {
    const st = this._state;
    if (!st || !st.plan || !st.run.current) return null;
    const it = st.plan.items[st.run.current];
    if (!it) return null;
    const sim = st.simulation && st.simulation.items[it.id];
    return sim ? { ...it, ...sim } : it;
  }

  _item(id) {
    const st = this._state, it = st.plan.items[id];
    const sim = st.simulation && st.simulation.items[id];
    return it && sim ? { ...it, ...sim } : it;
  }

  _itemCtl(id, name) {
    const c = this._state?.controls?.items?.[id];
    return (c && c[name]) || { enabled: false, reason: "not_current" };
  }

  _hasRun() {
    const st = this._state;
    return Boolean(st && st.plan && (st.run.status !== "idle" || st.simulation));
  }

  _scrollTo(id, force = false) {
    if (!id || (!force && this._lastScrolled === id)) return;
    const row = this.shadowRoot.querySelector(`tr[data-id="${CSS.escape(id)}"]`);
    if (!row) return;
    this._lastScrolled = id;
    this.dataset.scrolled = id;
    row.scrollIntoView({ block: "center", behavior: force ? "smooth" : "auto" });
  }
};
