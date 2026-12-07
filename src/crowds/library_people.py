"""People from the people library (A15): `scene.json::people` groups and the planes' people, drawn as billboards.

    "people": {"groups": [
        {"kind": "exodus", "preset": "night_trek", "seed": 3, "count": 40,
         "region": {"polygon": [[x, y], ...]} | {"path": [[x, y], ...], "path_width_m": 8}},
        {"kind": "lantern_bearers", "preset": "dense_candlelight", "patches": [1, 3], "on": "open",
         "depth_m": [250, 900], "count": [14, 30], "chance": 0.7}]}

A group either names its own region (local metres) or is scattered: `patches` patches (an int or [lo, hi]) placed by
the placement solver on visible ground (`on`, `depth_m`, src/core/placement.py::scatter), each a square sized for its
`count`. The planes' people (scene `plane_people`, src/scene/resolve.py) use the second form with their plane's band.
Everything is decided at load from the scene seed and the group seed, so any frame renders alone; the people
library makes every motion loop at the film's loop length.

Each person is one camera-facing quad of material PERSON_MAT. Vertex attributes (the 12-float layout of
src/architecture/city.py): uv in metres of the 0.6 x 1.8 box (1.8 x 0.6 lying), seed = shape code
(family + 6 * (build + 6 * (mirror + 2 * accessory bits))), p0 = walk phase (-1..1), p1 = clothing colour indices
(top + 128 * bottom + 16384 * accent) into the palette table `u_pplPal` (linear RGB, all palettes of
presets/people/palettes.json in file order). Lanterns and torches add a small flame quad (material 10) and a light.
"""
from __future__ import annotations

import math

import numpy as np

PERSON_MAT = 98
FAMILIES = ("walker", "standing", "stooped", "crouched", "seated", "prone")
# accessories with an outline in the shader, as bits of the shape code
ACC_BITS = {"backpack": 1, "bag": 2, "hat": 4, "umbrella": 8, "helmet": 16, "blanket": 32, "bundle": 64, "suitcase": 64,
            "cart_handle": 64, "cane": 128, "shovel": 128}
GLOW = {"lantern": (2.4, 1.3, 0.45), "torch": (3.0, 1.1, 0.3)}
MAX_LIGHTS = 24
STRIDE = 12


def palette_table():
    """[(name, role, index)] -> row, and the (n, 4) linear RGB table the shader indexes."""
    from src.people import palettes
    rows, index = [], {}
    for name, pal in palettes().items():
        for role in ("top", "bottom", "accent"):
            for k, rgb in enumerate(pal[role]):
                index[(name, role, tuple(round(float(c), 4) for c in rgb))] = len(rows)
                rows.append([float(c) ** 2.2 for c in rgb] + [1.0])
    return index, np.asarray(rows, np.float32)


def _pick(v, r):
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v):
        return int(r.integers(int(v[0]), int(v[1]) + 1))
    if isinstance(v, dict) and "choice" in v:
        return v["choice"][int(r.integers(0, len(v["choice"])))]
    if isinstance(v, dict) and "range" in v:
        return int(r.integers(int(v["range"][0]), int(v["range"][1]) + 1))
    return v


class LibraryPeople:
    def __init__(self, cfg: dict, feats: dict):
        from src import people
        from src.core.common import rng
        from src.core.ground import ground_height
        self.cfg = cfg
        loop_s = cfg["output"]["frames"] / cfg["output"]["fps"]
        groups = list((cfg.get("people") or {}).get("groups", []))
        planes = cfg.get("plane_people", [])
        index, self.palette = palette_table()
        self.inst, self.gz = [], []
        for gi, g in enumerate(groups + planes):
            r = rng(int(cfg["seed"]), 71, gi)
            if r.random() >= float(g.get("chance", 1.0)):
                continue
            preset = _pick(g.get("preset"), r) or people.list_presets(g["kind"])[0]
            count = _pick(g.get("count"), r)
            over = {"loop_s": loop_s}
            if count is not None:
                over["count"] = int(count)
            seed = int(g.get("seed", 1000 + gi))
            if "region" in g:
                areas = [g["region"]]
            else:
                areas = self._patches(cfg, feats, g, r, seed, count)
            for k, area in enumerate(areas):
                for p in people.build(g["kind"], preset, seed=seed + 7919 * k, area=area, overrides=over):
                    self.inst.append(p)
        self.n = len(self.inst)
        if not self.n:
            return
        P = self.inst
        self.gz = np.asarray(ground_height(np.array([p.x for p in P]), np.array([p.y for p in P])), np.float64)
        poses = people.poses()
        self.fam_of_pose = [FAMILIES.index(ps["billboard"]) for ps in poses]
        self.cols = np.array([index.get((p.palette, role, tuple(round(float(c), 4) for c in rgb)), 0)
                              for p in P for role, rgb in zip(("top", "bottom", "accent"), p.clothing)]).reshape(-1, 3)
        self.p1 = (self.cols[:, 0] + 128 * self.cols[:, 1] + 16384 * self.cols[:, 2]).astype(np.float32)
        self.acc = np.array([sum({v for a, v in ACC_BITS.items() if a in p.accessories}) for p in P], np.int64)
        self.glow = [next((GLOW[a] for a in ("torch", "lantern") if a in p.accessories), None) for p in P]
        self.hash = np.array([(p.phase * 7919.0 + p.x * 0.137 + p.y * 0.291) % 1.0 for p in P])

    @staticmethod
    def _patches(cfg, feats, g, r, seed, count):
        from src.core.placement import scatter
        from src.planes_lib import PLANE_DEPTHS
        n = max(1, int(_pick(g.get("patches", 1), r)))
        depth = g.get("depth_m") or PLANE_DEPTHS.get(g.get("plane", "mid"), (40.0, 900.0))
        pts = scatter(cfg, {"count": n, "depth_m": list(depth), "on": g.get("on", "any"), "spacing_m": 15.0}, feats, seed)
        side = max(8.0, 2.4 * math.sqrt(float(count or 30)))
        h = side / 2
        return [{"polygon": [[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h]]} for x, y, *_ in pts]

    @staticmethod
    def _walk(p, t):
        """Leg phase like people.walk_phase_at, with a whole number of strides per motion period (so it loops)."""
        from src import people
        from src.people.base import MOVING
        swing = people.poses()[people.pose_at(p, t)]["swing"]
        if p.behaviour not in MOVING or p.speed_mps <= 0 or p.period_s <= 0 or swing <= 0:
            return 0.0
        cycles = max(1, round(p.period_s * p.speed_mps / 1.4))
        return float(swing * math.sin(2 * math.pi * (p.phase + t * cycles / p.period_s)))

    def state(self, t):
        """Per person at t: position (n, 3), heading (n,), family (n,), walk phase (n,), visible (n,) bool."""
        from src import people
        pos = np.zeros((self.n, 3))
        head = np.zeros(self.n); fam = np.zeros(self.n, np.int64); walk = np.zeros(self.n); vis = np.zeros(self.n, bool)
        for i, p in enumerate(self.inst):
            pos[i] = people.position_at(p, t)
            head[i] = people.heading_at(p, t)
            fam[i] = self.fam_of_pose[people.pose_at(p, t)]
            walk[i] = self._walk(p, t)
            vis[i] = people.visibility_at(p, t) > self.hash[i]          # deterministic dither of the fade
        pos[:, 2] += self.gz
        return pos, head, fam, walk, vis

    def vertices(self, t, cam_right, cam_fwd):
        if not self.n:
            return np.zeros((0, STRIDE), np.float32)
        pos, head, fam, walk, vis = self.state(t)
        idx = np.where(vis)[0]
        scale = np.array([p.scale for p in self.inst])[idx]
        prone = fam[idx] == FAMILIES.index("prone")
        w = np.where(prone, 1.8, 0.6) * scale
        h = np.where(prone, 0.6, 1.8) * scale
        hd = np.radians(head[idx])
        mirror = ((np.cos(hd) * cam_right[0] + np.sin(hd) * cam_right[1]) < 0).astype(np.int64)
        code = fam[idx] + 6 * (np.array([p.silhouette for p in self.inst])[idx] + 6 * (mirror + 2 * self.acc[idx]))
        rx, ry = cam_right[0], cam_right[1]
        corners = [(-0.5, 0.0, 0.0, 0.0), (0.5, 0.0, 1.0, 0.0), (0.5, 1.0, 1.0, 1.0),
                   (-0.5, 0.0, 0.0, 0.0), (0.5, 1.0, 1.0, 1.0), (-0.5, 1.0, 0.0, 1.0)]
        V = np.zeros((len(idx), 6, STRIDE), np.float32)
        for k, (cx, cz, uu, vv) in enumerate(corners):
            V[:, k, 0] = pos[idx, 0] + rx * cx * w
            V[:, k, 1] = pos[idx, 1] + ry * cx * w
            V[:, k, 2] = pos[idx, 2] + cz * h
            V[:, k, 6] = uu * np.where(prone, 1.8, 0.6)
            V[:, k, 7] = vv * np.where(prone, 0.6, 1.8)
        V[:, :, 3] = -cam_fwd[0]; V[:, :, 4] = -cam_fwd[1]
        V[:, :, 8] = PERSON_MAT
        V[:, :, 9] = code[:, None]
        V[:, :, 10] = walk[idx][:, None]
        V[:, :, 11] = self.p1[idx][:, None]
        out = [V.reshape(-1, STRIDE)]
        # lanterns and torches: a small flame quad at hand height (material 10, the crowds' torch flame)
        fl = [i for i in idx if self.glow[i] is not None and fam[i] != FAMILIES.index("prone")]
        if fl:
            fl = np.array(fl)
            sc = np.array([self.inst[i].scale for i in fl])
            Q = np.zeros((len(fl), 6, STRIDE), np.float32)
            tw, th = 0.35, 0.55
            side = np.where(mirror[np.searchsorted(idx, fl)] == 1, -1.0, 1.0)
            for k, (cx, cz, uu, vv) in enumerate(corners):
                Q[:, k, 0] = pos[fl, 0] + rx * (cx * tw + 0.28 * side) * sc
                Q[:, k, 1] = pos[fl, 1] + ry * (cx * tw + 0.28 * side) * sc
                Q[:, k, 2] = pos[fl, 2] + (0.95 + cz * th * 0.6) * sc
                Q[:, k, 6] = uu * tw; Q[:, k, 7] = vv * th
            Q[:, :, 3] = -cam_fwd[0]; Q[:, :, 4] = -cam_fwd[1]
            Q[:, :, 8] = 10
            Q[:, :, 9] = self.hash[fl][:, None]
            out.append(Q.reshape(-1, STRIDE))
        return np.concatenate(out)

    def lights(self, t, cam_pos):
        """(pos (n, 4), col (n, 4)) of the nearest lanterns / torches (at most MAX_LIGHTS)."""
        ids = [i for i in range(self.n) if self.glow[i] is not None]
        if not ids:
            return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)
        from src import people
        P = np.array([people.position_at(self.inst[i], t) for i in ids]) + np.c_[np.zeros((len(ids), 2)), self.gz[ids]]
        order = np.argsort(np.hypot(P[:, 0] - cam_pos[0], P[:, 1] - cam_pos[1]))[:MAX_LIGHTS]
        pos = np.c_[P[order, :2], P[order, 2] + 1.1, np.full(len(order), 7.0)].astype(np.float32)
        flick = [0.85 + 0.15 * math.sin(t * 7.0 + 40.0 * self.hash[ids[k]]) for k in order]
        col = np.array([[*(np.array(self.glow[ids[k]]) * 0.6 * f), 0.0] for k, f in zip(order, flick)], np.float32)
        return pos, col
