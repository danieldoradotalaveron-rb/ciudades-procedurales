"""Catalog entries for the variety library: details, people, events, atmospheres and plane recipes.

Everything here is generated from the registries and the preset files (never written by hand), so a new generator,
kind, recipe or preset appears in ``cli catalog`` without touching this module.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.catalog import _first_line, _load, _rel  # noqa: F401  (shared helpers)


def _options(v) -> list:
    if isinstance(v, dict) and set(v) == {"choice"}:
        return [o for c in v["choice"] for o in _options(c)]
    return [v]


def _words(s: str) -> str:
    return s.replace("_", " ")


# ----------------------------------------------------------------------------------------------- details

def detail_entries() -> list[dict]:
    """One entry per (generator, preset): size and materials measured from the generated geometry."""
    from src import details
    from src.details.base import Instance, output_bounds
    out = []
    for gen, mod in details.discover().items():
        doc = _first_line(mod.__doc__ or "")
        for pre in details.list_presets(gen):
            spec = details.load_preset(gen, pre)
            notes = _first_line(spec.get("_notes", ""))
            size, mats = None, []
            try:
                geo = details.build(gen, pre, lod="near")
                items = geo if isinstance(geo, list) else [geo]
                lo, hi = output_bounds(geo)
                size = [round(float(v), 2) for v in (hi - lo)]
                mats = sorted({(i.material if isinstance(i, Instance) else getattr(i, "material", None))
                               for i in items} - {None})
            except Exception:                                   # a broken preset must not break the catalog
                size = (spec.get("_expected") or {}).get("size_m")
            foot = f"{size[0]} x {size[1]} m, {size[2]} m high" if size else "size unknown"
            out.append({"kind": "detail", "id": f"{gen}/{pre}", "title": pre,
                        "summary": f"{_words(gen)} preset, {foot}: {notes}".strip(": "),
                        "text": f"{_words(gen)} {_words(pre)} {notes} {doc} " + " ".join(mats),
                        "generator": gen, "size_m": size, "materials": mats, "path": f"presets/details/{gen}/{pre}.json"})
    return out


# ----------------------------------------------------------------------------------------------- people

def people_entries() -> list[dict]:
    from src import people
    out = []
    for kind, mod in people.discover().items():
        for pre in people.list_presets(kind):
            spec = people.load_preset(kind, pre)
            p = spec.get("params", {})
            notes = _first_line(spec.get("_notes", ""))
            cnt = p.get("count")
            cnt = cnt["range"] if isinstance(cnt, dict) and "range" in cnt else cnt
            bits = [f"{cnt[0]}-{cnt[1]} people" if isinstance(cnt, list) and len(cnt) == 2 else None,
                    "behaviours " + ", ".join(sorted(p["behaviour_mix"])) if isinstance(p.get("behaviour_mix"), dict) else None,
                    "accessories " + ", ".join(sorted(p["accessories"])) if isinstance(p.get("accessories"), dict) else None]
            facts = "; ".join(b for b in bits if b)
            out.append({"kind": "people", "id": f"{kind}/{pre}", "title": pre,
                        "summary": f"{_words(kind)} preset ({facts}): {notes}".replace(" (): ", ": ").strip(": "),
                        "text": f"{_words(kind)} {_words(pre)} {notes} {facts} {_first_line(mod.__doc__ or '')}",
                        "people_kind": kind, "count": cnt, "path": f"presets/people/{kind}/{pre}.json"})
    return out


# ----------------------------------------------------------------------------------------------- events

def event_entries() -> list[dict]:
    from src import events_lib
    out = []
    for name in events_lib.names():
        r = events_lib.load(name)
        pending = list(r.get("pending", []))
        waits = "; ".join(pending) if pending else "nothing"
        out.append({"kind": "event", "id": name, "title": name,
                    "summary": f"{r['_description']} Engine type {r['type']}; waits for: {waits}",
                    "text": f"{_words(name)} {r['_description']} {r['type']} {waits}",
                    "engine_type": r["type"], "waits_for": pending, "path": f"presets/events/{name}.json"})
    return out


# ----------------------------------------------------------------------------------------------- atmospheres

def atmosphere_entries(root: Path) -> list[dict]:
    out = []
    for p in sorted((root / "presets" / "atmospheres").glob("*.json")):
        if p.name.startswith("_"):
            continue
        d = _load(p)
        desc = d.get("_description", "")
        now = sorted(d.get("now", {}))
        kinds = sorted({s.get("kind", "") for s in d.get("stack", []) if isinstance(s, dict)} - {""})
        out.append({"kind": "atmosphere", "id": p.stem, "title": p.stem,
                    "summary": f"{desc} Stack: {', '.join(kinds) or 'none'}.".strip(),
                    "text": f"{_words(p.stem)} {desc} {' '.join(kinds)} {' '.join(now)}",
                    "now_blocks": now, "stack_kinds": kinds, "path": _rel(p, root)})
    return out


# ----------------------------------------------------------------------------------------------- planes

def plane_entries() -> list[dict]:
    from src import planes_lib
    out = []
    for row in planes_lib.list_recipes():
        r = planes_lib.load_recipe(row["name"])
        gens = sorted({f"{g['generator']}/{o}" for g in r.get("details", []) for o in _options(g.get("preset", "params"))})
        ppl = sorted({f"{g['kind']}/{o}" for g in r.get("people", []) for o in _options(g.get("preset"))
                      if isinstance(g.get("kind"), str)})
        evs = sorted({o for g in r.get("events", []) for o in _options(g.get("recipe"))})
        atm = sorted({o for o in _options(r.get("pair_atmosphere")) if o})
        look = sorted({o for o in _options(r.get("pair_look")) if o})
        uses = [f"details {', '.join(gens)}" if gens else "", f"people {', '.join(ppl)}" if ppl else "",
                f"events {', '.join(evs)}" if evs else "", f"atmosphere {', '.join(atm)}" if atm else "",
                f"look {', '.join(look)}" if look else ""]
        uses = "; ".join(u for u in uses if u)
        plane = planes_lib.PLANES.get(row["plane"], row["plane"])
        out.append({"kind": "plane", "id": row["name"], "title": row["name"],
                    "summary": f"{plane} plane recipe: {row['description']}",
                    "text": f"{plane} {row['plane']} {_words(row['name'])} {row['description']} {_words(uses)}",
                    "plane": row["plane"], "plane_name": plane, "uses": {"details": gens, "people": ppl, "events": evs,
                    "atmospheres": atm, "looks": look}, "path": f"presets/planes/{row['name']}.json"})
    return out


def library_entries(root: Path) -> list[dict]:
    return detail_entries() + people_entries() + event_entries() + atmosphere_entries(root) + plane_entries()
