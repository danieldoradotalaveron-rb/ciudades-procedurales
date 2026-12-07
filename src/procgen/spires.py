"""Generic spire / tower cluster generator: towers plus an optional base body.

``spire_cluster(spec)`` turns plain data into a mesh with SDF + marching cubes.
It serves a basilica with many towers, a two-tower cathedral, a skyscraper
cluster, minarets or a castle; everything place-specific lives in the spec
(see ``presets/landmarks/*.json``), never here.

Spec (all lengths in metres, Z up, ground at z = 0, the mesh is shifted so
``min(z) == 0``)::

    {
      "material": "stone",                      # optional
      "towers": [{
        "x": 0, "y": 0,
        "height": 120.0,        # to the very tip, finial included
        "base_radius": 5.0,     # apothem of the section at the foot
        "tip_radius": 1.0,      # floor on the radius: keeps the tip thick enough
                                # for marching cubes (thin tips lose height)
        "section": "round",     # "round" or an integer number of sides >= 3
        "rotation_deg": 0,      # optional, for polygonal sections
        "shaft_fraction": 0.35, # optional: share of the shaft at full width
        "taper_exponent": 0.7,  # optional: 1 = linear taper, <1 = fuller
        "finial": {"kind": "ball", "radius": 3}          # optional
                 | {"kind": "spike", "length": 12, "radius": 1}
                 | {"kind": "cross", "length": 20, "arm_span": 8,
                    "thickness": 1.4, "base_radius": 3}
      }],
      "body": [                                  # optional list of parts
        {"kind": "box", "center": [0, 0], "size": [30, 100], "height": 40,
         "corner_radius": 1},
        {"kind": "extrude", "footprint": [[0, 0], [40, 0], [40, 20]],
         "height": 25}
      ]
    }
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np
from numpy.typing import NDArray

from .mesh import Mesh, make_mesh, vertex_normals
from .sdf import capsule, rounded_box, sphere, union

MAX_GRID_CELLS = 60_000_000
_FINIALS = ("ball", "spike", "cross")


def _num(d: Mapping[str, Any], key: str, default: float | None = None, *, positive: bool = False) -> float:
    value = d.get(key, default)
    if value is None:
        raise ValueError(f"missing required field {key!r}")
    try:
        value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key!r} must be a number") from exc
    if not math.isfinite(value) or (positive and value <= 0):
        raise ValueError(f"{key!r} must be finite" + (" and positive" if positive else ""))
    return value


def _finial_length(tower: Mapping[str, Any]) -> float:
    fin = tower.get("finial")
    if not fin:
        return 0.0
    kind = fin.get("kind")
    if kind not in _FINIALS:
        raise ValueError(f"finial kind must be one of {_FINIALS}")
    return _num(fin, "radius", positive=True) if kind == "ball" else _num(fin, "length", positive=True)


def validate_spec(spec: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` if the spec is not usable."""

    towers = spec.get("towers")
    if not towers and not spec.get("body"):
        raise ValueError("spec needs at least one tower or body part")
    for i, t in enumerate(towers or ()):
        _num(t, "x"), _num(t, "y")
        h = _num(t, "height", positive=True)
        r0 = _num(t, "base_radius", positive=True)
        r1 = _num(t, "tip_radius", r0, positive=True)
        if r1 > r0:
            raise ValueError(f"tower {i}: tip_radius must not exceed base_radius")
        section = t.get("section", "round")
        if section != "round" and not (isinstance(section, int) and section >= 3):
            raise ValueError(f"tower {i}: section must be 'round' or an integer >= 3")
        flen = _finial_length(t)
        if flen >= h:
            raise ValueError(f"tower {i}: finial is taller than the tower")
        _num(t, "shaft_fraction", 0.35)
        _num(t, "taper_exponent", 0.7, positive=True)
        if not 0.0 <= _num(t, "shaft_fraction", 0.35) <= 1.0:
            raise ValueError(f"tower {i}: shaft_fraction must be in [0, 1]")
    for i, part in enumerate(spec.get("body") or ()):
        kind = part.get("kind")
        _num(part, "height", positive=True)
        if kind == "box":
            if len(part.get("center", ())) != 2 or len(part.get("size", ())) != 2:
                raise ValueError(f"body {i}: box needs 2-vectors center and size")
            if min(float(v) for v in part["size"]) <= 0:
                raise ValueError(f"body {i}: size must be positive")
        elif kind == "extrude":
            fp = part.get("footprint", ())
            if len(fp) < 3 or any(len(v) != 2 for v in fp):
                raise ValueError(f"body {i}: footprint needs at least 3 [x, y] vertices")
        else:
            raise ValueError(f"body {i}: kind must be 'box' or 'extrude'")


def _section_distance(q: NDArray[np.float64], section: Any, rotation_deg: float, apothem: NDArray | float):
    x, y = q[..., 0], q[..., 1]
    if section == "round":
        return np.hypot(x, y) - apothem
    n = int(section)
    d = None
    for k in range(n):
        a = math.radians(rotation_deg) + 2.0 * math.pi * k / n
        v = x * math.cos(a) + y * math.sin(a)
        d = v if d is None else np.maximum(d, v)
    return d - apothem


def _tower_sdf(p: NDArray[np.float64], t: Mapping[str, Any]) -> NDArray[np.float64]:
    """Tapered spindle capped at z=0, with an optional finial on top."""

    h = float(t["height"])
    r0 = float(t["base_radius"])
    r1 = float(t.get("tip_radius", r0))
    fin = t.get("finial") or {}
    kind = fin.get("kind")
    flen = _finial_length(t)
    zs = h - flen  # top of the shaft
    q = p - np.array([float(t["x"]), float(t["y"]), 0.0])
    u = np.clip(q[..., 2] / zs, 0.0, 1.0)
    full = float(t.get("shaft_fraction", 0.35))
    expo = float(t.get("taper_exponent", 0.7))
    profile = np.where(u < full, 1.0, ((1.0 - u) / max(1.0 - full, 1e-9)) ** expo)
    r = np.maximum(r0 * profile, r1)
    d = _section_distance(q, t.get("section", "round"), float(t.get("rotation_deg", 0.0)), r)
    shaft = np.maximum(d, np.maximum(q[..., 2] - zs, -q[..., 2]))
    shaft = shaft * 0.8  # profile slope is not unit; keeps the field conservative
    parts = [shaft]
    if kind == "ball":
        parts.append(sphere(q, (0.0, 0.0, zs), float(fin["radius"])))
    elif kind == "spike":
        rad = float(fin.get("radius", r1))
        parts.append(capsule(q, (0, 0, zs), (0, 0, h - rad), rad))
    elif kind == "cross":
        th = float(fin.get("thickness", r1))
        span = float(fin["arm_span"]) / 2.0
        if fin.get("base_radius"):
            parts.append(sphere(q, (0.0, 0.0, zs), float(fin["base_radius"])))
        zc = zs + 0.62 * flen
        parts.append(capsule(q, (0, 0, zs), (0, 0, h - th), th))
        parts.append(capsule(q, (-span, 0, zc), (span, 0, zc), th))
        parts.append(sphere(q, (0.0, 0.0, h - th), th))
    return union(parts)


def _polygon_distance(xy: NDArray[np.float64], poly: NDArray[np.float64]) -> NDArray[np.float64]:
    """Signed distance to a simple polygon (negative inside), vectorised."""

    x, y = xy[..., 0], xy[..., 1]
    d = (x - poly[0, 0]) ** 2 + (y - poly[0, 1]) ** 2
    sign = np.ones_like(x)
    n = len(poly)
    j = n - 1
    for i in range(n):
        ex, ey = poly[j, 0] - poly[i, 0], poly[j, 1] - poly[i, 1]
        wx, wy = x - poly[i, 0], y - poly[i, 1]
        t = np.clip((wx * ex + wy * ey) / (ex * ex + ey * ey), 0.0, 1.0)
        d = np.minimum(d, (wx - ex * t) ** 2 + (wy - ey * t) ** 2)
        c = (y >= poly[i, 1], y < poly[j, 1], ex * wy > ey * wx)
        flip = (c[0] & c[1] & c[2]) | (~c[0] & ~c[1] & ~c[2])
        sign = np.where(flip, -sign, sign)
        j = i
    return sign * np.sqrt(d)


def _body_sdf(p: NDArray[np.float64], part: Mapping[str, Any]) -> NDArray[np.float64]:
    h = float(part["height"])
    if part["kind"] == "box":
        cx, cy = (float(v) for v in part["center"])
        sx, sy = (float(v) / 2.0 for v in part["size"])
        d = rounded_box(p, (cx, cy, h / 2.0), (sx, sy, h / 2.0), float(part.get("corner_radius", 0.0)))
    else:
        poly = np.asarray(part["footprint"], dtype=np.float64)
        d2 = _polygon_distance(p[..., :2], poly)
        dz = np.abs(p[..., 2] - h / 2.0) - h / 2.0
        d = np.minimum(np.maximum(d2, dz), 0.0) + np.hypot(np.maximum(d2, 0.0), np.maximum(dz, 0.0))
    return np.maximum(d, -p[..., 2])


def spire_cluster_sdf(points: NDArray[np.floating], spec: Mapping[str, Any]) -> NDArray[np.float64]:
    """Negative inside. Towers are exact to within a 0.8 slope factor."""

    p = np.asarray(points, dtype=np.float64)
    if p.shape[-1:] != (3,):
        raise ValueError("points must end in an XYZ axis of length 3")
    validate_spec(spec)
    fields = [_tower_sdf(p, t) for t in spec.get("towers") or ()]
    fields += [_body_sdf(p, b) for b in spec.get("body") or ()]
    return union(fields)


def spec_bounds(spec: Mapping[str, Any]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Axis-aligned bounds (lo, hi) of everything the spec can fill."""

    lo = np.array([np.inf, np.inf, 0.0])
    hi = np.array([-np.inf, -np.inf, 0.0])
    for t in spec.get("towers") or ():
        r = float(t["base_radius"]) * 1.5
        fin = t.get("finial") or {}
        r = max(r, float(fin.get("arm_span", 0.0)) / 2.0 + float(fin.get("thickness", 0.0)))
        lo[:2] = np.minimum(lo[:2], (t["x"] - r, t["y"] - r))
        hi[:2] = np.maximum(hi[:2], (t["x"] + r, t["y"] + r))
        hi[2] = max(hi[2], float(t["height"]))
    for b in spec.get("body") or ():
        if b["kind"] == "box":
            c, s = np.asarray(b["center"], float), np.asarray(b["size"], float) / 2.0
            lo[:2], hi[:2] = np.minimum(lo[:2], c - s), np.maximum(hi[:2], c + s)
        else:
            fp = np.asarray(b["footprint"], float)
            lo[:2], hi[:2] = np.minimum(lo[:2], fp.min(0)), np.maximum(hi[:2], fp.max(0))
        hi[2] = max(hi[2], float(b["height"]))
    return lo, hi


def spire_cluster(
    spec: Mapping[str, Any], *, grid_step_m: float = 1.2, material: str | None = None
) -> Mesh:
    """Extract the cluster SDF with Lewiner marching cubes (deterministic).

    ``grid_step_m`` is the LOD. At coarse steps thin finials lose up to about one
    step of height; raise ``tip_radius`` or the finial thickness in the spec to
    keep tips solid.
    """

    try:
        from skimage.measure import marching_cubes
    except ImportError as exc:  # pragma: no cover - host dependency
        raise RuntimeError(
            "spire_cluster requires scikit-image; install src/procgen/REQUIREMENTS.txt"
        ) from exc

    validate_spec(spec)
    step = float(grid_step_m)
    if not math.isfinite(step) or step <= 0:
        raise ValueError("grid_step_m must be finite and positive")
    lo, hi = spec_bounds(spec)
    pad = 3.0 * step
    lo, hi = lo - pad, hi + pad
    lo[2] = -pad
    counts = np.maximum(np.ceil((hi - lo) / step).astype(int) + 1, 8)
    if int(np.prod(counts)) > MAX_GRID_CELLS:
        raise ValueError("grid too large; increase grid_step_m")
    xs, ys, zs = (np.linspace(lo[i], lo[i] + (counts[i] - 1) * step, counts[i]) for i in range(3))
    z, y, x = np.meshgrid(zs, ys, xs, indexing="ij")
    field = spire_cluster_sdf(np.stack((x, y, z), axis=-1), spec).astype(np.float32)
    spacing = (step, step, step)
    vertices_zyx, faces, _, _ = marching_cubes(
        field, level=0.0, spacing=spacing, method="lewiner", allow_degenerate=False
    )
    vertices = vertices_zyx[:, ::-1].astype(np.float64)
    vertices += np.array([xs[0], ys[0], zs[0]])
    triangles = faces[:, (0, 2, 1)]
    probe = vertex_normals(vertices, triangles)
    eps = step * 0.2
    if np.median(spire_cluster_sdf(vertices + eps * probe, spec)
                 - spire_cluster_sdf(vertices - eps * probe, spec)) < 0:
        triangles = triangles[:, (0, 2, 1)]
    vertices[:, 2] -= vertices[:, 2].min()
    return make_mesh(vertices, triangles, material or str(spec.get("material", "stone")))
