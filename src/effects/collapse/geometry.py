"""collapse (A21 reference): a building split into blocks that fall, drift, tumble and rest as a mound."""
from __future__ import annotations

import numpy as np

G = 9.81
MAX_CHUNKS = 600

# unit cube [-0.5, 0.5]^3 as 12 triangles (ccw from outside) and the normal of each vertex
_C = np.array([[x, y, z] for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)])
_FACES = [((0, 2, 6, 4), (0, 0, -1)), ((1, 5, 7, 3), (0, 0, 1)), ((0, 4, 5, 1), (0, -1, 0)),
          ((2, 3, 7, 6), (0, 1, 0)), ((0, 1, 3, 2), (-1, 0, 0)), ((4, 6, 7, 5), (1, 0, 0))]
_TRI = np.array([_C[q[j]] for q, _ in _FACES for j in (0, 1, 2, 0, 2, 3)])          # (36, 3)
_NRM = np.array([n for _, n in _FACES for _ in range(6)], float)                    # (36, 3)


def _inside(ring, pts):
    """Even-odd point in polygon for pts (n, 2)."""
    x, y = pts[:, 0:1], pts[:, 1:2]
    a, b = ring, np.roll(ring, -1, axis=0)
    cross = ((a[:, 1] > y) != (b[:, 1] > y)) & (x < (b[:, 0] - a[:, 0]) * (y - a[:, 1]) / (b[:, 1] - a[:, 1] + 1e-12) + a[:, 0])
    return cross.sum(axis=1) % 2 == 1


def build(building: dict, params: dict, seed: int):
    """Blocks filling the building (cells of chunk_m on its footprint, floors of chunk_m), each with its fall."""
    r = np.random.default_rng([int(seed), 5113])
    ring, z0, h = np.asarray(building["ring"], float), building["z0"], max(building["h"], 2.0)
    s = float(params.get("chunk_m", 6.0))
    lo, hi = ring.min(0), ring.max(0)
    area = abs(0.5 * np.sum(ring[:, 0] * np.roll(ring[:, 1], -1) - np.roll(ring[:, 0], -1) * ring[:, 1]))
    s = max(s, (area * h / MAX_CHUNKS) ** (1 / 3))                    # cap the block count on big buildings
    gx, gy = np.meshgrid(np.arange(lo[0] + s / 2, hi[0], s), np.arange(lo[1] + s / 2, hi[1], s))
    cells = np.stack([gx.ravel(), gy.ravel()], 1)
    cells = cells[_inside(ring, cells)] if len(cells) else cells
    if not len(cells):
        cells = ring.mean(0, keepdims=True)
    nz = max(1, int(round(h / s)))
    sz = h / nz
    c = np.array([(x, y, z0 + (k + 0.5) * sz) for x, y in cells for k in range(nz)], float)
    n = len(c)
    size = np.stack([np.full(n, s), np.full(n, s), np.full(n, sz)], 1) * r.uniform(0.75, 1.0, (n, 3))
    # rest: a mound on the footprint, centre highest, spread a little beyond it
    cen = ring.mean(0)
    toward = params.get("toward")
    bias = np.zeros(2)
    if toward is not None:
        d = np.asarray(toward, float) - cen
        bias = d / (np.linalg.norm(d) + 1e-9)
    spread = float(params.get("spread_mps", 3.0))
    v = r.normal(0.0, spread * 0.5, (n, 2)) + bias * spread
    order = np.argsort(c[:, 2])                                       # pile order: lower blocks land first
    pile = np.zeros(n)
    pile[order] = np.arange(n) / max(n, 1) * h * float(params.get("pile_frac", 0.25))
    release = float(params.get("delay_s", 1.2)) * (1.0 - (c[:, 2] - z0) / h) * r.uniform(0.6, 1.0, n)   # base fails first
    rest_z = z0 + pile + size[:, 2] / 2
    t_fall = np.sqrt(np.maximum(2 * (c[:, 2] - rest_z), 0.0) / G)
    return {"c": c, "size": size, "v": v, "release": release, "t_fall": t_fall, "rest_z": rest_z,
            "spin": r.normal(0.0, 1.5, (n, 3)), "seed": (float(building["seed"]) * 7.31 + 0.137) % 1.0,   # not the building's: it is hidden
            "mat": float(params.get("material", 90))}


def _rot(a):
    """Rotation matrices (n, 3, 3) from xyz angles (n, 3)."""
    cx, cy, cz = np.cos(a).T
    sx, sy, sz = np.sin(a).T
    o, z = np.ones_like(cx), np.zeros_like(cx)
    Rx = np.stack([o, z, z, z, cx, -sx, z, sx, cx], 1).reshape(-1, 3, 3)
    Ry = np.stack([cy, z, sy, z, o, z, -sy, z, cy], 1).reshape(-1, 3, 3)
    Rz = np.stack([cz, -sz, z, sz, cz, z, z, z, o], 1).reshape(-1, 3, 3)
    return Rz @ Ry @ Rx


def frame(state, phase, envelope, local_t, params):
    """Verts (n * 36, 12) of the blocks at local time local_t (s since the window start)."""
    s = np.clip(local_t - state["release"], 0.0, None)               # time falling
    sf = np.minimum(s, state["t_fall"])                              # ... until it lands
    pos = state["c"].copy()
    pos[:, :2] += state["v"] * sf[:, None]
    pos[:, 2] = np.maximum(state["c"][:, 2] - 0.5 * G * sf ** 2, state["rest_z"])
    R = _rot(state["spin"] * sf[:, None])
    local = _TRI[None, :, :] * state["size"][:, None, :]             # (n, 36, 3)
    P = np.einsum("nij,nkj->nki", R, local) + pos[:, None, :]
    N = np.einsum("nij,kj->nki", R, _NRM)
    n = len(pos)
    out = np.zeros((n, 36, 12), np.float32)
    out[..., 0:3], out[..., 3:6] = P, N
    out[..., 6:8] = local[..., :2] / 3.0
    out[..., 8], out[..., 9] = state["mat"], state["seed"]
    out[..., 10] = (np.arange(n)[:, None] * 0.618) % 1.0                # p0: per-block variation
    return out.reshape(-1, 12)
