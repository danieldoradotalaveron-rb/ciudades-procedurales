"""Shared pieces of the people library: instances, regions, params, placement, motion and billboard mapping.

Pure and deterministic: numpy only, no GL and no engine imports. Metres, Z up, heading in degrees (0 = +x, CCW).
Everything place-specific is data (regions are passed in, palettes and presets are JSON); nothing here names a place.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from src.details.base import resolve_ranges, seeded_rng  # same seeding / range convention as the details library

ROOT = Path(__file__).resolve().parents[2]
PRESET_ROOT = ROOT / "presets" / "people"

BEHAVIOURS = ("stand", "wait", "shuffle", "wander", "walk", "flee", "carry", "dig", "sit")
LINEAR = ("walk", "flee", "carry")           # sawtooth travel along the heading (wraps: see visibility_at)
MOVING = ("wander", "walk", "flee", "carry")  # legs move (walk phase p0 != 0)
AGES = ("adult", "child", "elder")
ACCESSORIES = ("backpack", "blanket", "bag", "lantern", "cane", "suitcase", "bundle", "flower", "hat", "scarf",
               "umbrella", "shovel", "torch", "vest", "helmet", "toy", "cart_handle")
STATURE_M = {"adult": (1.55, 1.88), "elder": (1.50, 1.74), "child": (0.95, 1.35)}
SILHOUETTES = 6                               # body-build variants (shoulder width / head size), index in 0..5
FACINGS = ("path", "centre", "outward", "random")
ART_PX_DOT = 3.0                              # below this a figure is a dot (matches the 3 px rule of the brief)


# ------------------------------------------------------------------------------------------- data tables
def _load(name: str) -> dict:
    return json.loads((PRESET_ROOT / name).read_text(encoding="utf-8"))


_CACHE: dict[str, Any] = {}


def palettes() -> dict[str, dict[str, list[list[float]]]]:
    if "pal" not in _CACHE:
        _CACHE["pal"] = _load("palettes.json")["palettes"]
    return _CACHE["pal"]


def poses() -> list[dict]:
    if "poses" not in _CACHE:
        _CACHE["poses"] = _load("poses.json")["poses"]
    return _CACHE["poses"]


def pose_index(name: str) -> int:
    for i, p in enumerate(poses()):
        if p["name"] == name:
            return i
    raise ValueError(f"unknown pose {name!r}; have {[p['name'] for p in poses()]}")


def list_presets(kind: str) -> list[str]:
    d = PRESET_ROOT / kind
    return sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []


def load_preset(kind: str, preset: str) -> dict:
    p = PRESET_ROOT / kind / f"{preset}.json"
    if not p.is_file():
        raise ValueError(f"unknown preset {kind}/{preset}; have {list_presets(kind)}")
    return json.loads(p.read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------------------- the instance
@dataclass(frozen=True, slots=True)
class PersonInstance:
    """One person. Units: metres, degrees, seconds. ``x, y`` is the rest position (centre of the motion) in the local
    frame of the region and ``z`` the offset above the local ground (0 = on it; the engine adds terrain height)."""

    kind: str
    group: int
    x: float
    y: float
    z: float
    heading_deg: float          # facing and direction of travel
    age: str                    # adult | child | elder
    height_m: float             # standing stature
    pose: int                   # index into poses() (the pose table)
    pose_alt: int               # second pose used by "dig" (-1 = none), see pose_at
    clothing: tuple             # ((r,g,b) top, (r,g,b) bottom, (r,g,b) accent), floats 0..1 from a named palette
    palette: str
    accessories: tuple          # sorted names from ACCESSORIES
    behaviour: str              # one of BEHAVIOURS
    phase: float                # 0..1 deterministic phase
    period_s: float             # period of the motion (position_at(t + period_s) == position_at(t))
    amp_m: float                # maximum displacement from (x, y) at any time (travel half-span for LINEAR)
    speed_mps: float            # ground speed implied by amp/period (0 for static behaviours)
    silhouette: int             # body-build variant 0..SILHOUETTES-1
    scale: float                # billboard scale = figure_height_m / 1.8 (the crowds convention)

    @property
    def figure_height_m(self) -> float:
        return self.height_m * poses()[self.pose]["height_factor"]


# ------------------------------------------------------------------------------------------- region
def _pip(pts: np.ndarray, poly: np.ndarray) -> np.ndarray:
    """Vectorised crossing-number point-in-polygon. pts (n,2), poly (m,2)."""
    x, y = pts[:, 0], pts[:, 1]
    inside = np.zeros(len(pts), dtype=bool)
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi, xj, yj = poly[i, 0], poly[i, 1], poly[j, 0], poly[j, 1]
        cond = (yi > y) != (yj > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = (xj - xi) * (y - yi) / (yj - yi) + xi
        inside ^= cond & (x < xint)
        j = i
    return inside


def _dist_to_path(pts: np.ndarray, path: np.ndarray) -> np.ndarray:
    best = np.full(len(pts), np.inf)
    for a, b in zip(path[:-1], path[1:]):
        ab = b - a
        L2 = float(ab @ ab)
        t = np.zeros(len(pts)) if L2 == 0 else np.clip(((pts - a) @ ab) / L2, 0.0, 1.0)
        d = np.linalg.norm(pts - (a + t[:, None] * ab), axis=1)
        best = np.minimum(best, d)
    return best


def _poly(v: Any, what: str) -> np.ndarray:
    try:
        a = np.asarray(v, dtype=np.float64)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a list of [x, y] points") from None
    if a.ndim != 2 or a.shape[1] != 2 or not np.all(np.isfinite(a)):
        raise ValueError(f"{what} must be a list of finite [x, y] points")
    return a


class Region:
    """Where people may stand, in local metres: a polygon or a polyline corridor (``path`` + ``path_width_m``), minus
    exclusion polygons. Built from a plain dict: ``{"polygon": [[x, y]...] | "path": [[x, y]...], "path_width_m": 6,
    "exclusions": [[[x, y]...], ...]}``."""

    def __init__(self, d: Mapping[str, Any] | "Region"):
        if isinstance(d, Region):
            d = d.raw
        if not isinstance(d, Mapping):
            raise ValueError("region must be a dict")
        unknown = {k for k in d if not str(k).startswith("_")} - {"polygon", "path", "path_width_m", "exclusions"}
        if unknown:
            raise ValueError(f"unknown region keys {sorted(unknown)}")
        self.raw = dict(d)
        self.polygon = _poly(d["polygon"], "polygon") if d.get("polygon") is not None else None
        self.path = _poly(d["path"], "path") if d.get("path") is not None else None
        if self.polygon is None and self.path is None:
            raise ValueError("region needs a 'polygon' or a 'path'")
        if self.polygon is not None and len(self.polygon) < 3:
            raise ValueError("polygon needs at least 3 points")
        if self.path is not None and len(self.path) < 2:
            raise ValueError("path needs at least 2 points")
        self.width = float(d.get("path_width_m", 6.0))
        if not self.width > 0:
            raise ValueError("path_width_m must be > 0")
        self.exclusions = [_poly(e, "exclusion polygon") for e in d.get("exclusions", [])]
        for e in self.exclusions:
            if len(e) < 3:
                raise ValueError("exclusion polygon needs at least 3 points")
        pts = self.polygon if self.polygon is not None else self.path
        pad = 0.0 if self.polygon is not None else self.width / 2
        self.lo, self.hi = pts.min(axis=0) - pad, pts.max(axis=0) + pad
        if not np.all(self.hi - self.lo > 0.5):
            raise ValueError("region is degenerate (smaller than 0.5 m)")
        self._seg = None
        if self.path is not None:
            seg = np.linalg.norm(np.diff(self.path, axis=0), axis=1)
            self.cum = np.concatenate([[0.0], np.cumsum(seg)])
            self.length = float(self.cum[-1])

    def contains_many(self, pts: np.ndarray) -> np.ndarray:
        pts = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
        ok = _pip(pts, self.polygon) if self.polygon is not None else _dist_to_path(pts, self.path) <= self.width / 2
        for e in self.exclusions:
            ok &= ~_pip(pts, e)
        return ok

    def contains(self, x: float, y: float) -> bool:
        return bool(self.contains_many(np.array([[x, y]]))[0])

    def flow_path(self) -> np.ndarray:
        """The path people flow along: the given one, or the principal axis of the polygon."""
        if self.path is not None:
            return self.path
        c = self.polygon.mean(axis=0)
        w, v = np.linalg.eigh(np.cov((self.polygon - c).T))
        ax = v[:, int(np.argmax(w))]
        s = (self.polygon - c) @ ax
        return np.array([c + ax * s.min(), c + ax * s.max()])

    def path_at(self, s: float, path: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Point and unit tangent at arc length s (clamped) along ``path`` (default: ``flow_path()``)."""
        path = self.flow_path() if path is None else path
        seg = np.linalg.norm(np.diff(path, axis=0), axis=1)
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        s = float(np.clip(s, 0.0, cum[-1]))
        i = int(min(np.searchsorted(cum, s, side="right") - 1, len(seg) - 1))
        tan = (path[i + 1] - path[i]) / max(seg[i], 1e-9)
        return path[i] + tan * (s - cum[i]), tan

    def path_length(self, path: np.ndarray | None = None) -> float:
        path = self.flow_path() if path is None else path
        return float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())

    def sample(self, rng: np.random.Generator, n: int, around: Sequence[float] | None = None,
               radius: float | None = None, tries: int = 60) -> np.ndarray:
        """Up to n uniform valid points (inside the region, outside exclusions); optionally within a disc."""
        out: list[np.ndarray] = []
        for _ in range(tries):
            m = max(32, 4 * (n - sum(len(o) for o in out)))
            if around is not None:
                r = radius * np.sqrt(rng.random(m))
                a = rng.random(m) * 2 * math.pi
                cand = np.stack([around[0] + r * np.cos(a), around[1] + r * np.sin(a)], axis=1)
            else:
                cand = self.lo + rng.random((m, 2)) * (self.hi - self.lo)
            good = cand[self.contains_many(cand)]
            if len(good):
                out.append(good)
            if sum(len(o) for o in out) >= n:
                break
        pts = np.concatenate(out) if out else np.zeros((0, 2))
        return pts[:n]


# ------------------------------------------------------------------------------------------- params
@dataclass(frozen=True)
class Params:
    """Common parameters of every kind. A kind module subclasses it and sets ``DEFAULTS`` (its own defaults); unknown
    keys are rejected, keys starting with ``_`` ignored. Pure data: JSON in, JSON out."""

    DEFAULTS = {}  # type: ignore[var-annotated]  (class-level, per kind)

    count: int = 12                       # people (count-driven kinds)
    groups: int = 1                       # number of clusters (group-driven kinds)
    group_size: tuple = (3, 5)            # people per cluster [lo, hi]
    radius_m: float = 3.0                 # cluster radius
    spacing_m: float = 0.8                # minimum distance between people
    width_m: float = 4.0                  # lateral spread for path kinds
    palette: str = "ash"
    ages: dict = field(default_factory=lambda: {"adult": 1.0})            # weights over AGES
    poses: dict = field(default_factory=dict)                             # weights over pose names (empty = kind default)
    behaviour: str = "stand"
    behaviour_mix: dict = field(default_factory=dict)                     # weights over BEHAVIOURS (overrides behaviour)
    speed_mps: tuple = (0.6, 1.1)         # [lo, hi] for moving behaviours
    amp_m: tuple = (0.3, 1.5)             # [lo, hi] maximum displacement (travel half-span for LINEAR)
    period_s: tuple = (6.0, 12.0)         # [lo, hi] for non-linear behaviours
    loop_s: float = 0.0                   # if > 0, every period is snapped to loop_s / k so the motion loops at loop_s
    accessories: dict = field(default_factory=dict)                       # name -> probability 0..1
    facing: str = "random"                # path | centre | outward | random

    @classmethod
    def from_dict(cls, d: Mapping[str, Any] | None = None) -> "Params":
        d = dict(cls.DEFAULTS, **{k: v for k, v in (d or {}).items() if not str(k).startswith("_")})
        names = {f.name for f in fields(cls)}
        unknown = set(d) - names
        if unknown:
            raise ValueError(f"unknown params {sorted(unknown)}; valid: {sorted(names)}")
        for k in ("group_size", "speed_mps", "amp_m", "period_s"):
            if k in d:
                v = d[k]
                if isinstance(v, (int, float)):
                    v = (v, v)
                try:
                    lo, hi = float(v[0]), float(v[1])
                except (TypeError, ValueError, IndexError):
                    raise ValueError(f"{k} must be [lo, hi]") from None
                if lo > hi or lo < 0:
                    raise ValueError(f"{k} must satisfy 0 <= lo <= hi, got {v}")
                d[k] = (int(lo), int(hi)) if k == "group_size" else (lo, hi)
        try:
            for k in ("count", "groups"):
                if k in d:
                    d[k] = int(d[k])
            for k in ("radius_m", "spacing_m", "width_m", "loop_s"):
                if k in d:
                    d[k] = float(d[k])
        except (TypeError, ValueError):
            raise ValueError("count/groups must be integers and radius/spacing/width/loop numbers") from None
        p = cls(**d)
        p.validate()
        return p

    def validate(self) -> None:
        if not 1 <= self.count <= 20000:
            raise ValueError("count must be in 1..20000")
        if not 1 <= self.groups <= 500:
            raise ValueError("groups must be in 1..500")
        if self.group_size[0] < 1:
            raise ValueError("group_size lo must be >= 1")
        if self.radius_m <= 0 or self.width_m <= 0:
            raise ValueError("radius_m and width_m must be > 0")
        if self.spacing_m < 0.2:
            raise ValueError("spacing_m must be >= 0.2 (people are about 0.5 m wide)")
        if self.loop_s < 0:
            raise ValueError("loop_s must be >= 0")
        if self.palette not in palettes():
            raise ValueError(f"unknown palette {self.palette!r}; have {sorted(palettes())}")
        if self.behaviour not in BEHAVIOURS:
            raise ValueError(f"unknown behaviour {self.behaviour!r}; have {BEHAVIOURS}")
        if self.facing not in FACINGS:
            raise ValueError(f"facing must be one of {FACINGS}")
        _weights(self.ages, AGES, "ages")
        _weights(self.behaviour_mix, BEHAVIOURS, "behaviour_mix")
        _weights(self.poses, [p["name"] for p in poses()], "poses")
        if self.period_s[1] <= 0:
            raise ValueError("period_s hi must be > 0")
        for name, prob in self.accessories.items():
            if name not in ACCESSORIES:
                raise ValueError(f"unknown accessory {name!r}; have {ACCESSORIES}")
            if not isinstance(prob, (int, float)) or not 0 <= prob <= 1:
                raise ValueError(f"accessory {name!r} probability must be in 0..1")


def _weights(w: Any, valid: Sequence[str], what: str) -> None:
    if not isinstance(w, Mapping):
        raise ValueError(f"{what} must be a dict of weights")
    for k, v in w.items():
        if k not in valid:
            raise ValueError(f"unknown {what} key {k!r}; have {list(valid)}")
        if not isinstance(v, (int, float)) or v < 0:
            raise ValueError(f"{what}[{k!r}] must be a number >= 0")
    if w and sum(w.values()) <= 0:
        raise ValueError(f"{what} weights sum to 0")


def pick(rng: np.random.Generator, weights: Mapping[str, float]) -> str:
    keys = list(weights)
    w = np.array([weights[k] for k in keys], dtype=np.float64)
    return keys[int(rng.choice(len(keys), p=w / w.sum()))]


# ------------------------------------------------------------------------------------------- placement
@dataclass
class Spot:
    """Where and how one person is placed by a kind, before clothing/pose/motion are drawn."""

    x: float
    y: float
    heading_deg: float
    group: int = 0
    age: str | None = None
    pose: str | None = None
    behaviour: str | None = None
    accessories: tuple = ()


def heading_to(x: float, y: float, tx: float, ty: float) -> float:
    return math.degrees(math.atan2(ty - y, tx - x))


def scatter(rng: np.random.Generator, region: Region, n: int, spacing: float, around=None, radius=None,
            existing: np.ndarray | None = None) -> np.ndarray:
    """Dart-throwing: up to n valid points at least ``spacing`` apart (and from ``existing``). May return fewer if
    the area is full; relaxes the spacing once (x0.6) before giving up."""
    pts: list[np.ndarray] = [] if existing is None else [p for p in np.asarray(existing).reshape(-1, 2)]
    n0 = len(pts)
    for sp in (spacing, spacing * 0.6):
        cand = region.sample(rng, max(n * 6, 40), around=around, radius=radius)
        for c in cand:
            if len(pts) - n0 >= n:
                break
            if not pts or np.min(np.linalg.norm(np.asarray(pts) - c, axis=1)) >= sp:
                pts.append(c)
        if len(pts) - n0 >= n:
            break
    return np.asarray(pts[n0:]).reshape(-1, 2)


def facing_heading(rng: np.random.Generator, facing: str, x: float, y: float, centre, path_heading: float | None) -> float:
    if facing == "path" and path_heading is not None:
        return path_heading
    if facing == "centre" and centre is not None:
        return heading_to(x, y, centre[0], centre[1])
    if facing == "outward" and centre is not None:
        return heading_to(centre[0], centre[1], x, y)
    return float(rng.uniform(0.0, 360.0))


def cluster_spots(rng: np.random.Generator, region: Region, p: Params, centre_facing: str | None = None,
                  min_members: int = 1) -> list[Spot]:
    """``p.groups`` clusters of ``p.group_size`` people within ``p.radius_m`` of well-separated centres."""
    centres = scatter(rng, region, p.groups, 2.0 * p.radius_m + p.spacing_m)
    spots: list[Spot] = []
    for g, c in enumerate(centres):
        n = int(rng.integers(p.group_size[0], p.group_size[1] + 1))
        pts = scatter(rng, region, n, p.spacing_m, around=c, radius=p.radius_m)
        if len(pts) < min_members:
            continue
        mode = centre_facing or p.facing
        shared = float(rng.uniform(0, 360))
        for q in pts:
            h = facing_heading(rng, mode, q[0], q[1], c, shared)
            spots.append(Spot(float(q[0]), float(q[1]), h, g))
    return spots


def path_spots(rng: np.random.Generator, region: Region, n: int, spacing: float, width: float,
               reverse: bool = False, jitter: float = 0.3) -> list[Spot]:
    """n people spread along the flow path (arc length), laterally within ±width/2, heading along the path."""
    path = region.flow_path()
    L = region.path_length(path)
    spots: list[Spot] = []
    pts = []
    for _ in range(n * 12):
        if len(spots) >= n:
            break
        s = float(rng.uniform(0, L))
        lat = float(rng.uniform(-width / 2, width / 2))
        c, tan = region.path_at(s, path)
        pt = c + np.array([-tan[1], tan[0]]) * lat
        if not region.contains(pt[0], pt[1]):
            continue
        if pts and np.min(np.linalg.norm(np.asarray(pts) - pt, axis=1)) < spacing:
            continue
        pts.append(pt)
        h = math.degrees(math.atan2(tan[1], tan[0])) + (180.0 if reverse else 0.0)
        spots.append(Spot(float(pt[0]), float(pt[1]), h + float(rng.normal(0, 4.0)) * (jitter > 0), 0))
    return spots


# ------------------------------------------------------------------------------------------- finalising
_DEFAULT_POSES = {
    "stand": {"stand": 3, "hands_pocket": 2, "hunched": 1}, "wait": {"stand": 3, "hands_pocket": 2, "hunched": 1},
    "shuffle": {"stand": 2, "hunched": 2, "hands_pocket": 1}, "wander": {"walk_slow": 3, "stand": 1, "hunched": 1},
    "walk": {"walk": 3, "walk_slow": 1}, "flee": {"walk": 3, "carry_load": 1}, "carry": {"carry_load": 1},
    "dig": {"bent_dig": 1}, "sit": {"seated": 1},
}
_ALT_POSE = {"dig": "stand"}
_MOTION_KIND = {"stand": "none", "sit": "none", "wait": "sway", "shuffle": "line", "dig": "line", "wander": "ellipse",
                "walk": "travel", "flee": "travel", "carry": "travel"}


def _fit_amp(region: Region, x: float, y: float, h: float, motion: str, amp: float) -> float:
    """Shrink amp until the swept shape stays in the region (checked on a dense sample of the shape)."""
    if motion == "none" or amp <= 0:
        return 0.0
    th = math.radians(h)
    d = np.array([math.cos(th), math.sin(th)])
    n = np.array([-d[1], d[0]])
    while amp >= 0.04:
        f = np.linspace(-1, 1, max(9, int(2 * amp / 0.3) + 2))
        if motion in ("line", "travel"):
            pts = np.array([x, y]) + f[:, None] * amp * d
        elif motion == "sway":
            pts = np.array([x, y]) + f[:, None] * amp * n
        else:
            a = np.linspace(0, 2 * math.pi, max(16, int(2 * math.pi * amp / 0.3)), endpoint=False)
            pts = np.array([x, y]) + amp * (np.cos(a)[:, None] * d + 0.6 * np.sin(a)[:, None] * n)
        if region.contains_many(pts).all():
            return float(amp)
        amp *= 0.7
    return 0.0


def _snap(period: float, loop_s: float) -> float:
    if loop_s <= 0:
        return period
    return loop_s / max(1, round(loop_s / period))


def finalize(kind: str, p: Params, rng: np.random.Generator, region: Region, spots: Sequence[Spot]) -> list[PersonInstance]:
    """Draw age, stature, pose, clothing, accessories, behaviour and motion for every spot. Deterministic given rng."""
    pal = palettes()[p.palette]
    out: list[PersonInstance] = []
    table = poses()
    names = [q["name"] for q in table]
    for sp in spots:
        age = sp.age or pick(rng, p.ages)
        lo, hi = STATURE_M[age]
        stature = float(rng.uniform(lo, hi))
        beh = sp.behaviour or (pick(rng, p.behaviour_mix) if p.behaviour_mix else p.behaviour)
        if sp.pose:
            pose_name = sp.pose
        elif p.poses:
            pose_name = pick(rng, p.poses)
        else:
            pose_name = pick(rng, _DEFAULT_POSES[beh])
            if age == "elder" and pose_name in ("stand", "walk", "walk_slow") and rng.random() < 0.6:
                pose_name = "hunched"
        if beh == "sit" and not sp.pose:
            pose_name = "seated"
        top = int(rng.integers(len(pal["top"])))
        bottom = int(rng.integers(len(pal["bottom"])))
        acc = int(rng.integers(len(pal["accent"])))
        accs = set(sp.accessories)
        for name in sorted(p.accessories):
            if rng.random() < p.accessories[name] and not (age == "child" and name in ("cane", "suitcase", "shovel")):
                accs.add(name)
        if "lantern" in accs and pose_name in ("stand", "hands_pocket"):
            pose_name = "arm_raised"  # a held-up lantern needs the raised arm
        # motion
        motion = _MOTION_KIND[beh]
        amp_req = float(rng.uniform(*p.amp_m))
        if beh == "wait":
            amp_req = min(amp_req, 0.12)
        elif beh in ("shuffle", "dig"):
            amp_req = min(amp_req, 0.5 if beh == "shuffle" else 0.15)
        amp = _fit_amp(region, sp.x, sp.y, sp.heading_deg, motion, amp_req)
        speed = float(rng.uniform(*p.speed_mps))
        if motion == "travel" and amp >= 0.1:
            period = _snap(2 * amp / max(speed, 0.05), p.loop_s)
            speed = 2 * amp / period
        else:
            if motion == "travel":
                amp, motion = 0.0, "none"
            period = _snap(float(rng.uniform(*p.period_s)) if p.period_s[1] > 0 else 1.0, p.loop_s)
            if p.period_s[0] == 0 and period <= 0:
                period = 1.0
            speed = 2 * math.pi * amp / period * 0.8 if beh == "wander" else 0.0
        if period <= 0:
            period = 1.0
        eff = stature * table[names.index(pose_name)]["height_factor"]
        out.append(PersonInstance(
            kind=kind, group=int(sp.group), x=float(sp.x), y=float(sp.y), z=0.0, heading_deg=float(sp.heading_deg % 360.0),
            age=age, height_m=round(stature, 4), pose=names.index(pose_name),
            pose_alt=names.index(_ALT_POSE[beh]) if beh in _ALT_POSE else -1,
            clothing=(tuple(pal["top"][top]), tuple(pal["bottom"][bottom]), tuple(pal["accent"][acc])), palette=p.palette,
            accessories=tuple(sorted(accs)), behaviour=beh, phase=float(rng.random()), period_s=float(period),
            amp_m=float(amp), speed_mps=float(speed), silhouette=int(rng.integers(SILHOUETTES)),
            scale=round(eff / 1.8, 4)))
    if not out:
        raise ValueError(f"{kind}: region too small or too constrained to place anyone")
    return out


# ------------------------------------------------------------------------------------------- behaviour (pure of t)
def _frac(v: float) -> float:
    return v - math.floor(v)


def position_at(inst: PersonInstance, t: float) -> tuple[float, float, float]:
    """Deterministic position at time t (s). Periodic with ``inst.period_s``; never farther than ``inst.amp_m`` from
    (x, y). LINEAR behaviours travel along the heading and wrap (use ``visibility_at`` to hide the wrap)."""
    motion = _MOTION_KIND[inst.behaviour]
    if motion == "none" or inst.amp_m <= 0:
        return inst.x, inst.y, inst.z
    ph = inst.phase + t / inst.period_s
    th = math.radians(inst.heading_deg)
    dx, dy = math.cos(th), math.sin(th)
    a = inst.amp_m
    if motion == "travel":
        u = a * (2.0 * _frac(ph) - 1.0)
        return inst.x + dx * u, inst.y + dy * u, inst.z
    w = 2 * math.pi * ph
    if motion == "sway":
        u = a * math.sin(w)
        return inst.x - dy * u, inst.y + dx * u, inst.z
    if motion == "line":
        u = a * math.sin(w)
        return inst.x + dx * u, inst.y + dy * u, inst.z
    u, v = a * math.cos(w), 0.6 * a * math.sin(w)
    return inst.x + dx * u - dy * v, inst.y + dy * u + dx * v, inst.z


def heading_at(inst: PersonInstance, t: float) -> float:
    """Facing in degrees at time t: the travel direction for wander loops, the fixed heading otherwise."""
    if inst.behaviour == "wander" and inst.amp_m > 0:
        w = 2 * math.pi * (inst.phase + t / inst.period_s)
        th = math.radians(inst.heading_deg)
        u, v = -math.sin(w), 0.6 * math.cos(w)
        return math.degrees(th + math.atan2(v, u)) % 360.0
    return inst.heading_deg


def pose_at(inst: PersonInstance, t: float) -> int:
    """Pose index at time t: ``pose`` except for "dig", which alternates ``pose``/``pose_alt`` each half period."""
    if inst.pose_alt >= 0 and _frac(inst.phase + t / inst.period_s) >= 0.5:
        return inst.pose_alt
    return inst.pose


def visibility_at(inst: PersonInstance, t: float) -> float:
    """0..1 alpha: fades at the wrap of LINEAR travel so the sawtooth jump is not seen; 1 for everything else."""
    if _MOTION_KIND[inst.behaviour] != "travel" or inst.amp_m <= 0:
        return 1.0
    f = _frac(inst.phase + t / inst.period_s)
    e = min(f, 1.0 - f) / 0.06
    return float(max(0.0, min(1.0, e)))


def walk_phase_at(inst: PersonInstance, t: float) -> float:
    """Leg-swing phase p0 in [-1, 1] (the crowds convention): 0 for static behaviours, a sine at ~1 stride per 1.4 m."""
    swing = poses()[pose_at(inst, t)]["swing"]
    if inst.behaviour not in MOVING or inst.speed_mps <= 0 or swing <= 0:
        return 0.0
    return float(swing * math.sin(2 * math.pi * (inst.phase + t * inst.speed_mps / 1.4)))


# ------------------------------------------------------------------------------------------- LOD and billboard mapping
def figure_px_height(height_m: float, dist_m: float, vfov_deg: float, art_height_px: float) -> float:
    """Same formula as ``src.core.placement.figure_px`` (art px height of a figure) without the engine import."""
    px_per_rad = art_height_px / (2.0 * math.tan(math.radians(vfov_deg) / 2))
    return height_m / dist_m * px_per_rad


def lod_for_px_height(px: float) -> str:
    """LOD from the figure height in art pixels: dot (<3: one pixel of colour, no silhouette), blob (3..8: flat
    silhouette, one colour), billboard (8..24: the person billboard with torso/legs colours), detail (>=24: plus
    accessories and pose-specific silhouette)."""
    if px < ART_PX_DOT:
        return "dot"
    if px < 8.0:
        return "blob"
    if px < 24.0:
        return "billboard"
    return "detail"


def to_billboard(inst: PersonInstance, t: float = 0.0) -> dict[str, Any]:
    """The record the instancer turns into one camera-facing quad (see src/people/README.md). Uses the crowds fields:
    kind=9 (material person), seed, p0 (walk phase), p1 (prone flag), w = 0.6*scale, h = 1.8*scale."""
    pose = poses()[pose_at(inst, t)]
    x, y, z = position_at(inst, t)
    seed = (inst.phase * 7919.0 + inst.x * 0.137 + inst.y * 0.291) % 1.0
    return {
        "x": x, "y": y, "z": z, "w": 0.6 * inst.scale, "h": 1.8 * inst.scale, "material": 9, "seed": seed,
        "p0": walk_phase_at(inst, t), "p1": 1.0 if pose["billboard"] == "prone" else 0.0,
        "alpha": visibility_at(inst, t), "silhouette_family": pose["billboard"], "silhouette": inst.silhouette,
        "clothing": inst.clothing, "accessories": inst.accessories, "heading_deg": heading_at(inst, t),
    }


def generate_kind(kind: str, p: Params, seed: int, region: Mapping[str, Any] | Region, place) -> list[PersonInstance]:
    """Template used by every kind module: validate region, seed an rng, place spots, finalise."""
    reg = Region(region)
    rng = seeded_rng(seed, "people", kind)
    return finalize(kind, p, rng, reg, place(rng, p, reg))


__all__ = ["PersonInstance", "Region", "Params", "Spot", "BEHAVIOURS", "ACCESSORIES", "AGES", "STATURE_M", "position_at",
           "heading_at", "pose_at", "visibility_at", "walk_phase_at", "lod_for_px_height", "figure_px_height",
           "to_billboard", "palettes", "poses", "pose_index", "list_presets", "load_preset", "resolve_ranges",
           "seeded_rng", "scatter", "cluster_spots", "path_spots", "finalize", "generate_kind", "pick",
           "facing_heading", "heading_to"]
