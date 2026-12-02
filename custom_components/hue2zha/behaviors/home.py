"""The Hue home as the generator reads it: CLIP v2 resources by id, and what the migration context says about
them (migrated devices, Home Assistant light entities, ZHA and Hue device ids). Read only, shared by every
behavior of one generate() call."""

from __future__ import annotations

from .syntax import slug


class Home:
    def __init__(self, resources: list[dict], ctx: dict) -> None:
        self.r: dict[str, dict] = {r["id"]: r for r in resources if "id" in r}
        self.ctx = ctx
        self.migrated: set[str] = set(ctx.get("migrated") or ())
        self.light_owner = {r["id"]: (r.get("owner") or {}).get("rid") for r in resources if r.get("type") == "light"}

    def name(self, rid: str | None) -> str:
        res = self.r.get(rid or "") or {}
        return (res.get("metadata") or {}).get("name") or rid or "?"

    def own_name(self, rid: str | None) -> str:
        """The name of a remote for the helpers that are its own: its Hue name, and when another remote of the
        home bears a name giving the same entity id ("Bouton" twice, "Télécommande" and "Telecommande"), the
        first characters of its Hue device id as well. Without them the two remotes share their press
        timestamps and dimming direction. The id does not change: the name is the same at every generation."""
        name = self.name(rid)
        key = slug(name)
        twins = [r["id"].replace("-", "") for r in self.r.values()
                 if r.get("type") == "device" and r["id"] != rid and slug(self.name(r["id"])) == key
                 and any(s.get("rtype") == "button" for s in r.get("services") or [])]
        if not rid or not twins:
            return name
        ident, n = rid.replace("-", ""), 4
        while n < len(ident) and any(t[:n] == ident[:n] for t in twins):
            n += 1
        return f"{name} {ident[:n]}"

    # --- lights -------------------------------------------------------------------------------------
    def group_lights(self, ref: dict) -> list[str]:
        res = self.r.get(ref.get("rid", "")) or {}
        if res.get("type") == "bridge_home":
            return list(self.light_owner)
        out: list[str] = []
        for child in res.get("children", []):
            if child.get("rtype") == "light":
                out.append(child["rid"])
            elif child.get("rtype") == "device":
                dev = self.r.get(child["rid"]) or {}
                out += [s["rid"] for s in dev.get("services", []) if s.get("rtype") == "light"]
        return [lid for lid in out if lid in self.light_owner]

    def where_lights(self, where: list | None) -> list[str]:
        out: list[str] = []
        for w in where or []:
            for lid in self.group_lights(w.get("group") or {}):
                if lid not in out:
                    out.append(lid)
        return out

    def allowed(self, lights: list[str], src_migrated: bool) -> set[str]:
        """The lights the automation may drive: all of them once the source left the bridge, else the
        migrated ones only (the bridge keeps driving the others)."""
        return set(lights) if src_migrated else {lid for lid in lights if self.light_owner.get(lid) in self.migrated}

    def owners(self, lights: list[str]) -> list[str]:
        return list(dict.fromkeys(self.light_owner[lid] for lid in lights if self.light_owner.get(lid)))

    def group_base(self, where: list | None) -> str:
        """Helpers shared by every remote of the same lights: "hue2zha Séjour+Cuisine"."""
        names = [self.name((w.get("group") or {}).get("rid")) for w in where or []]
        return "hue2zha " + "+".join(dict.fromkeys(names))

    # --- Home Assistant ids -------------------------------------------------------------------------
    def entity(self, light_rid: str) -> str | None:
        return (self.ctx.get("light_entities") or {}).get(light_rid)

    def entities(self, lights: list[str]) -> list[str]:
        return [e for e in (self.entity(lid) for lid in lights) if e]

    def device_id(self, hue_dev: str | None, *, zha: bool, notes: set[str]) -> str:
        table = self.ctx.get("zha_device_ids" if zha else "hue_device_ids") or {}
        if hue_dev in table:
            return table[hue_dev]
        notes.add("device_id_placeholder")
        return f"<{'ZHA' if zha else 'Hue'} device: {self.name(hue_dev)}>"

    def event_entity(self, hue_dev: str | None, suffix: str, notes: set[str]) -> str:
        """The ZHA event entity of a Green Power switch's button (unique id suffix), a placeholder when it is
        not known yet (the device has not joined ZHA)."""
        found = ((self.ctx.get("event_entities") or {}).get(hue_dev) or {}).get(suffix)
        if found:
            return found
        notes.add("entity_id_placeholder")
        return f"<ZHA event entity: {self.name(hue_dev)} {suffix}>"

    def source_devices(self, ref: dict) -> list[str]:
        """The devices behind a behavior source: the device itself, or those owning a group's services."""
        if ref.get("rtype") == "device":
            return [ref["rid"]]
        res = self.r.get(ref.get("rid", "")) or {}
        out: list[str] = []
        for child in res.get("children", []) + res.get("services", []):
            owner = (self.r.get(child.get("rid", "")) or {}).get("owner") or {}
            if owner.get("rtype") == "device" and owner["rid"] not in out:
                out.append(owner["rid"])
        return out
