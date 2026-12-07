"""The task graph: each stage declares what it reads; its cache key is the hash of exactly that.

    render   resolved scene minus the look / text blocks, the OSM extract, the engine code     -> renders/aov/<key>/
    post     render key + look blocks (grading, pixel_art, tower_glitch, output) + compositor  -> renders/post/<key>/
    loops    post key + text, translations, loop order + typography code                       -> renders/loops/<key>/
    audio    resolved scene minus the look / text blocks + audio code                          -> renders/audio/<key>.wav
    encode   loops key + audio key + the delivery profile + delivery code                      -> output/

A change re-runs the stages whose key changed and nothing upstream of them: a grade change re-runs post, loops and
encode over the cached AOVs; a text change only loops and encode; a camera change everything from render.
Code is hashed by content (any edit to an engine file invalidates the render), so a stale cache cannot survive a
code change.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from src.core.scene import ROOT

LOOK_BLOCKS = ("grading", "pixel_art", "tower_glitch")
TEXT_BLOCKS = ("text",)
NOT_RENDER = LOOK_BLOCKS + TEXT_BLOCKS + ("keys",)
OUTPUT_DELIVERY = ("instagram", "loops", "hero_frame")      # output.* fields that only the delivery reads

CODE_SUFFIXES = (".py", ".glsl", ".frag", ".vert", ".json")
# not part of the GPU render: the CPU post, type, audio, delivery and the independent packages
# (src/procgen and src/geo are part of the render: landmarks, relief, coast and heights are built from them)
NOT_ENGINE = ("src/compositor", "src/typography", "src/audio", "src/validation", "src/metrics", "src/deliver",
              "src/post", "src/infer", "src/pipeline", "src/cli.py", "src/agent", "src/catalog", "src/mcp",
              "src/keys_prep",
              # the agent side and its tools: nothing here is imported by the renderer (checked by tests/test_stage_keys.py)
              "src/studio", "src/silgen", "src/silbench", "src/grammar", "src/taste", "src/keyfit",
              # the OSM download: what it produces reaches the render key as the features file hash
              "src/geography/fetch_osm.py")
STAGE_CODE = {
    "post": ("src/compositor", "src/typography"),
    "loops": ("src/typography",),
    "audio": ("src/audio", "src/events.py", "src/timeline.py", "src/core", "src/effects", "src/event_types",
              "src/rendering/effects_runtime.py"),
    "encode": ("src/validation",),
}


def _h(*parts) -> str:
    m = hashlib.sha256()
    for p in parts:
        m.update(p if isinstance(p, bytes) else json.dumps(p, sort_keys=True, default=str).encode())
        m.update(b"\0")
    return m.hexdigest()[:16]


def _files(prefixes, exclude=()):
    out = []
    for pre in prefixes:
        p = ROOT / pre
        cands = [p] if p.is_file() else sorted(q for q in p.rglob("*") if q.is_file())
        for q in cands:
            rel = q.relative_to(ROOT).as_posix()
            if q.suffix in CODE_SUFFIXES and "__pycache__" not in rel and not rel.endswith(("preview.py", "_preview.py")) \
                    and "/preview" not in rel and not any(rel == e or rel.startswith(e + "/") for e in exclude):
                out.append(q)
    return out


@lru_cache(maxsize=None)
def _code_hash(prefixes: tuple, exclude: tuple = ()) -> str:
    m = hashlib.sha256()
    for q in _files(prefixes, exclude):
        m.update(q.relative_to(ROOT).as_posix().encode() + b"\0" + q.read_bytes() + b"\0")
    return m.hexdigest()[:16]


@lru_cache(maxsize=None)
def _file_hash(path: str) -> str:
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else "absent"


def _without(cfg, blocks, output_fields=()):
    out = {k: v for k, v in cfg.items() if k not in blocks}
    if output_fields and "output" in out:
        out["output"] = {k: v for k, v in out["output"].items() if k not in output_fields}
    return out


def preset_files(cfg: dict) -> list[str]:
    """Preset files the renderer reads while drawing this scene (not resolved into scene.json): landmark, details and
    kit presets, and the people tables. Their content joins the render key, so editing one re-renders its scenes."""
    pre = ROOT / "presets"
    out = []
    for lm in cfg.get("landmarks", []):
        if lm.get("preset"):
            out.append(pre / "kits" / f"{lm['preset']}.json" if lm.get("type") == "kit"
                       else pre / "landmarks" / lm["type"] / f"{lm['preset']}.json")
    for g in (cfg.get("details") or {}).get("groups", []):
        if g.get("preset") and isinstance(g["preset"], str):
            gen = g["generator"]
            out.append(pre / "kits" / gen[4:] / f"{g['preset']}.json" if gen.startswith("kit:")
                       else pre / "details" / gen / f"{g['preset']}.json")
    groups = (cfg.get("people") or {}).get("groups", []) + list(cfg.get("plane_people", []))
    if groups:
        out += [pre / "people" / "palettes.json", pre / "people" / "poses.json"]
        out += [pre / "people" / g["kind"] / f"{g['preset']}.json" for g in groups if isinstance(g.get("preset"), str)]
    return sorted({str(q) for q in out})


def stage_keys(cfg: dict, paths) -> dict:
    """{stage: key} for a resolved scene."""
    render_cfg = _without(cfg, NOT_RENDER, OUTPUT_DELIVERY)
    k = {}
    parts = [render_cfg, _file_hash(str(paths.features)), _code_hash(("src",), NOT_ENGINE)]
    used = preset_files(cfg)
    if used:                                            # scenes without such presets keep their key (Paris)
        parts.append({f: _file_hash(f) for f in used})
    k["render"] = _h("render", *parts)
    out = {k_: v for k_, v in cfg["output"].items() if k_ not in OUTPUT_DELIVERY}
    k["post"] = _h("post", k["render"], {b: cfg.get(b) for b in LOOK_BLOCKS}, out,
                   cfg["text"].get("bake", True) and cfg["text"], _code_hash(STAGE_CODE["post"]))
    k["loops"] = _h("loops", k["post"], cfg["text"], cfg["output"].get("loops"), _file_hash(str(paths.translations)),
                    _code_hash(STAGE_CODE["loops"]))
    k["audio"] = _h("audio", render_cfg, _code_hash(STAGE_CODE["audio"]))
    k["encode"] = _h("encode", k["loops"], k["audio"], cfg["output"], _code_hash(STAGE_CODE["encode"]))
    return k


def stage_dirs(keys: dict, paths) -> dict:
    r = paths.renders
    return {"render": r / "aov" / keys["render"], "post": r / "post" / keys["post"],
            "loops": r / "loops" / keys["loops"], "audio": r / "audio" / f"{keys['audio']}.wav",
            "encode": paths.output}
