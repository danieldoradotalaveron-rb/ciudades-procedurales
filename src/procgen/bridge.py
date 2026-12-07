"""Generic parametric bridge: stone arch, suspension or steel truss.

Contract exception: the common procgen contract asks for ``min(z) == 0``.
Bridges do not satisfy it. Here ``z = 0`` is the water surface, the deck top
sits at ``deck_height_m`` above it, and piers or tower legs go down to
``z = -pier_depth_m`` (at most 2 m), so ``min(z)`` is ``-pier_depth_m``.
The bridge axis runs along X and is centred on the origin (x in
[-length/2, +length/2]); Y is across the deck.

Optional ``damage`` block (absent, ``None`` or ``{}`` = the intact bridge, bit-identical to the output before the block
existed). Keys, all optional:

* ``gaps``: ``[{"at": 0..1, "width_m": w}]``. ``at`` is the centre as a fraction of the length from the -X end. The deck
  and everything it carries inside the gap are gone: arch infill (the span's arch), hangers (their upper stubs stay
  hanging from the cable), truss chords, verticals and diagonals. Piers, towers and cables stay. A gap is clipped to
  keep 2 m at both ends, so the bounding box does not change.
* ``deck_tilt_deg`` (0..60): the deck next to every gap droops towards it by that angle over (at most) 20 % of the
  length, never below 0.3 m over the water.
* ``missing_hangers`` (suspension only): that many hangers snap, nearest to the first gap (or to mid-span); each leaves
  an upper stub on the cable and a lower stub on the deck.
* ``collapsed_span`` (bool): each gap's deck is not lost but lies as a slab hinged at the gap's -X edge, fallen to the
  water. Without ``gaps``, one gap is made in the middle (one arch span, one truss panel, 10 % of a suspension deck).

``min(z)`` is still ``-pier_depth_m`` and the extent is unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Mapping

import numpy as np

from .mesh import Mesh, make_mesh, merge_meshes

BRIDGE_TYPES = ("arch", "suspension", "truss")
MAX_PIER_DEPTH_M = 2.0
DAMAGE_KEYS = ("gaps", "deck_tilt_deg", "missing_hangers", "collapsed_span")
_END_KEEP_M = 2.0                # a gap never reaches closer than this to either end
_MIN_WATER_CLEARANCE_M = 0.3
_ARCH_SAMPLES = 16
_CABLE_SAMPLES = 24
_CROWN_THICKNESS_M = 0.8

# (sx, sy, sz) bit corners of a hexahedron and its six quad faces.
_FACES = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))


@dataclass(frozen=True)
class BridgeParameters:
    bridge_type: str
    length_m: float
    deck_width_m: float
    deck_height_m: float
    deck_thickness_m: float = 1.0
    pier_depth_m: float = MAX_PIER_DEPTH_M
    material: str = "bridge_structure"
    # arch
    arch_count: int = 0
    arch_rise_m: float = 0.0
    pier_thickness_m: float = 0.0
    # suspension
    tower_height_m: float = 0.0
    cable_sag_m: float = 0.0
    hanger_spacing_m: float = 0.0
    # truss
    truss_depth_m: float = 0.0
    panel_count: int = 0
    # optional damage block (see the module docstring); None / {} = intact
    damage: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.bridge_type not in BRIDGE_TYPES:
            raise ValueError(f"bridge_type must be one of {BRIDGE_TYPES}, got {self.bridge_type!r}")
        for name in ("length_m", "deck_width_m", "deck_height_m", "deck_thickness_m", "pier_depth_m"):
            v = getattr(self, name)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not np.isfinite(v) or v <= 0:
                raise ValueError(f"{name} must be a finite positive number")
        if self.pier_depth_m > MAX_PIER_DEPTH_M:
            raise ValueError(f"pier_depth_m must be <= {MAX_PIER_DEPTH_M}")
        if self.deck_thickness_m >= self.deck_height_m:
            raise ValueError("deck_thickness_m must be smaller than deck_height_m")
        if not isinstance(self.material, str) or not self.material.strip():
            raise ValueError("material must be a non-empty string")
        need = {
            "arch": ("arch_rise_m", "pier_thickness_m"),
            "suspension": ("tower_height_m", "cable_sag_m", "hanger_spacing_m"),
            "truss": ("truss_depth_m",),
        }[self.bridge_type]
        for name in need:
            v = getattr(self, name)
            if not np.isfinite(v) or v <= 0:
                raise ValueError(f"{name} must be positive for a {self.bridge_type} bridge")
        count = {"arch": "arch_count", "truss": "panel_count"}.get(self.bridge_type)
        if count and (not isinstance(getattr(self, count), int) or getattr(self, count) < 1):
            raise ValueError(f"{count} must be an integer >= 1")
        if self.bridge_type == "arch":
            span = (self.length_m - self.arch_count * self.pier_thickness_m) / self.arch_count
            if span <= 0:
                raise ValueError("piers leave no room for the arch spans")
            if self.springing_z < 0 or self.arch_rise_m > span / 2:
                raise ValueError("arch_rise_m does not fit between the water and the deck, or exceeds half a span")
        if self.bridge_type == "suspension" and self.cable_sag_m >= self.tower_height_m:
            raise ValueError("cable_sag_m must be smaller than tower_height_m")
        if self.damage:
            self._check_damage()

    def _check_damage(self) -> None:
        d = self.damage
        if not isinstance(d, Mapping):
            raise ValueError("damage must be a mapping")
        unknown = set(d) - set(DAMAGE_KEYS)
        if unknown:
            raise ValueError(f"unknown damage keys: {sorted(unknown)}")
        for g in d.get("gaps", []):
            if not isinstance(g, Mapping) or set(g) - {"at", "width_m"} or "at" not in g or "width_m" not in g:
                raise ValueError("each gap is {'at': 0..1, 'width_m': w}")
            if not (isinstance(g["at"], (int, float)) and 0.0 < g["at"] < 1.0):
                raise ValueError("gap 'at' must be a number in (0, 1)")
            if not (isinstance(g["width_m"], (int, float)) and 0.0 < g["width_m"] <= 0.6 * self.length_m):
                raise ValueError("gap 'width_m' must be in (0, 0.6 * length_m]")
        t = d.get("deck_tilt_deg", 0.0)
        if not (isinstance(t, (int, float)) and not isinstance(t, bool) and 0.0 <= t <= 60.0):
            raise ValueError("deck_tilt_deg must be in [0, 60]")
        m = d.get("missing_hangers", 0)
        if not (isinstance(m, int) and not isinstance(m, bool) and m >= 0):
            raise ValueError("missing_hangers must be an integer >= 0")
        if m and self.bridge_type != "suspension":
            raise ValueError("missing_hangers only applies to a suspension bridge")
        if not isinstance(d.get("collapsed_span", False), bool):
            raise ValueError("collapsed_span must be a boolean")

    @property
    def springing_z(self) -> float:
        return self.deck_height_m - self.deck_thickness_m - self.arch_rise_m - _CROWN_THICKNESS_M

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "BridgeParameters":
        if not isinstance(d, Mapping):
            raise ValueError("bridge parameters must be a mapping")
        names = {f.name for f in fields(cls)}
        data = {k: v for k, v in d.items() if not k.startswith("_")}
        unknown = set(data) - names
        if unknown:
            raise ValueError(f"unknown bridge parameters: {sorted(unknown)}")
        for req in ("bridge_type", "length_m", "deck_width_m", "deck_height_m"):
            if req not in data:
                raise ValueError(f"missing required parameter {req!r}")
        return cls(**data)


def _hexahedron(xz: list[tuple[float, float]], y0: float, y1: float) -> tuple[np.ndarray, np.ndarray]:
    """Extrude a convex quad given in the XZ plane (order: a, b, c, d around it) along Y."""
    a, b, c, d = xz
    # bit corners: sx selects a/b edge side, sz selects first/second pair, sy selects y.
    pts = {}
    ring = [a, b, c, d]
    for sx, sz, idx in ((0, 0, 0), (1, 0, 1), (1, 1, 2), (0, 1, 3)):
        for sy, y in ((0, y0), (1, y1)):
            pts[(sx, sy, sz)] = (ring[idx][0], y, ring[idx][1])
    verts = np.array([pts[(i & 1, (i >> 1) & 1, (i >> 2) & 1)] for i in range(8)], dtype=np.float64)
    centre = verts.mean(axis=0)
    tris = []
    for q in _FACES:
        p = verts[list(q)]
        n = np.cross(p[1] - p[0], p[2] - p[0])
        order = q if np.dot(n, p.mean(axis=0) - centre) > 0 else q[::-1]
        tris += [(order[0], order[1], order[2]), (order[0], order[2], order[3])]
    return verts, np.array(tris, dtype=np.int32)


def _box(x0, x1, y0, y1, z0, z1):
    return _hexahedron([(x0, z0), (x1, z0), (x1, z1), (x0, z1)], y0, y1)


def _beam(p0, p1, y0, y1, h):
    """Beam from p0 to p1 (x, z) with thickness h in the XZ plane, spanning y0..y1."""
    d = np.array([p1[0] - p0[0], p1[1] - p0[1]], dtype=np.float64)
    d /= np.linalg.norm(d)
    n = np.array([-d[1], d[0]]) * h / 2
    return _hexahedron(
        [(p0[0] - n[0], p0[1] - n[1]), (p1[0] - n[0], p1[1] - n[1]),
         (p1[0] + n[0], p1[1] + n[1]), (p0[0] + n[0], p0[1] + n[1])], y0, y1)


def _assemble(parts: list[tuple[np.ndarray, np.ndarray]], material: str) -> Mesh:
    meshes = [make_mesh(v.astype(np.float32), f, material) for v, f in parts]
    return merge_meshes(meshes, material)


def _gaps(p: BridgeParameters) -> list[tuple[float, float]]:
    """Sorted, merged, clipped gap intervals [x0, x1] (empty for an intact bridge)."""
    d = p.damage or {}
    L = p.length_m
    raw = [(-L / 2 + g["at"] * L - g["width_m"] / 2, -L / 2 + g["at"] * L + g["width_m"] / 2) for g in d.get("gaps", [])]
    if not raw and d.get("collapsed_span"):
        w = {"arch": (L - p.arch_count * p.pier_thickness_m) / p.arch_count if p.bridge_type == "arch" else 0.0,
             "truss": L / p.panel_count if p.bridge_type == "truss" else 0.0,
             "suspension": 0.1 * L}[p.bridge_type]
        if p.bridge_type == "arch":                        # the middle span, between its piers
            i = p.arch_count // 2
            x0 = -L / 2 + p.pier_thickness_m / 2 + i * (w + p.pier_thickness_m)
            raw = [(x0, x0 + w)]
        elif p.bridge_type == "truss":
            i = p.panel_count // 2
            raw = [(-L / 2 + i * w + 0.25, -L / 2 + (i + 1) * w - 0.25)]
        else:
            raw = [(-w / 2, w / 2)]
    lo, hi = -L / 2 + _END_KEEP_M, L / 2 - _END_KEEP_M
    out: list[tuple[float, float]] = []
    for a, b in sorted((max(a, lo), min(b, hi)) for a, b in raw):
        if b - a < 0.1:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _in_gap(x: float, gaps: list[tuple[float, float]]) -> bool:
    return any(a < x < b for a, b in gaps)


def _overlaps_gap(x0: float, x1: float, gaps: list[tuple[float, float]]) -> bool:
    return any(x0 < b and x1 > a for a, b in gaps)


def _pieces(x0: float, x1: float, gaps: list[tuple[float, float]]) -> list[tuple[float, float, bool, bool]]:
    """[x0, x1] minus the gaps: (a, b, touches_gap_at_a, touches_gap_at_b)."""
    out, cur, gap_before = [], x0, False
    for a, b in gaps:
        if b <= cur or a >= x1:
            continue
        if a > cur + 1e-9:
            out.append((cur, a, gap_before, True))
        cur, gap_before = b, True
    if cur < x1 - 1e-9:
        out.append((cur, x1, gap_before, False))
    return out


def _deck(p: BridgeParameters, x0: float, x1: float, zt: float, zb: float, yh: float, gaps) -> list:
    """The deck slab from x0 to x1 (top zt, bottom zb) with the damage applied: gaps cut out, drooping edges, the
    fallen slab of ``collapsed_span``. With no gaps this is the single original box."""
    d = p.damage or {}
    if not gaps:
        return [_box(x0, x1, -yh, yh, zb, zt)]
    t = zt - zb
    tilt = np.radians(float(d.get("deck_tilt_deg", 0.0)))
    droop_max = 0.2 * p.length_m
    parts = []
    for a, b, ga, gb in _pieces(x0, x1, gaps):
        dl_a = min(droop_max, 0.5 * (b - a)) if (ga and tilt > 0) else 0.0
        dl_b = min(droop_max, 0.5 * (b - a)) if (gb and tilt > 0) else 0.0
        drop_cap = max(zb - _MIN_WATER_CLEARANCE_M, 0.0)
        parts.append(_box(a + dl_a, b - dl_b, -yh, yh, zb, zt))
        if dl_b:
            drop = min(dl_b * np.tan(tilt), drop_cap)
            parts.append(_hexahedron([(b - dl_b, zb), (b, zb - drop), (b, zt - drop), (b - dl_b, zt)], -yh, yh))
        if dl_a:
            drop = min(dl_a * np.tan(tilt), drop_cap)
            parts.append(_hexahedron([(a, zb - drop), (a + dl_a, zb), (a + dl_a, zt), (a, zt - drop)], -yh, yh))
    if d.get("collapsed_span"):
        for a, b in gaps:                                  # hinged at the -X edge, fallen into the water
            lowz = _MIN_WATER_CLEARANCE_M
            parts.append(_hexahedron([(a, zb), (b, lowz), (b, lowz + t), (a, zt)], -yh, yh))
    return parts


def _arch(p: BridgeParameters):
    L, W, H, t, n, pt = p.length_m, p.deck_width_m, p.deck_height_m, p.deck_thickness_m, p.arch_count, p.pier_thickness_m
    top, zs, rise = H - t, p.springing_z, p.arch_rise_m
    yh = W / 2
    gaps = _gaps(p)
    parts = _deck(p, -L / 2, L / 2, H, top, yh, gaps)
    span = (L - n * pt) / n
    x = -L / 2
    for i in range(n + 1):
        w = pt / 2 if i in (0, n) else pt
        x0, x1 = (x, x + w)
        parts.append(_box(x0, x1, -yh * 0.9, yh * 0.9, -p.pier_depth_m, top))
        x = x1
        if i < n:
            a, b = x, x + span
            xs = np.linspace(a, b, _ARCH_SAMPLES + 1)
            zc = zs + rise * np.sqrt(np.clip(1 - ((xs - (a + b) / 2) / (span / 2)) ** 2, 0, 1))
            for k in range(_ARCH_SAMPLES):
                if gaps and _in_gap(0.5 * (xs[k] + xs[k + 1]), gaps):
                    continue                                      # infill under a missing deck / span
                parts.append(_hexahedron([(xs[k], zc[k]), (xs[k + 1], zc[k + 1]), (xs[k + 1], top), (xs[k], top)], -yh, yh))
            x = b
    return parts


def _snapped_hangers(p: BridgeParameters, xt: float, gaps) -> set[float]:
    """x of the ``missing_hangers`` hangers that snap: the nearest to the first gap (to mid-span without gaps)."""
    n = int((p.damage or {}).get("missing_hangers", 0))
    if not n:
        return set()
    k = int(np.floor(xt / p.hanger_spacing_m))
    xs = [i * p.hanger_spacing_m for i in range(-k, k + 1) if not _in_gap(i * p.hanger_spacing_m, gaps)]
    c = 0.5 * (gaps[0][0] + gaps[0][1]) if gaps else 0.0
    xs.sort(key=lambda x: (abs(x - c), x))
    return set(xs[:n])


def _suspension(p: BridgeParameters):
    L, W, H, t = p.length_m, p.deck_width_m, p.deck_height_m, p.deck_thickness_m
    T, sag = p.tower_height_m, p.cable_sag_m
    yh = W / 2
    xt = 0.3 * L
    zt = H + T
    gaps = _gaps(p)
    parts = _deck(p, -L / 2, L / 2, H, H - t, yh, gaps)
    leg = max(1.5, W * 0.1)
    for sx in (-1, 1):
        for sy in (-1, 1):
            yc = sy * yh
            parts.append(_box(sx * xt - leg, sx * xt + leg, yc - leg, yc + leg, -p.pier_depth_m, zt))
        parts.append(_box(sx * xt - leg, sx * xt + leg, -yh, yh, zt - 2 * leg, zt))
    cable_r = 0.5
    snapped = _snapped_hangers(p, xt, gaps)
    xs = np.linspace(-xt, xt, _CABLE_SAMPLES + 1)
    zc = zt - 1.0 - sag * (1 - (xs / xt) ** 2)  # cable centre 1 m below the tower top
    for sy in (-1, 1):
        yc = sy * yh
        pts = [(-L / 2 + 0.5, H + 0.6)] + list(zip(xs, zc)) + [(L / 2 - 0.5, H + 0.6)]
        for a, b in zip(pts[:-1], pts[1:]):
            parts.append(_beam(a, b, yc - cable_r, yc + cable_r, 2 * cable_r))
        k = int(np.floor(xt / p.hanger_spacing_m))
        for i in range(-k, k + 1):
            hx = i * p.hanger_spacing_m
            hz = zt - 1.0 - sag * (1 - (hx / xt) ** 2)
            if hx in snapped or _in_gap(hx, gaps):                # snapped: stubs from the cable and from the deck
                gone = _in_gap(hx, gaps)
                parts.append(_box(hx - 0.15, hx + 0.15, yc - 0.15, yc + 0.15, hz - 0.3 * (hz - H), hz))
                if not gone:
                    parts.append(_box(hx - 0.15, hx + 0.15, yc - 0.15, yc + 0.15, H, H + 0.2 * (hz - H)))
                continue
            parts.append(_box(hx - 0.15, hx + 0.15, yc - 0.15, yc + 0.15, H, hz))
    return parts


def _truss(p: BridgeParameters):
    L, W, H, t, D, n = p.length_m, p.deck_width_m, p.deck_height_m, p.deck_thickness_m, p.truss_depth_m, p.panel_count
    yh = W / 2
    m = 0.5  # member thickness
    gaps = _gaps(p)
    parts = _deck(p, -L / 2, L / 2, H, H - t, yh, gaps)
    for x0, x1 in ((-L / 2, -L / 2 + 3), (L / 2 - 3, L / 2)):
        parts.append(_box(x0, x1, -yh * 0.9, yh * 0.9, -p.pier_depth_m, H - t))
    xs = np.linspace(-L / 2 + m / 2, L / 2 - m / 2, n + 1)
    for sy in (-1, 1):
        y0, y1 = sy * yh - m / 2, sy * yh + m / 2
        for a, b, _, _ in _pieces(-L / 2, L / 2, gaps):
            parts.append(_box(a, b, y0, y1, H, H + m))
            parts.append(_box(a, b, y0, y1, H + D - m, H + D))
        for i, x in enumerate(xs):
            if gaps and _in_gap(x, gaps):
                continue
            parts.append(_box(x - m / 2, x + m / 2, y0, y1, H, H + D))
        for i in range(n):
            a, b = (xs[i], xs[i + 1])
            if gaps and _overlaps_gap(a, b, gaps):
                continue
            lo, hi = (H + m / 2, H + D - m / 2)
            pa, pb = ((a, lo), (b, hi)) if i % 2 == 0 else ((a, hi), (b, lo))
            parts.append(_beam(pa, pb, y0, y1, m))
    return parts


def generate_bridge(params: BridgeParameters) -> Mesh:
    """Build a bridge mesh (metres, Z up, axis along X, centred at the origin).

    ``z = 0`` is the water; ``min(z) == -pier_depth_m`` (<= 2 m), NOT 0: this is
    the documented exception to the common procgen ``min(z) == 0`` contract.
    The deck top is at ``deck_height_m``. No marching cubes: the mesh is built
    directly from boxes, beams and extruded quads, so it is exact and deterministic.
    """
    builder = {"arch": _arch, "suspension": _suspension, "truss": _truss}[params.bridge_type]
    return _assemble(builder(params), params.material)
