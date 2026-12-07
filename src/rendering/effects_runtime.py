"""Effects runtime (A18-A20): scene.json::effects -> what is active this frame, where, and how strongly.

    "effects": [{"id": "fall_1", "use": "tremor", "target": {"landmark": "tower"},
                 "window": {"at_event": "blast_1", "plus_s": 0.2, "dur_s": 2.5}, "envelope": "decay",
                 "params": {"amp_m": 1.5, "hz": 7}, "seed": 2}]

An effect type is a folder src/effects/<type>/ (the EFFECTS agent's library) with any of:

    effect.py      GPU_PARAMS = ["amp_m", "hz", ...]   (up to 8 numbers packed into the shader uniforms, in order)
    vertex.glsl    void effect_<type>_vertex(int i, inout vec3 P, inout vec3 N, int mat)
    surface.glsl   void effect_<type>_surface(int i, vec3 P, vec3 N, int mat, float seed, inout vec3 albedo,
                                              inout vec3 emis, inout float rough, inout float thin, inout float wet)
    post.py        def apply(img, mask, phase, envelope, params, seed, t) -> img     (uint8 RGB art grid, float mask)
    geometry.py    def build(building, params, seed) -> state      (once per target building; pure)
                   def frame(state, phase, envelope, local_t, params) -> verts (n, 12) float32 (city.py layout)
                   HIDE = True    the target buildings vanish from the window start (their pieces replace them)

Geometry (A21): `building` is {"index", "ring" (n, 2) ccw, "z0", "h", "seed", "center", "radius"} with the height
and per-building seed the city builder uses, so the pieces start exactly where the building stood. The verts of
every active geometry effect are drawn as the dynamic buffer "fx_geometry" (two-sided, also in the reflection and
the clay); materials are the detail ones (90-97, e.g. 90 broken concrete), so the class map reads them as detail.
A geometry effect persists after its window (phase 1: the rubble stays, the building stays hidden) until the loop
ends, unless "persist": false; output.loop_blend_frames covers the seam. Hidden buildings are matched in the
G-buffer vertex shader by their per-building seed (u_fxHide, up to MAX_HIDE).

Integration (A22): effect.py may also declare, all optional and pure:

    EMITS = [{"type": "flash", "plus_s": 0.1, "dur_s": 0.3, "amp": 0.3}, ...]
        timeline events the effect adds (src/timeline.py), timed from its window start and placed ("at") at its
        target point; the scene entry's own "emits" replaces the list ([] = none). Ids are "<effect id>.<k>".
    def lights(phase, envelope, regions, params, local_t) -> [(x, y, z, radius_m, r, g, b), ...]
        point lights while the window is on (light group "effects", trimmed last).
    def camera(phase, envelope, params, local_t) -> (dx_m, dy_m, dz_m, dyaw_rad, dpitch_rad)
        a kick added to the film camera (src/core/common.py::camera_state); scene entry "camera_kick" scales it.
    def sound(r, params, sr) -> mono float array
        a sound placed at the window start + distance / 340 m/s, panned to the target (src/audio/synth.py);
        scene entry "gain_db" adds to it.

The class map needs nothing: geometry pieces use detail materials, vertex effects move geometry that keeps its own.

In GLSL an effect reads its slot i: u_fxRegion[i] (cx, cy, radius_m, z_top_m), u_fxPhase[i] (phase 0..1, envelope
0..1, seed, local time s), u_fxA[i] / u_fxB[i] (GPU_PARAMS 0-3 / 4-7), and fx_region(i, P) (1 inside the region,
soft 10 % edge, 0 above z_top). Up to MAX_SLOTS active slots per frame; a multi-building target takes one slot per
building. With no effects the shaders run exactly as before (u_fxN = 0).

Targets: {"landmark": id} | {"region": {"center": [x, y] | {"event": id} | {"landmark": id}, "radius_m", "z_max_m"}}
| {"buildings": {"near": [x, y] | {"event": id} | {"landmark": id}, "radius_m": 80, "max": 3}} | {"screen": ...}
(post only: the whole frame). Windows: {"t_s", "dur_s"} or {"at_event", "plus_s", "dur_s"}; "loop": true repeats
every loop. Envelopes: linear, ramp_hold, decay, pulse, stutter, hold - or src/effects/envelopes.py::<name>(phase).
"""
from __future__ import annotations

import importlib
import json
import math
from pathlib import Path

import numpy as np

EFFECTS_DIR = Path(__file__).resolve().parents[1] / "effects"
MAX_SLOTS = 16
MAX_HIDE = 32


# ----------------------------------------------------------------------------- discovery and GLSL splicing
def effect_types() -> list[str]:
    if not EFFECTS_DIR.is_dir():
        return []
    return sorted(d.name for d in EFFECTS_DIR.iterdir() if d.is_dir() and not d.name.startswith("_")
                  and any((d / f).exists() for f in ("effect.py", "vertex.glsl", "surface.glsl", "post.py", "geometry.py")))


def type_code(name: str) -> int:
    return effect_types().index(name) + 1


def _glsl(kind: str) -> list[tuple[str, str]]:
    return [(n, (EFFECTS_DIR / n / f"{kind}.glsl").read_text()) for n in effect_types()
            if (EFFECTS_DIR / n / f"{kind}.glsl").exists()]


_DECLS = """
uniform int  u_fxN;
uniform int  u_fxType[16];
uniform vec4 u_fxRegion[16];
uniform vec4 u_fxPhase[16];
uniform vec4 u_fxA[16];
uniform vec4 u_fxB[16];
float fx_region(int i, vec3 P) {
    vec4 r = u_fxRegion[i];
    float d = length(P.xy - r.xy);
    return (1.0 - smoothstep(r.z * 0.9, r.z, d)) * (P.z <= r.w ? 1.0 : 0.0);
}
"""


_HIDE = """
uniform int   u_fxHideN;
uniform float u_fxHide[32];
bool effects_hidden(float seed, int mat) {     // a building replaced by a geometry effect (facade, roof, chimney...)
    if (!(mat == 5 || mat == 6 || mat == 7 || mat == 16 || mat == 17 || mat == 18 || mat == 19 || mat == 90)) return false;
    for (int k = 0; k < u_fxHideN; k++) if (seed == u_fxHide[k]) return true;
    return false;
}
"""


def vertex_code() -> str:
    plugs = _glsl("vertex")
    calls = "".join(f"        if (u_fxType[i] == {type_code(n)}) effect_{n}_vertex(i, P, N, mat);\n" for n, _ in plugs)
    return (_DECLS + _HIDE + "\n".join(src for _, src in plugs) +
            "\nvoid effects_vertex(inout vec3 P, inout vec3 N, int mat) {\n"
            "    for (int i = 0; i < u_fxN; i++) {\n" + calls + "    }\n}\n")


def surface_code() -> str:
    plugs = _glsl("surface")
    calls = "".join(f"        if (u_fxType[i] == {type_code(n)}) effect_{n}_surface(i, P, N, mat, seed, albedo, emis, rough, thin, wet);\n"
                    for n, _ in plugs)
    return (_DECLS + "\n".join(src for _, src in plugs) +
            "\nvoid effects_surface(vec3 P, vec3 N, int mat, float seed, inout vec3 albedo, inout vec3 emis,\n"
            "                     inout float rough, inout float thin, inout float wet) {\n"
            "    for (int i = 0; i < u_fxN; i++) {\n" + calls + "    }\n}\n")


# ----------------------------------------------------------------------------- envelopes
def envelope(name: str, phase: float, seed: float = 0.0) -> float:
    p = min(max(phase, 0.0), 1.0)
    try:
        mod = importlib.import_module("src.effects.envelopes")
        if hasattr(mod, name):
            return float(getattr(mod, name)(p))
    except ModuleNotFoundError:
        pass
    if name == "linear":
        return p
    if name == "ramp_hold":
        return min(1.0, p / 0.15)
    if name == "decay":
        return math.exp(-4.0 * p)
    if name == "pulse":
        return 0.5 - 0.5 * math.cos(2 * math.pi * p)
    if name == "stutter":
        k = int(p * 24)
        return 1.0 if (math.sin(k * 12.9898 + seed * 78.233) * 43758.5453) % 1.0 > 0.35 else 0.0
    return 1.0                                               # hold


# ----------------------------------------------------------------------------- the runtime
class EffectsRuntime:
    def __init__(self, cfg: dict, feats: dict):
        self.cfg = cfg
        self.effects = []
        loop_s = cfg["output"]["frames"] / cfg["output"]["fps"]
        self.loop_s = loop_s
        types = effect_types()
        for e in _scene_effects(cfg):
            if e["use"] not in types:
                raise ValueError(f"effects.{e.get('id')}: unknown effect type {e['use']!r}; available: {types}")
            t0, dur = self._window(e.get("window", {}))
            gp = self._gpu_params(e["use"], e.get("params", {}))
            regions = self._regions(e.get("target", {}), feats)
            rec = {"spec": e, "code": type_code(e["use"]), "t0": t0, "dur": dur, "regions": regions,
                   "gpu": gp, "seed": float(e.get("seed", 0)) % 1000.0,
                   "loop": bool(e.get("window", {}).get("loop", False)), "geom": None}
            if (EFFECTS_DIR / e["use"] / "geometry.py").exists():
                mod = importlib.import_module(f"src.effects.{e['use']}.geometry")
                blds = self._target_buildings(e.get("target", {}), feats)
                rec["geom"] = {"mod": mod, "hide": [b["seed"] for b in blds] if getattr(mod, "HIDE", True) else [],
                               "persist": bool(e.get("persist", True)) and not rec["loop"],
                               "states": [mod.build(b, e.get("params", {}), int(e.get("seed", 0)) * 7919 + b["index"])
                                          for b in blds]}
            self.effects.append(rec)
        self.has_geometry = any(e["geom"] is not None for e in self.effects)

    def _window(self, w):
        from src.timeline import timeline
        return _window(self.cfg, w, timeline(self.cfg))

    @staticmethod
    def _gpu_params(kind, params):
        try:
            names = list(importlib.import_module(f"src.effects.{kind}.effect").GPU_PARAMS)
        except (ModuleNotFoundError, AttributeError):
            names = []
        vals = [float(params.get(n, 0.0)) for n in names[:8]]
        return (vals + [0.0] * 8)[:8]

    def _point(self, ref):
        if isinstance(ref, (list, tuple)):
            return float(ref[0]), float(ref[1])
        if "event" in ref:
            from src.timeline import timeline
            at = timeline(self.cfg)[ref["event"]]["at"]
            return float(at["xy"][0]), float(at["xy"][1])
        lm = next(m for m in self.cfg.get("landmarks", []) if m["id"] == ref["landmark"])
        return float(lm["x"]), float(lm["y"])

    def _regions(self, target, feats):
        """[(cx, cy, radius_m, z_top_m)]; the screen target has none (post only)."""
        from src.core.common import terrain_height
        if not target or "screen" in target:
            return []
        if "landmark" in target:
            from src.architecture.landmarks import landmark_geometry
            lm = next(m for m in self.cfg.get("landmarks", []) if m["id"] == target["landmark"])
            v = landmark_geometry(self.cfg, lm, feats)
            xy = v[:, :2]
            c = xy.min(0) + (xy.max(0) - xy.min(0)) / 2
            r = float(np.linalg.norm(xy - c, axis=1).max()) * 1.05 + 1.0
            return [(float(c[0]), float(c[1]), r, float(v[:, 2].max()) + 1.0)]
        if "region" in target:
            g = target["region"]
            cx, cy = self._point(g["center"])
            zt = float(terrain_height(cx, cy)) + float(g.get("z_max_m", 1e4))
            return [(cx, cy, float(g.get("radius_m", 50.0)), zt)]
        if "buildings" in target:
            return [(b["center"][0], b["center"][1], b["radius"] * 1.1 + 1.0, 1e4)
                    for b in self._target_buildings(target, feats)]
        raise ValueError(f"effects: unknown target {target}")

    def _target_buildings(self, target, feats):
        """The OSM buildings an effect acts on, nearest first, as the city builder made them (see the docstring).
        {"buildings": {"near", "radius_m", "max"}}; a region or a landmark target takes the buildings whose centre
        lies inside it (at most "max", default 3), so a geometry effect can bring down the block around a landmark."""
        if "buildings" in target:
            g = target["buildings"]
            px, py = self._point(g["near"])
            rad, n = float(g.get("radius_m", 80.0)), int(g.get("max", 3))
        elif "region" in target or "landmark" in target:
            regs = self._regions({k: target[k] for k in ("region", "landmark") if k in target}, feats)
            if not regs:
                return []
            px, py, rad = regs[0][0], regs[0][1], regs[0][2]
            n = int(target.get("max", 3))
        else:
            return []
        rows = []
        for i, f in enumerate(feats.get("buildings", [])):
            if f["type"] != "way" or len(f["coords"]) < 3:
                continue
            c = np.asarray(f["coords"], np.float64)
            cen = c.mean(0)
            d = float(np.hypot(cen[0] - px, cen[1] - py))
            if d <= rad:
                rows.append((d, i))
        rows.sort()
        return [b for b in (building_record(self.cfg, feats, i) for _, i in rows[:n]) if b is not None]

    def active(self, t: float):
        """[(effect, phase, envelope)] active at film time t."""
        out = []
        for e in self.effects:
            tt = (t - e["t0"]) % self.loop_s if e["loop"] else t - e["t0"]
            if 0.0 <= tt <= e["dur"]:
                ph = tt / e["dur"]
                out.append((e, ph, envelope(e["spec"].get("envelope", "hold"), ph, e["seed"])))
        return out

    def _geom_active(self, t: float):
        """[(effect, phase, envelope, local_t)] of the geometry effects that are drawn at t (persisting ones too)."""
        out = []
        for e in self.effects:
            if e["geom"] is None:
                continue
            tt = (t - e["t0"]) % self.loop_s if e["loop"] else t - e["t0"]
            if tt < 0.0 or (tt > e["dur"] and not e["geom"]["persist"]):
                continue
            ph = min(tt / e["dur"], 1.0)
            out.append((e, ph, envelope(e["spec"].get("envelope", "hold"), ph, e["seed"]), min(tt, e["dur"])))
        return out

    def geometry(self, t: float) -> np.ndarray:
        """Verts (n, 12) of every geometry effect at film time t (A21; empty when none is on)."""
        parts = [e["geom"]["mod"].frame(s, ph, env, lt, e["spec"].get("params", {}))
                 for e, ph, env, lt in self._geom_active(t) for s in e["geom"]["states"]]
        parts = [np.asarray(p, np.float32).reshape(-1, 12) for p in parts if len(p)]
        return np.concatenate(parts) if parts else np.zeros((0, 12), np.float32)

    def hidden(self, t: float) -> list[float]:
        """Per-building seeds of the buildings a geometry effect has replaced at t."""
        return [s for e, *_ in self._geom_active(t) for s in e["geom"]["hide"]][:MAX_HIDE]

    def lights(self, t: float):
        """(pos (n, 4), col (n, 4)) of the effects' point lights at t (A22), in the engine's light format."""
        pos, col = [], []
        for e, ph, env in self.active(t):
            fn = _hook(e["spec"]["use"], "lights")
            if fn is None:
                continue
            for x, y, z, rad, r, g, b in fn(ph, env, e["regions"], e["spec"].get("params", {}), ph * e["dur"]):
                pos.append((x, y, z, rad)); col.append((r, g, b, 0.0))
        return np.asarray(pos, np.float32).reshape(-1, 4), np.asarray(col, np.float32).reshape(-1, 4)

    def audio(self, scene, r, n_samples, sr):
        """Stereo (n_samples, 2) of every effect's sound (A22), placed and panned from the camera (src/audio)."""
        from src.audio import space
        from src.audio.dsp import C_SOUND
        out = np.zeros((n_samples, 2), np.float32)
        for e in self.effects:
            fn = _hook(e["spec"]["use"], "sound")
            if fn is None:
                continue
            clip = np.asarray(fn(r, e["spec"].get("params", {}), sr), np.float32)
            if e["regions"]:
                cx, cy, rad, zt = e["regions"][0]
                dist, _ = scene.rel(cx, cy)
                pan, delay, gain = scene.pan(cx, cy), dist / C_SOUND, space.distance_gain(dist)
            else:
                pan, delay, gain = 0.0, 0.0, 1.0
            gain *= 10 ** (float(e["spec"].get("gain_db", 0.0)) / 20)
            space.place_panned(out, clip * gain, e["t0"] + delay, pan)
        return out

    def uniforms(self, t: float) -> dict:
        types, reg, pha, a, b = [], [], [], [], []
        for e, ph, env in self.active(t):
            for r in e["regions"]:
                if len(types) >= MAX_SLOTS:
                    break
                types.append(e["code"]); reg.append(r)
                pha.append((ph, env, e["seed"], ph * e["dur"]))
                a.append(tuple(e["gpu"][:4])); b.append(tuple(e["gpu"][4:]))
        n = len(types)
        pad = MAX_SLOTS - n
        f4 = lambda rows: np.asarray(list(rows) + [(0.0, 0.0, 0.0, 0.0)] * pad, np.float32)
        hide = self.hidden(t)
        return {"u_fxN": n, "u_fxType": np.asarray(types + [0] * pad, np.int32), "u_fxRegion": f4(reg),
                "u_fxPhase": f4(pha), "u_fxA": f4(a), "u_fxB": f4(b), "u_fxHideN": len(hide),
                "u_fxHide": np.asarray(hide + [0.0] * (MAX_HIDE - len(hide)), np.float32)}

    # ---- post (A20)
    def post(self, img, aov, t):
        """Apply the post.py of the active effects to the art-grid image, with a world-region mask from the AOVs."""
        act = [(e, ph, env) for e, ph, env in self.active(t) if (EFFECTS_DIR / e["spec"]["use"] / "post.py").exists()]
        if not act:
            return img
        H, W = img.shape[:2]
        P = None
        for e, ph, env in act:
            mod = importlib.import_module(f"src.effects.{e['spec']['use']}.post")
            if e["regions"]:
                if P is None:
                    P = self._world_xy(aov, t, W, H)
                mask = np.zeros((H, W), np.float32)
                for cx, cy, r, zt in e["regions"]:
                    d = np.hypot(P[..., 0] - cx, P[..., 1] - cy)
                    m = np.clip((r - d) / max(0.1 * r, 1e-3), 0.0, 1.0) * (P[..., 2] <= zt)
                    mask = np.maximum(mask, m.astype(np.float32))
            else:
                mask = np.ones((H, W), np.float32)
            img = mod.apply(img, mask, ph, env, e["spec"].get("params", {}), e["seed"], t)
        return img

    def _world_xy(self, aov, t, W, H):
        """World position (H, W, 3) per art pixel from the AOV view depth and the frame's camera."""
        import cv2
        from src.core.common import camera_state, look_matrices
        o = self.cfg["output"]
        cam = camera_state(self.cfg, (t / self.loop_s) % 1.0)
        view, proj, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], o["width"] / o["height"],
                                                   cam["near"], cam["far"], roll=cam.get("roll", 0.0))
        depth = cv2.resize(np.asarray(aov["gbuf"][2][..., 3], np.float32), (W, H), interpolation=cv2.INTER_NEAREST)
        inv = np.linalg.inv(proj @ view)
        ys, xs = np.mgrid[0:H, 0:W]
        ndc = np.stack([(xs + 0.5) / W * 2 - 1, 1 - (ys + 0.5) / H * 2, np.ones_like(xs, float), np.ones_like(xs, float)], -1)
        far = ndc.reshape(-1, 4) @ inv.T
        far = far[:, :3] / far[:, 3:4]
        D = far - cam["pos"]
        D /= np.linalg.norm(D, axis=1, keepdims=True)
        dist = depth.reshape(-1) / np.maximum(D @ fwd, 1e-4)
        P = cam["pos"] + D * dist[:, None]
        P[depth.reshape(-1) <= 0] = 1e9                        # sky: outside every region
        return P.reshape(H, W, 3)


def building_record(cfg: dict, feats: dict, i: int):
    """OSM building `i` as src/architecture/city.py::build_city makes it: footprint (ccw), ground, wall height
    (style, imputed heights, damage) and the per-building seed its vertices carry. None for a degenerate footprint."""
    from src.architecture.city import _ccw, _dedupe, building_height
    from src.architecture.city_style import building_damage, city_style
    from src.core.common import rng, terrain_height
    from src.geography.heights import load as load_heights
    f = feats["buildings"][i]
    ring = _dedupe(f["coords"])
    if len(ring) < 3:
        return None
    ring = _ccw(ring)
    style = city_style(cfg)
    r = rng(cfg["seed"], 11, i)
    bseed = float(r.random())
    h = building_height(f["tags"], r, 0.0, style)
    if f["id"] in load_heights(cfg) and "height" not in f["tags"] and "building:levels" not in f["tags"]:
        h = load_heights(cfg)[f["id"]]
    h, _, _ = building_damage(style, cfg["seed"], i, h)
    cen = ring.mean(axis=0)
    return {"index": i, "ring": ring, "z0": float(terrain_height(*cen)), "h": float(h), "seed": bseed,
            "center": (float(cen[0]), float(cen[1])), "radius": float(np.linalg.norm(ring - cen, axis=1).max())}


# ----------------------------------------------------------------------------- integration hooks (A22)
def _scene_effects(cfg):
    from src.event_types import scene_effects
    return scene_effects(cfg)


def _hook(kind: str, name: str):
    """effect.py attribute `name` of effect type `kind`, or None."""
    try:
        return getattr(importlib.import_module(f"src.effects.{kind}.effect"), name, None)
    except ModuleNotFoundError:
        return None


def _window(cfg, w, tl):
    """(t0, dur) of an effect window against the timeline `tl`."""
    loop_s = cfg["output"]["frames"] / cfg["output"]["fps"]
    if "at_event" in w:
        t0 = float(tl[w["at_event"]]["t_s"]) + float(w.get("plus_s", 0.0))
    else:
        t0 = float(w.get("t_s", 0.0))
    return t0, max(1e-3, float(w.get("dur_s", loop_s)))


def _target_point(cfg, target, tl):
    """A representative ground point of a target without the city data (for emitted events), or None."""
    ref = None
    if "landmark" in target:
        ref = {"landmark": target["landmark"]}
    elif "region" in target:
        ref = target["region"].get("center")
    elif "buildings" in target:
        ref = target["buildings"].get("near")
    if ref is None:
        return None
    if isinstance(ref, (list, tuple)):
        return [float(ref[0]), float(ref[1])]
    if "event" in ref:
        at = tl[ref["event"]].get("at", {})
        return [float(at["xy"][0]), float(at["xy"][1])] if "xy" in at else None
    lm = next((m for m in cfg.get("landmarks", []) if m["id"] == ref.get("landmark")), None)
    return [float(lm["x"]), float(lm["y"])] if lm is not None and "x" in lm else None


def emitted_events(cfg: dict, tl) -> list[dict]:
    """Timeline events added by the scene's effects (EMITS), against the scene's own timeline `tl`."""
    out = []
    for e in _scene_effects(cfg):
        emits = e["emits"] if "emits" in e else (_hook(e["use"], "EMITS") or [])
        if not emits:
            continue
        t0, _ = _window(cfg, e.get("window", {}), tl)
        at = _target_point(cfg, e.get("target", {}), tl)
        for k, ev in enumerate(emits):
            ev = {kk: vv for kk, vv in ev.items() if kk != "plus_s"}
            ev.update({"id": f"{e['id']}.{k}", "t_s": round(t0 + float(emits[k].get("plus_s", 0.0)), 6)})
            if at is not None and "at" not in ev:
                ev["at"] = {"xy": at}
            out.append(ev)
    return out


def camera_kick(cfg: dict, t_norm: float):
    """(dpos (3,), dyaw, dpitch) the scene's effects add to the camera at t_norm; zeros when none has a hook."""
    hooks = [(e, _hook(e["use"], "camera")) for e in _scene_effects(cfg)]
    hooks = [(e, fn) for e, fn in hooks if fn is not None and float(e.get("camera_kick", 1.0)) != 0.0]
    d = np.zeros(3)
    yaw = pitch = 0.0
    if not hooks:
        return d, yaw, pitch
    from src.timeline import timeline
    tl = timeline(cfg)
    loop_s = cfg["output"]["frames"] / cfg["output"]["fps"]
    t = t_norm * loop_s
    for e, fn in hooks:
        t0, dur = _window(cfg, e.get("window", {}), tl)
        tt = (t - t0) % loop_s if e.get("window", {}).get("loop") else t - t0
        if not 0.0 <= tt <= dur:
            continue
        ph = tt / dur
        k = float(e.get("camera_kick", 1.0))
        dx, dy, dz, dyw, dp = fn(ph, envelope(e.get("envelope", "hold"), ph, float(e.get("seed", 0)) % 1000.0),
                                 e.get("params", {}), tt)
        d += k * np.array([dx, dy, dz]); yaw += k * dyw; pitch += k * dp
    return d, yaw, pitch
