"""Bench scenes: a light copy of a base scene with local OSM data, wearing the silhouettes and the mapped library
pieces of one sequence (scenes/bench-<scene_id>/, git-ignored). The base city's data is linked, never copied or
written; nothing here renders and nothing needs the network."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import mapping
from .pack import Sequence

ROOT = Path(__file__).resolve().parents[2]
BASES = ROOT / "presets" / "silbench" / "bases.json"
KEY_IDS = ("k1", "k2", "k3")
# Blocks of a base scene that the bench keeps: the rest (layers and their placement requests, which are tied to
# the base city's composition) is dropped; `cli layout` fills it afterwards for scenes that are rendered.
KEEP = ("version", "extends", "seed", "place", "keys", "output", "camera", "geo", "text", "landmarks", "city_style",
        "atmosphere", "ground")
METAL_TYPES = ("lattice_tower", "bridge")
START_DISTANCE_K, START_HEIGHT_K, START_AIM_K = 3.2, 0.45, 0.4        # initial camera as multiples of the hero height
MIN_START_DISTANCE_M = 250.0


def scenes_roots() -> list[Path]:
    """`scenes/` of this checkout and, in a git worktree, of the main checkout (where the base data lives)."""
    roots = [ROOT / "scenes"]
    try:
        common = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=20).stdout.strip()
        if common:
            roots.append(Path(common).parent / "scenes")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return [r for i, r in enumerate(roots) if r.is_dir() and r not in roots[:i]]


def available_bases(roots: list[Path] | None = None) -> dict[str, Path]:
    """{slug: scene dir} of the base scenes that have OSM buildings on disk."""
    out = {}
    for slug in json.loads(BASES.read_text(encoding="utf-8"))["bases"]:
        for root in roots or scenes_roots():
            d = root / slug
            if (d / "scene.json").exists() and (d / "data" / "buildings.json").exists():
                out[slug] = d
                break
    return out


def pick_base(scene_id: str, bases: dict[str, Path]) -> str:
    names = sorted(bases)
    return names[zlib.crc32(scene_id.encode()) % len(names)]


def bench_slug(scene_id: str) -> str:
    return "bench-" + scene_id.replace("_", "-")


@dataclass
class BuiltScene:
    slug: str
    root: Path
    base: str
    landmark: dict | None
    hero_height_m: float | None
    notes: list[str]


def _landmark_entry(plan: mapping.Plan, notes: list[str]) -> tuple[dict | None, float | None]:
    lm = plan.landmark
    if lm is None:
        return None, None
    entry = {"id": "main_landmark", "at": {"xy": [0.0, 0.0]}, "role": "hero",
             "material": "metal" if lm["type"] in METAL_TYPES else "stone"}
    if lm["type"] == "kit":
        from src.kits import build
        res = build(lm["kit"], lm["preset"], seed=1, state=float(lm.get("state", 0.0)))
        height = float(res.tags["height_m"])
        entry.update(type="kit", kit=lm["kit"], preset=lm["preset"], state=lm.get("state", 0.0), height_m=height)
        notes.append(f"landmark type 'kit' is pending in the engine (A): the fit uses a proxy box of {height:g} m")
        return entry, height
    entry.update(type=lm["type"], preset=lm["preset"])
    from src.agent.camera_fit import landmark_mesh
    mesh, how = landmark_mesh(entry)
    if mesh is None:
        notes.append(f"no mesh for the landmark ({how})")
        return entry, None
    import numpy as np
    p = np.asarray(mesh.positions)
    return entry, float(p[:, 2].max() - p[:, 2].min())


def build_scene(seq: Sequence, plan: mapping.Plan, base_slug: str, base_dir: Path, scenes_dir: Path | None = None,
                slug: str | None = None) -> BuiltScene:
    """Writes scenes/<slug>/ (scene.json, keys/, brief.md, data -> base data). Returns what was decided."""
    slug = slug or bench_slug(seq.scene_id)
    root = (scenes_dir or ROOT / "scenes") / slug
    if root.exists() or root.is_symlink():
        shutil.rmtree(root) if not root.is_symlink() else root.unlink()
    (root / "keys").mkdir(parents=True)
    notes: list[str] = []
    raw = json.loads((base_dir / "scene.json").read_text(encoding="utf-8"))
    raw = {k: v for k, v in raw.items() if k in KEEP}
    raw["timeline"], raw["layers"] = [], []
    lm, height = _landmark_entry(plan, notes)

    raw["extends"] = [e for e in raw.get("extends", []) if not e.startswith("regions/")] + [f"regions/{plan.region}"]
    raw["seed"] = int(seq.seed) % 100000
    raw["keys"] = [{"id": k, "t_s": t, "image": f"keys/{k}.png"} for k, t in zip(KEY_IDS, plan.key_times_s)]
    for k, key in zip(KEY_IDS, seq.keys):
        shutil.copyfile(key.path, root / "keys" / f"{k}.png")
    raw["city_style"] = copy.deepcopy(plan.city_style)
    raw["landmarks"] = [lm] if lm else []
    cam = raw["camera"]
    cam["look_at"] = {"landmark": "main_landmark", "z_m": 40.0} if lm else cam.get("look_at", {})
    if height:
        dist = max(MIN_START_DISTANCE_M, START_DISTANCE_K * height)
        cam["from"] = {"bearing_deg": 200.0, "distance_m": round(dist, 1)}
        cam["height_m"] = round(START_HEIGHT_K * height, 1)
        cam["look_at"]["z_m"] = round(START_AIM_K * height, 1)
        cam.pop("drama", None)
        cam["rig"] = mapping.spline_rig("elevation", 200.0, dist, cam["height_m"], plan.key_times_s)
        notes.append(f"start camera: distance {dist:.0f} m, height {cam['height_m']:g} m, aim {cam['look_at']['z_m']:g} m "
                     f"(multiples of the hero height {height:.0f} m); closed spline rig through the three beats")
    (root / "scene.json").write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    link = root / "data"
    link.symlink_to((base_dir / "data").resolve(), target_is_directory=True)
    (root / "brief.md").write_text(_brief(seq, plan, base_slug, notes), encoding="utf-8")
    return BuiltScene(slug, root, base_slug, lm, height, notes)


def _brief(seq: Sequence, plan: mapping.Plan, base: str, notes: list[str]) -> str:
    lines = [f"# {seq.scene_id}", "",
             "Bench scene (src/silbench). Silhouettes from data/silhouettes/pack_v1; every choice below comes from "
             "presets/silbench/mapping.json.", "",
             f"- Sequence: family `{seq.family}` (on theme: {plan.on_theme}), hero `{seq.hero}`, event `{seq.event}`, split `{seq.split}`.",
             f"- Base city with OSM data: `{base}` (data linked; chosen by a hash of the sequence id).",
             f"- Region profile: `{plan.region}` (fit: {plan.region_fit}). City style: {json.dumps(plan.city_style)}.",
             f"- Landmark: {json.dumps(plan.landmark)}.", f"- Key times: {plan.key_times_s} s (the template's).",
             f"- Planes: {plan.planes}; timeline recipes: {plan.timeline}; layers: {plan.layers}."]
    lines += [f"- Gap [{g.ask}] {g.kind} `{g.name}`: {g.text}" for g in plan.gaps]
    lines += [f"- Pending: {p}" for p in plan.pending] + [f"- {n}" for n in notes]
    return "\n".join(lines) + "\n"
