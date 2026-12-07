"""Landmarks: the monuments of a scene, from `scene.json::landmarks`.

    "landmarks": [
      {"id": "tower", "type": "eiffel", "at": {"xy": [0.0, 0.0]}, "role": "hero"},
      {"id": "sagrada", "type": "spire_cluster", "preset": "sagrada_familia", "at": {"lat": .., "lon": ..},
       "yaw_deg": 30, "material": "stone", "role": "hero"},
      {"id": "palace", "type": "osm_extrude", "osm_name": "Some Palace", "height_m": 45, "material": "stone"}
    ]

Types: `eiffel` (the engine's own lattice tower, src/architecture/eiffel.py), `osm_extrude` (an OSM footprint found
by name, extruded), and the generic generators of src/procgen (`spire_cluster`, `lattice_tower`, `dome`, `bridge`,
`fountain`) driven by a preset in presets/landmarks/<type>/<preset>.json and/or inline `params` merged on top.
Each landmark becomes one static buffer, "landmark_<id>" (buffer_name). Generated meshes use the landmark materials (25 stone,
26 metal); the hero's materials are the scene's focus (src/pipeline/masks.py) unless `focus.materials` says otherwise.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from src.architecture.city import STRIDE, MATERIALS
from src.core.common import terrain_height

PRESETS = Path(__file__).resolve().parents[2] / "presets" / "landmarks"
LANDMARK_MATERIALS = {"stone": 25, "metal": 26}
PROCGEN_TYPES = ("spire_cluster", "lattice_tower", "dome", "bridge", "fountain", "kit")


def _preset(kind, name):
    p = PRESETS / kind / f"{name}.json"
    if not p.exists():
        avail = sorted(q.stem for q in (PRESETS / kind).glob("*.json"))
        raise ValueError(f"landmark preset {kind}/{name} not found; available: {avail}")
    return json.loads(p.read_text())


def _merge(a, b):
    out = dict(a)
    for k, v in b.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def procgen_mesh(kind: str, preset: str | None, params: dict | None, lod: dict | None = None):
    """A src.procgen Mesh for one landmark (metres, Z up, origin at the base centre).

    type "kit" builds a recursive kit of src/kits: preset is "<kit>/<preset>" (or "<kit>"), params override the
    preset's, params["state"] is the deterioration 0..1 and params["seed"] the kit seed."""
    if kind == "kit":
        from src.kits.adapter import landmark_mesh
        kit, _, kp = (preset or "").partition("/")
        p = dict(params or {})
        seed, state = int(p.pop("seed", 1)), p.pop("state", None)
        return landmark_mesh(kit, kp or None, p, lod, seed=seed, state=state)
    from src import procgen
    doc = _preset(kind, preset) if preset else {}
    doc = _merge(doc, params or {})
    lod = lod or {}
    if kind == "spire_cluster":
        return procgen.spire_cluster(doc.get("spire_cluster", doc), grid_step_m=float(lod.get("grid_step_m", 1.2)))
    if kind == "lattice_tower":
        from src.procgen.lattice_tower import LatticeTowerParams, generate_lattice_tower
        return generate_lattice_tower(LatticeTowerParams.from_dict(doc), grid_size=int(lod.get("grid_size", 192)))
    if kind == "dome":
        from src.procgen.dome import DomeParameters, generate_dome
        return generate_dome(DomeParameters.from_dict(doc), grid_size=lod.get("grid_size", 96))
    if kind == "bridge":
        from src.procgen.bridge import BridgeParameters, generate_bridge
        return generate_bridge(BridgeParameters.from_dict(doc))
    if kind == "fountain":
        from src.procgen.fountain import FountainParams, generate_fountain
        return generate_fountain(FountainParams.from_dict(doc), grid_size=lod.get("grid_size", (112, 112, 64)))
    raise ValueError(f"landmark type {kind!r}: expected one of eiffel, osm_extrude, {', '.join(PROCGEN_TYPES)}")


def mesh_to_verts(mesh, x, y, z0, yaw_deg, mat_id, seed, scale=1.0):
    """src.procgen Mesh -> (N, STRIDE) float32 triangle soup for the renderer, placed at (x, y, z0), turned by yaw."""
    P = np.asarray(mesh.positions, np.float64)[np.asarray(mesh.faces).reshape(-1)] * scale
    N = np.asarray(mesh.normals, np.float64)[np.asarray(mesh.faces).reshape(-1)]
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    R = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
    P = P @ R.T + np.array([x, y, z0])
    N = N @ R.T
    out = np.zeros((len(P), STRIDE), np.float32)
    out[:, 0:3] = P
    out[:, 3:6] = N
    out[:, 6] = (P[:, 0] - x) + (P[:, 1] - y)          # planar uv in metres: facade patterns read the right scale
    out[:, 7] = P[:, 2] - z0
    out[:, 8] = mat_id
    out[:, 9] = seed
    return out


def _osm_extrude(lm, feats):
    """The OSM footprint named osm_name, extruded: a way, or every outer ring of a multipolygon relation (a cathedral
    mapped as a relation); with several matches the largest footprint wins."""
    from src.architecture.city import cap_polygon, extrude_ring, _ccw, _dedupe, _polygon_area
    name = lm["osm_name"]
    found = []
    for f in feats.get("landmarks", []) + feats.get("buildings", []):
        if f["tags"].get("name") != name:
            continue
        rings = [f["coords"]] if f["type"] == "way" else list(f.get("outers", []))
        rings = [_ccw(_dedupe(r)) for r in rings if len(r) >= 3]
        rings = [r for r in rings if len(r) >= 3]
        if rings:
            found.append((sum(abs(_polygon_area(r)) for r in rings), rings, f["tags"]))
    if not found:
        raise ValueError(f"landmark {lm['id']!r}: no OSM way or multipolygon named {name!r} in the scene's features")
    _, rings, tags = max(found, key=lambda x: x[0])
    tag_h = tags.get("height")
    if not lm.get("height_m") and tag_h is None:
        print(f"[landmarks] {lm['id']!r}: {name!r} has no height in OSM; extruded to 30 m. Give it height_m (or use a "
              f"procedural type) or it reads as one more block")
    try:
        h = float(lm.get("height_m") or str(tag_h if tag_h is not None else 30.0).replace("m", "").strip())
    except ValueError:
        h = 30.0
    gz = float(terrain_height(*np.concatenate(rings).mean(0)))
    mat = LANDMARK_MATERIALS[lm.get("material", "stone")]
    return np.concatenate([part for r in rings for part in (extrude_ring(r, gz, gz + h, mat, 0.37, h, 0.0),
                                                            cap_polygon(r, gz + h, mat, 0.37, h, 0.0))])


def buffer_name(lm: dict) -> str:
    """Renderer buffer of a landmark: its own namespace, so no id can collide with a layer's buffers."""
    return f"landmark_{lm['id']}"


def build_landmarks(cfg: dict, feats: dict) -> dict:
    """{buffer id: verts} in scene order."""
    out = {}
    for i, lm in enumerate(cfg.get("landmarks", [])):
        kind = lm["type"]
        if kind == "eiffel":
            from src.architecture.eiffel import build_tower
            out[buffer_name(lm)] = build_tower(lm["x"], lm["y"])
        elif kind == "osm_extrude":
            out[buffer_name(lm)] = _osm_extrude(lm, feats)
        else:
            mesh = procgen_mesh(kind, lm.get("preset"), lm.get("params"), lm.get("lod"))
            gz = float(terrain_height(lm["x"], lm["y"])) + float(lm.get("z_offset_m", 0.0))
            mat = LANDMARK_MATERIALS[lm.get("material", "stone")]
            out[buffer_name(lm)] = mesh_to_verts(mesh, lm["x"], lm["y"], gz, float(lm.get("yaw_deg", 0.0)), mat,
                                          float(lm.get("seed", 0.5 + 0.1 * i)))
    return out


def hero_materials(cfg: dict) -> tuple[int, ...]:
    """Material ids of the hero landmark (role "hero"); the core landmark materials for `eiffel`."""
    for lm in cfg.get("landmarks", []):
        if lm.get("role") == "hero":
            if lm["type"] == "eiffel":
                return (MATERIALS["tower"], MATERIALS["tower_lamp"])
            return (LANDMARK_MATERIALS[lm.get("material", "stone")],)
    return ()


_LATTICE: dict = {}


def leaflet_hits_landmark(P, cam, right=None, up=None, half_w=None, half_h=None):
    """Leaflet sheets that would paint the hero lattice landmark (its volume or a sightline through it), so they are
    dropped in 3D. Only the `eiffel` lattice has such a volume test; other scenes keep every sheet."""
    if "lm" not in _LATTICE:
        from src.core.common import load_config
        _LATTICE["lm"] = next((lm for lm in load_config().get("landmarks", [])
                               if lm.get("role") == "hero" and lm["type"] == "eiffel"), None)
    lm = _LATTICE["lm"]
    P = np.asarray(P, np.float64)
    if lm is None:
        return np.zeros(len(P), bool)
    from src.architecture.eiffel import leaflet_hits_tower
    off = np.array([lm["x"], lm["y"], 0.0])
    return leaflet_hits_tower(P - off, np.asarray(cam, np.float64).reshape(3) - off, right, up, half_w, half_h)


_HEIGHTS: dict = {}


def landmark_height(lm: dict) -> float:
    """Height (m) of a landmark entry: height_m if given; the engine tower's 330 m; else the generated mesh's top
    (built once per process)."""
    if "height_m" in lm:
        return float(lm["height_m"])
    if lm["type"] == "eiffel":
        return 330.0
    key = json.dumps([lm["type"], lm.get("preset"), lm.get("params"), lm.get("lod")], sort_keys=True)
    if key not in _HEIGHTS:
        if lm["type"] == "osm_extrude":
            _HEIGHTS[key] = float(lm.get("height_m", 30.0))
        else:
            m = procgen_mesh(lm["type"], lm.get("preset"), lm.get("params"), lm.get("lod"))
            _HEIGHTS[key] = float(np.asarray(m.positions)[:, 2].max())
    return _HEIGHTS[key]


def landmark_geometry(cfg: dict, lm: dict, feats: dict | None = None):
    """Public: the placed renderer vertices (N, 12) of one resolved landmark entry (positions in [:, :3], world
    metres; triangles). Tools (camera fit, catalogue thumbnails) use it instead of proxies."""
    if feats is None and lm["type"] == "osm_extrude":
        from src.architecture.city import load_features
        feats = load_features()
    return build_landmarks({"landmarks": [lm]}, feats or {})[buffer_name(lm)]
