"""Credits for a scene: gathers the sources a scene actually uses and feeds build_credits.

The helpers take plain dicts so they can be tested without a scene on disk;
``credits_for_scene`` is the only function that touches the filesystem. Every
field is read tolerantly: a missing block just means a missing line.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.deliver.credits import build_credits, fonts_from_dir

ROOT = Path(__file__).resolve().parents[2]
DISCLAIMER = (
    "This film is a work of fiction. The events, factions and situations shown are invented; "
    "the place is used only as a setting. Any resemblance to real events is coincidental."
)


def _load(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def relief_source(cfg: dict, manifest: dict | None = None) -> dict | None:
    """Data source entry for the relief actually used, or None for a synthetic one.

    The pipeline manifest wins when it records a ``relief`` block; otherwise
    ``place.relief`` of the scene. Analytic (invented) relief needs no credit.
    """
    relief = None
    if isinstance(manifest, dict) and isinstance(manifest.get("relief"), dict):
        relief = manifest["relief"]
    else:
        place = (cfg or {}).get("place")
        if isinstance(place, dict) and isinstance(place.get("relief"), dict):
            relief = place["relief"]
    if not relief:
        return None
    name = relief.get("source") or relief.get("name")
    if not name and relief.get("type") in (None, "analytic"):
        return None
    return {
        "name": str(name or relief.get("type")),
        "license": str(relief.get("license") or ""),
        "url": str(relief.get("url") or ""),
        "attribution": str(relief.get("attribution") or ""),
    }


def region_names(cfg: dict) -> list[str]:
    """Regional profile names from ``extends`` (``regions/<name>``) and a ``region`` id."""
    names = []
    for ref in (cfg or {}).get("extends") or []:
        if isinstance(ref, str) and ref.startswith("regions/"):
            names.append(ref.split("/", 1)[1])
    region = (cfg or {}).get("region")
    if isinstance(region, str):
        names.append(region)
    elif isinstance(region, dict) and isinstance(region.get("id"), str):
        names.append(region["id"])
    return list(dict.fromkeys(names))


def landmark_refs(cfg: dict) -> list[str]:
    """Preset references (``landmarks/<generator>/<name>``) used by the scene's landmarks."""
    block = (cfg or {}).get("landmarks")
    items = block.values() if isinstance(block, dict) else (block or [])
    refs = []
    for it in items:
        if isinstance(it, dict) and isinstance(it.get("preset"), str):
            refs.append(it["preset"])
    return list(dict.fromkeys(refs))


def _flat_sources(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    return [str(s) for s in value] if isinstance(value, list) else []


def profile_entry(name: str, data: dict | None) -> dict:
    """``{name, _sources}`` for a preset dict, collecting nested ``_sources`` too."""
    srcs: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            srcs.extend(_flat_sources(node.get("_sources")))
            for k, v in node.items():
                if k != "_sources":
                    walk(v)

    walk(data or {})
    return {"name": name, "_sources": list(dict.fromkeys(srcs))}


def scene_info(cfg: dict, manifest: dict | None, regions: dict, landmarks: dict,
               fonts: list, slug: str = "") -> dict:
    """Build the ``info`` dict for build_credits. ``regions``/``landmarks`` map names to preset dicts."""
    place = (cfg or {}).get("place") or {}
    sources = []
    rs = relief_source(cfg, manifest)
    if rs:
        sources.append(rs)
    profiles = [profile_entry(n, d) for n, d in regions.items()]
    profiles += [profile_entry(n, d) for n, d in landmarks.items()]
    return {
        "title": str((cfg or {}).get("title") or slug or "Untitled"),
        "place": place.get("name") if isinstance(place, dict) else None,
        "data_sources": sources,
        "fonts": fonts,
        "regional_profiles": profiles,
        "disclaimer": DISCLAIMER,
    }


def credits_for_scene(slug: str) -> str:
    """Markdown credits for ``scenes/<slug>`` (reads scene.json, manifest.json, presets, assets/fonts)."""
    from src.core import scene as core_scene

    sp = core_scene.paths(slug)
    cfg = _load(sp.scene_json) or {}
    manifest = _load(sp.root / "manifest.json")
    presets = ROOT / "presets"
    regions = {}
    for n in region_names(cfg):
        d = _load(presets / "regions" / f"{n}.json")
        regions[f"regions/{n}"] = d if isinstance(d, dict) else {}
    lms = {}
    for ref in landmark_refs(cfg):
        d = _load(presets / f"{ref}.json")
        lms[ref] = d if isinstance(d, dict) else {}
    info = scene_info(cfg, manifest if isinstance(manifest, dict) else None, regions, lms,
                      fonts_from_dir(ROOT / "assets" / "fonts"), slug)
    return build_credits(info)
