"""The catalog: what the generator can do, as data an agent can search.

``build()`` walks the module registry, the layer registry, ``presets/`` and ``scenes/`` and writes ``catalog/``
(one JSON per kind, ``index.json`` and an ``index.md``). It is always regenerated, never edited by hand.

Entry: {kind, id, title, summary, text, path, ...kind-specific fields}. ``text`` only feeds the TF-IDF ranking.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.core.scene import ROOT

from .search import rank, rank_with_synonyms, tokens  # noqa: F401

KINDS = ("module", "layer", "region", "landmark", "look", "deliver", "scene", "detail", "people", "event", "atmosphere",
         "plane")

PLURAL = {"people": "people"}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _first_line(text: str) -> str:
    for line in (text or "").strip().splitlines():
        if line.strip():
            return line.strip()
    return ""


# ----------------------------------------------------------------------------------------------- engine

def module_entries() -> list[dict]:
    from src import modules
    out = []
    for m in modules.catalogue():
        props = sorted((m["schema"].get("properties") or {}))
        out.append({"kind": "module", "id": f"{m['slot']}/{m['name']}", "title": m["name"],
                    "summary": m["describe"], "text": f"{m['slot']} " + " ".join(props), "slot": m["slot"],
                    "params": props, "schema": m["schema"], "path": None})
    return out


def layer_entries() -> list[dict]:
    import src.layers.builtin  # noqa: F401  (registers the library)
    from src.layers import REGISTRY
    out = []
    for name, cls in sorted(REGISTRY.items()):
        doc = (cls.__doc__ or "").strip()
        if hasattr(cls, "describe"):                      # plugin layers describe themselves (src/layers/library/*/layer.py)
            doc = f"{cls.describe()['summary']}\n{doc}"
        groups = {k: sorted(getattr(cls, k)) for k in ("LIGHTS", "SPOTS", "STATIC", "DYNAMIC", "FX")
                  if getattr(cls, k, None)}
        out.append({"kind": "layer", "id": name, "title": name, "summary": _first_line(doc), "text": doc,
                    "materials": sorted(cls.materials), "fx_kinds": sorted(cls.fx_kinds), "groups": groups,
                    "reflect": sorted(cls.reflect), "path": None})
    return out


# ----------------------------------------------------------------------------------------------- presets

def region_entries(root: Path) -> list[dict]:
    out = []
    for p in sorted((root / "presets" / "regions").glob("*.json")):
        if p.name == "region.schema.json":
            continue
        d = _load(p)
        arch = d.get("architecture", {})
        styles = " ".join(arch.get("block_styles", []) + arch.get("roof_styles", []) + arch.get("facade_materials", []))
        out.append({"kind": "region", "id": d.get("id", p.stem), "title": d.get("label", p.stem),
                    "summary": f"region profile, locale {d.get('locale', '?')}: {styles}".strip(),
                    "text": f"{d.get('label', '')} {d.get('locale', '')} {styles}", "locale": d.get("locale"),
                    "sources": d.get("_sources", []), "path": _rel(p, root)})
    return out


def _landmark_footprint(gen: str, preset: str, doc: dict) -> dict | None:
    """Silhouette footprint (src.keyfit) of a landmark preset as a plain dict, or None when it cannot be derived."""
    try:
        from src.keyfit.footprints import landmark_footprint
        d = landmark_footprint(gen, preset, doc).to_dict()
    except Exception:                                      # a preset without geometry must not stop the catalog
        return None
    return {k: d[k] for k in ("kind", "aspect_range", "anchor", "height_m_range", "width_m_range", "opacity", "tags")}


def landmark_entries(root: Path, thumbs_dir: Path | None = None, thumbnails: bool = True) -> list[dict]:
    """Landmark presets (presets/landmarks/<generator>/*.json); silhouette PNGs go to ``thumbs_dir``."""
    from .thumbs import thumbnail
    out = []
    for p in sorted((root / "presets" / "landmarks").glob("*/*.json")):
        gen, d = p.parent.name, _load(p)
        pid = d.get("id", p.stem)
        notes = d.get("_notes") or d.get("notes") or d.get("name") or ""
        e = {"kind": "landmark", "id": f"{gen}/{pid}", "title": d.get("name", pid),
             "summary": f"{gen} preset: {_first_line(notes)}".strip(), "text": f"{gen} {pid} {notes}",
             "generator": gen, "sources": d.get("_sources") or d.get("sources") or [], "path": _rel(p, root),
             "thumbnail": None}
        if thumbnails and thumbs_dir is not None:
            dest = thumbs_dir / gen / f"{pid}.png"
            if dest.exists() and dest.stat().st_mtime >= p.stat().st_mtime:
                err = None
            else:
                err = thumbnail(gen, d, dest)
            if err is None:
                e["thumbnail"] = f"thumbs/{gen}/{pid}.png"
            else:
                e["thumbnail_note"] = err
        fp = _landmark_footprint(gen, p.stem, d)
        if fp is not None:
            e["footprint"] = fp
        out.append(e)
    return out


def look_entries(root: Path) -> list[dict]:
    out = []
    for p in sorted((root / "presets" / "looks").glob("*.json")):
        d = _load(p)
        desc = d.get("_description", "")
        out.append({"kind": "look", "id": p.stem, "title": p.stem, "summary": desc,
                    "text": desc + " " + " ".join(k for k in d if not k.startswith("_")),
                    "blocks": [k for k in d if not k.startswith("_")], "path": _rel(p, root)})
    return out


def deliver_entries(root: Path) -> list[dict]:
    out = []
    for p in sorted((root / "presets" / "deliver").glob("*.json")):
        d = _load(p)
        v = d.get("video", {})
        size = f"{v['width']}x{v['height']}" if "width" in v and "height" in v else ""
        desc = d.get("description", "")
        out.append({"kind": "deliver", "id": d.get("name", p.stem), "title": d.get("name", p.stem),
                    "summary": f"{desc} {size}".strip(), "text": f"{desc} {size} {v.get('codec_name', '')}",
                    "size": size or None, "path": _rel(p, root)})
    return out


# ----------------------------------------------------------------------------------------------- scenes

def scene_entries(root: Path) -> list[dict]:
    out = []
    for sj in sorted((root / "scenes").glob("*/scene.json")):
        d = sj.parent
        brief = (d / "brief.md").read_text(encoding="utf-8") if (d / "brief.md").exists() else ""
        notes = (d / "notes.md").read_text(encoding="utf-8") if (d / "notes.md").exists() else ""
        versions = []
        for v in sorted(d.glob("versions/v[0-9][0-9][0-9]")):
            meta = _load(v / "version.json") if (v / "version.json").exists() else {}
            vn = (v / "notes.md").read_text(encoding="utf-8").strip() if (v / "notes.md").exists() else ""
            versions.append({"version": v.name, "created": meta.get("created"), "notes": vn})
        try:
            cfg = _load(sj)
        except ValueError:
            cfg = {}
        place = cfg.get("place", {}).get("name") or cfg.get("title") or ""
        body = " ".join([brief, notes] + [v["notes"] for v in versions])
        summary = _first_line(brief.lstrip("# ")) or place or d.name
        out.append({"kind": "scene", "id": d.name, "title": d.name, "summary": summary,
                    "text": f"{place} {body}", "brief": brief.strip(), "notes": notes.strip(),
                    "versions": versions, "path": _rel(sj, root)})
    return out


# ----------------------------------------------------------------------------------------------- output

def library_entries(root: Path) -> list[dict]:
    from .library import library_entries as _lib
    return _lib(root)


def entries(root: Path | None = None, out_dir: Path | None = None, thumbnails: bool = True) -> list[dict]:
    root = Path(root or ROOT)
    out_dir = Path(out_dir) if out_dir else root / "catalog"
    return (module_entries() + layer_entries() + region_entries(root)
            + landmark_entries(root, out_dir / "thumbs", thumbnails) + look_entries(root)
            + deliver_entries(root) + scene_entries(root) + library_entries(root))


def render_markdown(items: list[dict]) -> str:
    lines = ["# Catalog", "", "Generated by `python -m src.cli catalog`. Do not edit by hand.", ""]
    for kind in KINDS:
        group = [e for e in items if e["kind"] == kind]
        if not group:
            continue
        lines += [f"## {kind} ({len(group)})", ""]
        for e in group:
            thumb = f" ![{e['id']}]({e['thumbnail']})" if e.get("thumbnail") else ""
            lines.append(f"- `{e['id']}`: {e['summary']}{thumb}".rstrip())
        lines.append("")
    return "\n".join(lines)


def build(root: Path | None = None, out_dir: Path | None = None, thumbnails: bool = True) -> list[dict]:
    """Regenerate ``catalog/`` and return the entries."""
    root = Path(root or ROOT)
    out_dir = Path(out_dir) if out_dir else root / "catalog"
    items = entries(root, out_dir, thumbnails)
    out_dir.mkdir(parents=True, exist_ok=True)
    for kind in KINDS:
        group = [e for e in items if e["kind"] == kind]
        (out_dir / f"{PLURAL.get(kind, kind + 's')}.json").write_text(json.dumps(group, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    slim = [{k: v for k, v in e.items() if k not in ("schema", "text", "brief", "notes", "versions")} for e in items]
    (out_dir / "index.json").write_text(json.dumps(slim, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out_dir / "index.md").write_text(render_markdown(items), encoding="utf-8")
    return items
