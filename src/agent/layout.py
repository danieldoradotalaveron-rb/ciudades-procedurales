"""Auto-layout of the layer blocks of a scene: ``plan_layout(cfg, feats)`` -> a JSON Merge Patch plus a report.

Nothing about a place is written here. Where each layer puts things comes from three sources only:

* the place data of the scene (``paths().features``: OSM buildings, roads, land, landmarks, in local metres),
* the film camera and the hero landmark (every position is checked against the projected frame over the whole loop),
* ``presets/layout/proportions.json``: the proportions of a finished reference scene (arena-frame fractions of the
  arena length, camera-frame fractions of the camera-landmark distance, screen targets), derived by
  :func:`derive_proportions` so the file can be regenerated from any scene that carries the blocks.

Each rule either returns blocks or a reason for skipping (``skipped``); a layer whose prerequisites are missing (no
open space, no bridge, no street in frame) is left out, never invented. The result is a merge patch for ``cli apply``.

    patch, report = plan_layout(cfg, feats)         # cfg: the scene with references resolved (see ``load_scene``)
    python -m src.cli layout <slug> [--write | --out patch.json] [--refine]

``--refine`` (:func:`refine_layout`) adds up to 3 rounds of evaluate -> detect the point elements that cover the focus or
the text -> re-lay-out only those layers with the offending spots banned, inside a budget of rounds and seconds.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import numpy as np

PROPORTIONS = Path(__file__).resolve().parents[2] / "presets" / "layout" / "proportions.json"
LOOP_S = 15.0
TIMES = np.arange(0.0, LOOP_S, 0.5) / LOOP_S

# layer blocks this module writes (everything it removes from the scene before deciding, so a layout never depends
# on the previous layout)
OWNED = ("crowds", "armour", "press", "rave", "dieselpunk", "hero_pass", "drones", "horizon", "weather", "fires")
DRIVABLE = {"motorway": 3.0, "trunk": 3.0, "primary": 2.5, "secondary": 2.0, "tertiary": 1.5, "unclassified": 1.0,
            "residential": 1.0, "living_street": 0.8, "service": 0.5, "pedestrian": 0.5}
STREET_WIDTH_M = {"motorway": 20.0, "trunk": 18.0, "primary": 14.0, "secondary": 11.0, "tertiary": 9.0, "unclassified": 7.0,
                  "residential": 6.5, "living_street": 5.0, "service": 4.0, "pedestrian": 8.0}
LANE_M = 3.3
STREET_ARENA_MIN_RUN_M = 80.0                  # street-based arena fallback: shortest usable stretch of street
STREET_ARENA_MIN_LEN_M = 150.0                 # ...and shortest origin-landmark distance (the arena length)
DEFAULT_ELEMENT_M = 8.0                        # footprint radius of a point element whose rule gives none
MAX_RELAX = 4                                   # relaxations of a placement request before giving up
SEE_FIRE_M = 25.0                               # a fire shows above the roofs: the height the solver has to see
SEE_BLAST_M = 30.0                              # ... and an explosion column
BLAST_WINDOW_S = (0.0, 0.5, 1.0)                # moments after the event that the solver judges
FRAME = (0.03, 0.97, 0.03, 0.97)               # x0, x1, y0, y1: "in frame"
CROWD = (-0.05, 1.05, 0.0, 1.05)             # crowds may spill over the frame edge
LOWMID = (0.04, 0.96, 0.36, 0.96)              # where things the viewer should read live: mid and lower band
LOWER = (0.04, 0.96, 0.55, 0.96)
CLAMP_K = (0.35, 1.5)                          # arena scale
CLAMP_Q = (0.4, 2.5)                           # camera-landmark distance scale


def load_proportions(path: Path | None = None) -> dict:
    return json.loads(Path(path or PROPORTIONS).read_text())


def merge_owned_free(raw: dict) -> dict:
    """The raw scene without the blocks this module writes (what a merge patch from it is applied to)."""
    out = {k: copy.deepcopy(v) for k, v in raw.items() if k not in OWNED}
    if "fires" in raw:
        out["fires"] = {k: copy.deepcopy(v) for k, v in raw["fires"].items() if k != "large"}
    return out


def load_scene(raw: dict) -> dict:
    """Raw scene.json -> the config the layout works on: layer blocks removed (but the fires' list, which only the
    solver of this module writes, is gone too), references resolved."""
    from src.scene.resolve import resolve
    return resolve(merge_owned_free(raw))


def street_width(tags: dict) -> float:
    """Carriageway width in metres from the tags: ``width``, else ``lanes`` x 3.3, else the highway class default."""
    try:
        w = float(str(tags.get("width", "")).split()[0].replace(",", "."))
        if 2.0 <= w <= 80.0:
            return w
    except (ValueError, IndexError):
        pass
    try:
        n = int(float(str(tags.get("lanes", "")).split(";")[0]))
        if n >= 1:
            return n * LANE_M
    except ValueError:
        pass
    return STREET_WIDTH_M.get(tags.get("highway"), 6.0)


# ----------------------------------------------------------------------------- projection (the only private use)
def _project(cfg, t_norm, P):
    """(sx, sy, w) of world points P (N, 3) at loop time t_norm, as the film camera sees them. Wraps the solver's
    projection; a public API for it is the one thing asked of block A."""
    from src.core.placement import _project as project
    return project(cfg, t_norm, P)


def _shoelace(ring) -> float:
    r = np.asarray(ring, np.float64)
    if len(r) < 3:
        return 0.0
    return 0.5 * float(np.abs(np.dot(r[:, 0], np.roll(r[:, 1], -1)) - np.dot(r[:, 1], np.roll(r[:, 0], -1))))


def _rings(f):
    return [f["coords"]] if f["type"] == "way" else f.get("outers", [])


def chain_ways(feats, key_fn):
    """Join the road ways selected by ``key_fn(feature) -> bool`` into one polyline by endpoint proximity, starting
    from the westernmost end (the same chaining the crowd and armour layers use for named roads)."""
    ways = [np.asarray(f["coords"], np.float64) for f in feats.get("roads", [])
            if f["type"] == "way" and len(f["coords"]) >= 2 and key_fn(f)]
    if not ways:
        return None
    ways.sort(key=lambda c: min(c[0, 0], c[-1, 0]))
    chain = ways.pop(0)
    if chain[0, 0] > chain[-1, 0]:
        chain = chain[::-1]
    while ways:
        best, bi, flip = 1e9, -1, False
        for i, c in enumerate(ways):
            d0 = np.hypot(*(c[0] - chain[-1])); d1 = np.hypot(*(c[-1] - chain[-1]))
            if d0 < best:
                best, bi, flip = d0, i, False
            if d1 < best:
                best, bi, flip = d1, i, True
        if best > 120:
            break
        c = ways.pop(bi)
        chain = np.vstack([chain, c[::-1] if flip else c])
    return chain


def _resample(poly, step):
    """Points every ``step`` metres along a polyline and the cumulative arc of each."""
    p = np.asarray(poly, np.float64)
    seg = np.hypot(*(p[1:] - p[:-1]).T)
    arc = np.r_[0.0, np.cumsum(seg)]
    s = np.arange(0.0, arc[-1] + 1e-9, step)
    return np.c_[np.interp(s, arc, p[:, 0]), np.interp(s, arc, p[:, 1])], s


# ----------------------------------------------------------------------------- geometry of the film
class Geometry:
    """Camera, landmark and rasters of the ground in view; every placement question goes through here."""

    def __init__(self, cfg: dict, feats: dict):
        from src.core import common
        self.cfg, self.feats, self._common = cfg, feats, common
        cam0 = common.camera_state(cfg, 0.0)
        self.cam = np.asarray(cam0["pos"], np.float64)
        self.tgt = np.asarray(common.camera_target(cfg), np.float64)
        d = self.tgt - self.cam[:2]
        self.D = float(np.hypot(*d))
        self.yaw = float(cam0["yaw"])
        self.fwd = np.array([math.cos(self.yaw), math.sin(self.yaw)])
        self.right = np.array([self.fwd[1], -self.fwd[0]])
        o = cfg["output"]
        self.W, self.H = o["width"], o["height"]
        txt = cfg.get("text", {}) or {}
        self.text_band = ((txt["block_top"] / self.H, txt.get("safe_bottom", self.H) / self.H)
                          if "block_top" in txt else None)
        self.vfov = cfg["camera"]["vfov_deg"]
        self._raster = None

    # --- camera frame
    def to_cam(self, xy):
        """(forward / D, right / D) of world points."""
        v = np.asarray(xy, np.float64) - self.cam[:2]
        return np.c_[v @ self.fwd, v @ self.right] / self.D

    def from_cam(self, f, r):
        f, r = np.asarray(f, np.float64), np.asarray(r, np.float64)
        p = self.cam[:2] + np.outer(f * self.D, self.fwd) + np.outer(r * self.D, self.right)
        return p

    def ground(self, x, y):
        return np.asarray(self._common.terrain_height(np.asarray(x, np.float64), np.asarray(y, np.float64)), np.float64)

    # --- screen
    def screen(self, xy, t_norm=0.0, lift=1.5):
        xy = np.atleast_2d(np.asarray(xy, np.float64))
        P = np.c_[xy, self.ground(xy[:, 0], xy[:, 1]) + lift]
        sx, sy, w = _project(self.cfg, t_norm, P)
        return np.asarray(sx), np.asarray(sy), np.asarray(w)

    def track(self, xy, lift=1.5):
        """Per-point extent over the whole loop: dict of sx0, sy0 (opening frame), sxmin/max, symin/max, front (always
        in front of the camera), on_text (the point crosses the statement block at some time)."""
        xy = np.atleast_2d(np.asarray(xy, np.float64))
        P = np.c_[xy, self.ground(xy[:, 0], xy[:, 1]) + lift]
        n = len(P)
        out = {"sxmin": np.full(n, 9.0), "sxmax": np.full(n, -9.0), "symin": np.full(n, 9.0),
               "symax": np.full(n, -9.0), "front": np.ones(n, bool)}
        for i, t in enumerate(TIMES):
            sx, sy, w = _project(self.cfg, float(t), P)
            if i == 0:
                out["sx0"], out["sy0"], out["w0"] = sx.copy(), sy.copy(), w.copy()
            out["front"] &= w > 0
            out["sxmin"] = np.minimum(out["sxmin"], sx); out["sxmax"] = np.maximum(out["sxmax"], sx)
            out["symin"] = np.minimum(out["symin"], sy); out["symax"] = np.maximum(out["symax"], sy)
        if self.text_band:
            out["on_text"] = (out["symax"] > self.text_band[0]) & (out["symin"] < self.text_band[1])
        else:
            out["on_text"] = np.zeros(n, bool)
        return out

    @staticmethod
    def fits(tr, window=FRAME, margin=None):
        x0, x1, y0, y1 = window
        mx = my = 0.0 if margin is None else margin
        return (tr["front"] & (tr["sxmin"] >= x0 + mx) & (tr["sxmax"] <= x1 - mx)
                & (tr["symin"] >= y0 + my) & (tr["symax"] <= y1 - my))

    def in_frame(self, xy, window=FRAME):
        return self.fits(self.track(xy), window)

    # --- visibility at a given time (not over the whole loop)
    def heights_raster(self):
        """Float raster (same grid as :meth:`raster`) of the tallest building top above ground, in metres. Heights are
        the OSM ``height`` / ``building:levels`` and, failing both, the city style's default (a guess, as the layout
        has no render): enough to tell whether a point is hidden behind a building mass."""
        if getattr(self, "_hr", None) is not None:
            return self._hr
        import cv2
        r = self.raster()
        step, x0, y0, (n, _) = r["step"], r["x0"], r["y0"], r["shape"]
        try:
            from src.architecture.city_style import city_style
            default = float(city_style(self.cfg)["heights"].get("default", 15.0))
        except Exception:                                           # noqa: BLE001
            default = 15.0
        rows = []
        for f in self.feats.get("buildings", []):
            t = f.get("tags") or {}
            h = None
            for key, k in (("height", 1.0), ("building:levels", 3.2)):
                try:
                    h = float(str(t[key]).replace("m", "").strip()) * k
                    break
                except (KeyError, ValueError):
                    continue
            for ring in _rings(f):
                if len(ring) >= 3:
                    rows.append((default if h is None else h, ring))
        rows.sort(key=lambda a: a[0])                               # tallest painted last
        img = np.zeros((n, n), np.float32)
        for h, ring in rows:
            pts = ((np.asarray(ring, np.float64) - (x0, y0)) / step).astype(np.int32)
            cv2.fillPoly(img, [pts], float(h))
        self._hr = img
        return img

    def occluded(self, xy, t_s: float, above_m: float = 8.0) -> bool:
        """True when a building hides the point ``above_m`` over the ground at ``xy`` from the camera at ``t_s``."""
        r = self.raster()
        hr = self.heights_raster()
        cam = np.asarray(self._common.camera_state(self.cfg, float(t_s) / LOOP_S)["pos"], np.float64)
        tx, ty = float(xy[0]), float(xy[1])
        tz = float(self.ground(tx, ty)) + above_m
        d = math.hypot(tx - cam[0], ty - cam[1])
        n = int(min(max(d / r["step"] * 1.5, 8), 600))
        u = np.linspace(0.0, 1.0, n)
        px, py = cam[0] + (tx - cam[0]) * u, cam[1] + (ty - cam[1]) * u
        keep = (np.hypot(px - tx, py - ty) > max(12.0, 2.5 * r["step"])) & (np.hypot(px - cam[0], py - cam[1]) > 6.0)
        px, py, u = px[keep], py[keep], u[keep]
        if px.size == 0:
            return False
        ix = ((px - r["x0"]) / r["step"]).astype(int)
        iy = ((py - r["y0"]) / r["step"]).astype(int)
        ok = (ix >= 0) & (ix < r["shape"][1]) & (iy >= 0) & (iy < r["shape"][0])
        if not ok.any():
            return False
        top = self.ground(px[ok], py[ok]) + hr[iy[ok], ix[ok]]
        ray = cam[2] + (tz - cam[2]) * u[ok]
        return bool((top > ray + 1.0).any())

    def visibility(self, xy, t_s: float, window=FRAME, above_m: float = 8.0) -> dict:
        """Where a ground point is at ``t_s``: screen position, in frame, on the statement block, hidden behind a
        building. ``visible`` is in frame and not hidden."""
        sx, sy, w = self.screen(np.atleast_2d(np.asarray(xy, np.float64)), float(t_s) / LOOP_S, lift=above_m)
        x0, x1, y0, y1 = window
        inside = bool(w[0] > 0 and x0 <= sx[0] <= x1 and y0 <= sy[0] <= y1)
        on_text = bool(self.text_band and self.text_band[0] <= sy[0] <= self.text_band[1] and w[0] > 0)
        hidden = bool(inside and self.occluded(xy, t_s, above_m))
        return {"screen": [round(float(sx[0]), 3), round(float(sy[0]), 3)], "in_frame": inside, "on_text": on_text,
                "occluded": hidden, "visible": inside and not hidden}

    def pick_visible_at(self, t_s: float, near_xy, kinds=("road", "open"), avoid=(), min_from: float = 30.0,
                        tries: int = 80, off_text: bool = True, margin: float = 0.05):
        """The ground point closest to ``near_xy`` that is in frame, off the statement block (if ``off_text``) and
        not behind a building at ``t_s``, on one of ``kinds``, clear of the (x, y, r) zones in ``avoid``."""
        r = self.raster()
        sx, sy, w = _project(self.cfg, float(t_s) / LOOP_S, np.c_[r["xy"], self.ground(r["xy"][:, 0], r["xy"][:, 1]) + 8.0])
        sx, sy, w = np.asarray(sx), np.asarray(sy), np.asarray(w)
        m = (w > 0) & (sx >= margin) & (sx <= 1 - margin) & (sy >= margin) & (sy <= 1 - margin)
        if off_text and self.text_band:
            m &= ~((sy >= self.text_band[0] - 0.02) & (sy <= self.text_band[1] + 0.02))
        kind_m = np.zeros(len(m), bool)
        for k in ([kinds] if isinstance(kinds, str) else kinds):
            kind_m |= self.surface(k)
        m &= kind_m
        for ax, ay, ar in avoid:
            m &= np.hypot(r["xy"][:, 0] - ax, r["xy"][:, 1] - ay) > ar
        dist = np.hypot(r["xy"][:, 0] - near_xy[0], r["xy"][:, 1] - near_xy[1])
        m &= dist >= min_from
        idx = np.flatnonzero(m)
        for i in idx[np.argsort(dist[idx])][:tries]:
            if not self.occluded(r["xy"][i], t_s):
                return {"xy": r["xy"][i].tolist(), "screen": [float(sx[i]), float(sy[i])]}
        return None

    # --- rasters of the ground in view
    def raster(self):
        if self._raster is not None:
            return self._raster
        import cv2
        R = min(2.0 * self.D, 6000.0)
        step = max(5.0, R / 230.0)
        x0, y0 = self.cam[0] - R, self.cam[1] - R
        n = int(2 * R / step)
        masks = {k: np.zeros((n, n), np.uint8) for k in ("blocked", "park", "square", "road")}

        def poly(m, ring):
            pts = ((np.asarray(ring, np.float64) - (x0, y0)) / step).astype(np.int32)
            if len(pts) >= 3:
                cv2.fillPoly(m, [pts], 1)

        for f in self.feats.get("buildings", []):
            for ring in _rings(f):
                poly(masks["blocked"], ring)
        for f in self.feats.get("land", []):
            t = f["tags"]
            if t.get("natural") == "water" or t.get("waterway") == "riverbank":
                kind = "blocked"
            elif t.get("leisure") in ("park", "garden") or t.get("landuse") == "grass":
                kind = "park"
            elif t.get("place") == "square" or t.get("highway") == "pedestrian" or t.get("area") == "yes":
                kind = "square"
            else:
                continue
            for ring in _rings(f):
                poly(masks[kind], ring)
        for f in self.feats.get("roads", []):
            t = f["tags"]
            if f["type"] != "way" or t.get("highway") not in DRIVABLE or t.get("bridge") in ("yes", "viaduct") \
                    or t.get("tunnel") in ("yes", "building_passage"):
                continue
            pts = ((np.asarray(f["coords"], np.float64) - (x0, y0)) / step).astype(np.int32)
            cv2.polylines(masks["road"], [pts], False, 1, thickness=2)
        gy, gx = np.mgrid[0:n, 0:n]
        X = (x0 + (gx.ravel() + 0.5) * step); Y = (y0 + (gy.ravel() + 0.5) * step)
        XY = np.c_[X, Y]
        # candidates: free ground in front of the camera and at most R away
        free = masks["blocked"].ravel() == 0
        v = XY - self.cam[:2]
        free &= (v @ self.fwd > 0.1 * self.D) & (np.hypot(v[:, 0], v[:, 1]) < R)
        idx = np.flatnonzero(free)
        tr = self.track(XY[idx])
        self._raster = {"step": step, "xy": XY[idx], "tr": tr,
                        **{k: (m.ravel()[idx] > 0) for k, m in masks.items() if k != "blocked"},
                        "shape": (n, n), "x0": x0, "y0": y0, "idx": idx, "masks": masks}
        return self._raster

    def surface(self, kind):
        r = self.raster()
        if kind == "open":
            return r["park"] | r["square"]
        if kind == "road":
            return r["road"]
        if kind == "ground":
            return np.ones(len(r["xy"]), bool)
        return r["road"] | r["park"] | r["square"]                  # "any": roadway or plaza

    def pick_near(self, target, kinds, window=LOWMID, rad=0.0, avoid=(), allow_text=False, max_px=None):
        """The candidate closest (in screen pixels, opening frame) to the screen target (sx, sy) that stays in
        ``window`` for the whole loop on one of ``kinds`` of ground; off the statement block unless ``allow_text``;
        keeps ``rad`` metres of footprint inside the frame and clear of the (x, y, r) zones in ``avoid``."""
        r = self.raster()
        tr = r["tr"]
        for kind in ([kinds] if isinstance(kinds, str) else kinds):
            m = self.surface(kind) & self.fits(tr, window)
            if rad > 0:
                half = rad / (np.maximum(tr["w0"], 1.0) * 2 * math.tan(math.radians(self.vfov) / 2))
                m &= self.fits(tr, window, margin=None) & (tr["sxmin"] - half * self.H / self.W >= window[0]) \
                    & (tr["sxmax"] + half * self.H / self.W <= window[1])
            for ax, ay, ar in avoid:
                m &= np.hypot(r["xy"][:, 0] - ax, r["xy"][:, 1] - ay) > ar
            for with_text in ((False, True) if allow_text else (False,)):
                mm = m & (True if with_text else ~tr["on_text"])
                if not mm.any():
                    continue
                d = np.hypot((tr["sx0"] - target[0]) * self.W, (tr["sy0"] - target[1]) * self.H)
                d = np.where(mm, d, np.inf)
                i = int(np.argmin(d))
                if max_px is not None and d[i] > max_px:
                    continue
                return {"xy": r["xy"][i].tolist(), "screen": [float(tr["sx0"][i]), float(tr["sy0"][i])],
                        "on_text": bool(tr["on_text"][i]), "surface": kind, "err_px": float(d[i])}
        return None


# ----------------------------------------------------------------------------- proportions of a reference scene
def _arena_frame(arena):
    O = np.asarray(arena["origin"], np.float64)
    u = np.asarray(arena["toward"], np.float64) - O
    L = float(np.hypot(*u)); u = u / L
    n = np.array([u[1], -u[0]])
    return O, u, n, L


def derive_proportions(cfg: dict, feats: dict | None = None) -> dict:
    """The proportions file of a reference scene: ``cfg`` is the resolved scene with all its layer blocks. Lengths in
    the arena frame are fractions of the arena length, camera-frame ones fractions of the camera-landmark distance,
    point props are screen targets of the opening frame; names, labels and comments are dropped."""
    from src.core import common
    cc = cfg["crowds"]
    cam = np.asarray(common.camera_state(cfg, 0.0)["pos"], np.float64)
    tgt = np.asarray(common.camera_target(cfg), np.float64)
    D = float(np.hypot(*(tgt - cam[:2])))
    yaw = float(common.camera_state(cfg, 0.0)["yaw"])
    fwd = np.array([math.cos(yaw), math.sin(yaw)]); right = np.array([fwd[1], -fwd[0]])
    O, u, n, L = _arena_frame(cc["arena"])
    g = Geometry(cfg, feats if feats is not None else {"roads": [], "buildings": [], "land": []})
    r4 = lambda v: round(float(v), 5)

    def L_(v): return r4(v / L)
    def D_(v): return r4(v / D)
    def rel3(p): return [D_(float(np.dot(np.asarray(p[:2]) - cam[:2], fwd))), D_(float(np.dot(np.asarray(p[:2]) - cam[:2], right))), D_(p[2])]
    def scr(xy): return [r4(v[0]) for v in g.screen([xy])[:2]]

    def sl(p): return [L_(v) for v in ((np.asarray(p, np.float64) - O) @ u, (np.asarray(p, np.float64) - O) @ n)]

    P: dict = {"_comment": "Proportions of a reference scene, derived by src.agent.layout.derive_proportions; no names. "
                           "Arena-frame lengths are fractions of the arena length, camera-frame ones of the "
                           "camera-landmark distance, props are screen targets of the opening frame.",
               "ref": {"camera_landmark_m": round(D, 2), "arena_len_m": round(L, 2)}}
    cr: dict = {"lengths": {k: L_(cc[k]) for k in ("near_s0_m", "front_s_m", "field_s1_m", "near_half_width_m",
                                                       "field_half_width_m") if k in cc}}
    cr["fronts"] = [{**({"s": L_(f["s_m"])} if "s_m" in f else {}), "l": L_(f["l_m"]), "facing": f["facing"],
                    "half_width": L_(f["half_width_m"])} for f in cc.get("fronts", [])]
    cr["streams"] = [{"from": [L_(s.get("from")[0]), L_(s["from"][1])], "to": [L_(s["to"][0]), L_(s["to"][1])],
                      **({"from_ref": s["from_ref"]} if "from_ref" in s else {}),
                      **({"to_ref": s["to_ref"]} if "to_ref" in s else {}), "density": s["density"]}
                     for s in cc.get("streams", [])]
    cr["runner_corridors"] = [{"from": [L_(c["from"][0]), L_(c["from"][1])], "to": [L_(c["to"][0]), L_(c["to"][1])],
                               "agents": c["agents"]} for c in cc.get("runner_corridors", [])]
    cr["far_masses"] = [{"at": sl(m["centre"]), "radius": L_(m["radius_m"]), "subclusters": m["subclusters"],
                         "agents": m["agents"]} for m in cc.get("far_masses", [])]
    cr["marches"] = [{"segments": [{k: v for k, v in sg.items() if k not in ("label", "arc_m")}
                                   for sg in m["segments"]],
                      "arc_m_fractions": [[L_(sg["arc_m"][0]), L_(sg["arc_m"][1])] for sg in m["segments"]]}
                     for m in cc.get("marches", [])]
    cr["convoy"] = {k: cc["convoy"][k] for k in ("t0", "t1", "n", "gap_m") if k in cc.get("convoy", {})}
    cr["statue_ring"] = {k: cc[k] for k in ("statue_ring_agents", "statue_ring_r0_m", "statue_ring_r1_m") if k in cc}
    zones = cc.get("exclusion_zones", [])
    cr["statue_zone_m"] = zones[0][2] if zones else 28.0
    cr["prop_zone_m"] = round(float(np.mean([z[2] for z in zones[-4:]])), 2) if len(zones) >= 4 else 8.5
    P["crowds"] = cr
    # ---- props as screen targets
    pl = cfg["press"]["layout"]
    anchor = lambda d, lat: cam[:2] + fwd * d + right * lat
    P["press"] = {"statue": scr(anchor(*pl["statue"])), "truck": scr(anchor(*pl["truck"])),
                  "police": scr(anchor(*pl["police"])), "barricades": [scr(anchor(*b)) for b in pl.get("barricades", [])]}
    fires = []
    boom = next((e for e in cfg.get("timeline", []) if e.get("type") == "explosion"), None)
    for f in cfg["fires"]["large"]:
        item = {k: v for k, v in f.items() if k not in ("name", "x", "y", "at")}
        if f.get("event") == "explosion" and boom is not None:
            item["event"] = True
            item["timing"] = {k: round(item.pop(k) - boom["t_s"], 3) for k in
                              ("grow_start_s", "grow_end_s", "decay_start_s", "decay_end_s") if k in item}
            P["explosion_target"] = scr(boom["at"]["xy"])
        else:
            item["target"] = scr([f["x"], f["y"]])
        fires.append(item)
    P["fires"] = fires
    # ---- camera-frame blocks
    dr = {}
    for name, d in cfg["drones"].items():
        if name == "sweep":
            s = {k: v for k, v in d.items() if k != "comment"}
            s["centre"] = rel3(d["centre"]); s["amp"] = [D_(a) for a in d["amp"]]
            dr[name] = s
            continue
        e = {k: v for k, v in d.items() if k not in ("start", "end", "search_target_start", "search_target_bridge", "pts")}
        e["pts"] = [[p[0], p[1], p[2], D_(p[3])] for p in d["pts"]]
        for k in ("start", "end", "search_target_start"):
            if k in d:
                e[k] = rel3(d[k])
        if "search_target_bridge" in d:
            e["search_target_bridge"] = "bridge"
        dr[name] = e
    P["drones"] = dr
    dp = {}
    for name, d in cfg["dieselpunk"]["paths"].items():
        e = copy.deepcopy(d)
        if "pts" in e:
            e["pts"] = [[p[0], p[1], p[2], D_(p[3])] for p in e["pts"]]
        if "centre" in e:
            e["centre"] = [e["centre"][0], e["centre"][1], D_(e["centre"][2])]
            e["drift"] = [e["drift"][0], e["drift"][1], D_(e["drift"][2])]
            sl_ = e.get("searchlights", {})
            sl_.pop("comment", None)
            for t in sl_.get("targets", []):
                t["centre"] = rel3(t["centre"]); t["amp"] = [D_(a) for a in t["amp"]]
            sl_["range_m"] = D_(sl_["range_m"]) if "range_m" in sl_ else None
        dp[name] = e
    P["dieselpunk_paths"] = dp
    hp = cfg["hero_pass"]["path"]
    P["hero_pass"] = {"path": {"t0": hp["t0"], "a": [hp["a"][0], hp["a"][1], D_(hp["a"][2])],
                               "t1": hp["t1"], "b": [hp["b"][0], hp["b"][1], D_(hp["b"][2])]},
                      "bay_s": cfg["hero_pass"].get("bay_s")}
    hz = cfg["horizon"]
    P["horizon"] = {"fresh_t0_s": hz["fresh_t0_s"], "old": [{k: v for k, v in o.items() if k != "name"} for o in hz["old"]],
                    "fresh": hz["fresh"]}
    w = cfg["weather"]
    P["weather"] = {"strikes": [{**{k: v for k, v in s.items() if k not in ("dist_m", "lateral_m")},
                                 "dist": D_(s["dist_m"]), "lateral": D_(s["lateral_m"])}
                                for s in w["lightning"]["strikes"]],
                    "drops": w["leaflets"]["drops"],
                    "close": {k: w["leaflets"]["close"][k] for k in ("top_m", "spread_m", "west_fraction")},
                    "landed": w["leaflets"]["landed"] and {k: v for k, v in w["leaflets"]["landed"].items()
                                                           if k not in ("origin", "axis_back_deg")},
                    "rain_splash_spread_m": w.get("rain_splash_spread_m")}
    P["armour"] = {"direction": cfg["armour"].get("direction", -1)}
    return P


# ----------------------------------------------------------------------------- the rules
class Layout:
    def __init__(self, cfg: dict, feats: dict, props: dict | None = None, geometry: "Geometry | None" = None,
                 ban: dict | None = None, solver=None):
        self.cfg, self.feats = cfg, feats
        self.solver = solver                                     # (cfg, request, feats) -> ((x, y), ranked); default: the engine's
        self.solver_unavailable = False
        self.rave_xy = None
        self._fire_xys: list = []
        self.P = props or load_proportions()
        self.g = geometry or Geometry(cfg, feats)
        self.ban = {k: [tuple(float(x) for x in z) for z in v] for k, v in (ban or {}).items()}   # layer -> (x, y, r) zones
        self.patch: dict = {}
        self.skipped: list[dict] = []
        self.checks: list[dict] = []
        self.notes: list[str] = []
        self.q = float(np.clip(self.g.D / self.P["ref"]["camera_landmark_m"], *CLAMP_Q))
        self.arena = None
        self.arena_kind = None                                   # "open_space" | "street_fallback" | None
        self.k = 1.0
        self.pos: dict = {}                                      # name -> world xy of what was placed
        self.used_names: set[str] = set()
        self.bridge = None

    def _solve(self, request, cfg=None):
        cfg = cfg or self.cfg
        if self.solver is not None:
            return self.solver(cfg, request, self.feats)
        from src.core.placement import solve
        return solve(cfg, request, self.feats, use_cache=False)

    def relaxations(self, request):
        """The request, then at most ``MAX_RELAX`` looser versions: wider x / y windows, a lower ``see_height_m``, and
        finally without the soft terms (dark, far_from, on)."""
        r = copy.deepcopy(request)
        yield r
        for step in range(1, MAX_RELAX + 1):
            r = copy.deepcopy(r)
            for k, pad in (("x", 0.15), ("y", 0.12)):
                if k in r:
                    lo, hi = r[k]
                    r[k] = [round(max(0.0, lo - pad), 3), round(min(1.0, hi + pad), 3)]
            if "see_height_m" in r:
                r["see_height_m"] = round(max(1.5, r["see_height_m"] * 0.6), 1)
            if step >= 3:
                for k in ("dark", "far_from", "on"):
                    r.pop(k, None)
            yield r

    def place_request(self, request, what, cfg=None):
        """Solve ``request`` as the engine will at load time, relaxing it when it does not resolve or does not fit.
        Returns ``(request, (x, y), steps)`` or ``None`` when nothing resolves (the caller skips the layer, or falls
        back to a fixed point). A request that could not be solved is never returned, so it is never written."""
        first_fit = None
        err = None
        no_fire_terms = False
        for n, r in enumerate(self.relaxations(request)):
            if no_fire_terms:
                r = {k: v for k, v in r.items() if k != "dark"}
                r["far_from"] = {k: v for k, v in r.get("far_from", {}).items() if k != "fires"}
            try:
                xy, ranked = self._solve(r, cfg)
            except RecursionError:                             # the fire terms re-enter the scene loader (see the notes)
                no_fire_terms = True
                err = "the fire terms of the request recurse through the scene loader"
                continue
            except ValueError as e:                            # "no candidate ground in view": loosen and retry
                err = str(e)
                continue
            except (KeyError, ImportError, OSError, TypeError) as e:   # the scene lacks what the solver reads: cannot judge
                self.notes.append(f"{what}: the placement solver could not run ({type(e).__name__}: {e})")
                self.solver_unavailable = True
                return None
            xy = (round(float(xy[0]), 1), round(float(xy[1]), 1))
            if not ranked or ranked[0].get("fits", True):
                if n:
                    self.notes.append(f"{what}: placement request relaxed {n} step(s) to resolve")
                return r, xy, n
            first_fit = first_fit or (r, xy, n)
        if first_fit is not None:                              # resolves, but nowhere that keeps the whole window
            r, xy, n = first_fit
            self.notes.append(f"{what}: the request resolves only without fitting its screen window")
            return first_fit
        self.notes.append(f"{what}: no placement resolves after {MAX_RELAX} relaxations ({err})")
        return None

    def skip(self, layer, reason):
        self.skipped.append({"layer": layer, "reason": reason})

    def banned(self, layer):
        """Zones (x, y, r) a refinement round forbids to the point elements of ``layer`` (see :func:`refine_layout`)."""
        return list(self.ban.get(layer, []))

    def check(self, name, xy, window=FRAME, ground=True, radius=None):
        tr = self.g.track(np.atleast_2d(xy))
        self.checks.append({"name": name, "xy": [round(float(v), 1) for v in np.asarray(xy).ravel()[:2]],
                            "radius_m": round(float(radius if radius is not None else DEFAULT_ELEMENT_M), 1),
                            "screen": [round(float(tr["sx0"][0]), 3), round(float(tr["sy0"][0]), 3)],
                            "in_frame": bool(self.g.fits(tr, window)[0]), "on_text": bool(tr["on_text"][0])})

    def set(self, path, value):
        d = self.patch
        keys = path.split(".")
        for k in keys[:-1]:
            d = d.setdefault(k, {})
        d[keys[-1]] = value

    # --- road chains
    def _chains(self):
        if hasattr(self, "_chain_cache"):
            return self._chain_cache
        groups: dict[str, list] = {}
        for f in self.feats.get("roads", []):
            t = f["tags"]
            if f["type"] != "way" or t.get("highway") not in DRIVABLE or t.get("bridge") in ("yes", "viaduct") \
                    or t.get("tunnel") in ("yes", "building_passage"):
                continue
            groups.setdefault(t.get("name") or f"id:{f['id']}", []).append(f)
        out = []
        for key, ways in groups.items():
            ids = {id(w) for w in ways}
            c = chain_ways({"roads": ways}, lambda f: True)
            if c is None:
                continue
            cls = max(DRIVABLE.get(w["tags"]["highway"], 0.5) for w in ways)
            out.append({"key": key, "named": not key.startswith("id:"), "chain": c, "weight": cls,
                        "width": max(street_width(w["tags"]) for w in ways)})
        self._chain_cache = out
        return out

    def _runs(self, chain, window, step=8.0, min_len=60.0):
        """Contiguous arcs of the chain that stay inside ``window`` for the whole loop: [(a, b)] in metres."""
        pts, s = _resample(chain, step)
        ok = self.g.fits(self.g.track(pts, lift=0.5), window)
        runs, start = [], None
        for i, v in enumerate(np.r_[ok, False]):
            if v and start is None:
                start = i
            elif not v and start is not None:
                if s[i - 1] - s[start] >= min_len:
                    runs.append((float(s[start]), float(s[i - 1])))
                start = None
        return runs

    def _best_run(self, window, exclude=(), named_only=False, weight=False, min_len=60.0):
        best = None
        for c in self._chains():
            if c["key"] in exclude or (named_only and not c["named"]):
                continue
            for a, b in self._runs(c["chain"], window, min_len=min_len):
                score = (b - a) * (c["weight"] if weight else 1.0)
                if best is None or score > best[0]:
                    best = (score, c, a, b)
        return best

    @staticmethod
    def _slice(chain, a, b, n=None, step=None):
        pts, s = _resample(chain, 4.0)
        m = (s >= a) & (s <= b)
        pts = pts[m]
        if n:
            idx = np.linspace(0, len(pts) - 1, n).round().astype(int)
            return pts[idx]
        if step:
            return pts[:: max(1, int(step / 4.0))]
        return pts

    # --- arena -------------------------------------------------------------------------------------------------
    def find_arena(self):
        g = self.g
        r = g.raster()
        tr = r["tr"]
        import cv2
        n = r["shape"][0]
        step, x0, y0 = r["step"], r["x0"], r["y0"]
        fit = g.fits(tr, LOWMID)
        v = r["xy"] - g.cam[:2]
        along, side = v @ g.fwd / g.D, v @ g.right / g.D
        between = (along > 0.0) & (along < 1.0) & (np.abs(side) < 0.6)
        best = None
        min_area = 0.01 * g.D ** 2
        for f in g.feats.get("land", []):
            t = f["tags"]
            if not (t.get("leisure") in ("park", "garden") or t.get("landuse") == "grass" or t.get("place") == "square"
                    or t.get("highway") == "pedestrian" or t.get("area") == "yes") or t.get("natural") == "water":
                continue
            rings = _rings(f)
            if sum(_shoelace(rg) for rg in rings) < min_area:
                continue
            m = np.zeros((n, n), np.uint8)
            for ring in rings:
                pts = ((np.asarray(ring, np.float64) - (x0, y0)) / step).astype(np.int32)
                if len(pts) >= 3:
                    cv2.fillPoly(m, [pts], 1)
            inside = m.ravel()[r["idx"]] > 0
            cells = inside & fit & between
            area = float(cells.sum()) * step * step
            if area >= min_area and (best is None or area > best[0]):
                best = (area, np.flatnonzero(cells), f)
        if best is None:
            return None
        area, cells, f = best
        xy = r["xy"][cells]
        c = xy.mean(axis=0)
        u = g.tgt - c
        u /= np.hypot(*u)
        n_ = np.array([u[1], -u[0]])
        # the arena's far end is where the whole open space ends (not only its visible part)
        ring = np.vstack([np.asarray(rg, np.float64) for rg in _rings(f)])
        a = (ring - c) @ u
        b = (ring - c) @ n_
        a_min = min(float(a.min()), float(((xy - c) @ u).min()))
        near = a < a.min() + 0.1 * (a.max() - a.min() + 1e-9)
        origin = c + u * a_min + n_ * float(np.median(b[near]))
        return {"origin": [round(float(origin[0]), 1), round(float(origin[1]), 1)],
                "toward": [round(float(g.tgt[0]), 1), round(float(g.tgt[1]), 1)], "area_m2": area}

    def find_street_arena(self):
        """Fallback when no open space qualifies (a street grid): the widest and longest stretch of drivable street
        that stays in frame between the camera and the landmark. The arena starts at its camera-side end and looks
        towards the landmark, like a park arena does. None when no street qualifies."""
        g = self.g
        best = None
        for c in self._chains():
            pts, sm = _resample(c["chain"], 8.0)
            for a, b in self._runs(c["chain"], LOWMID, step=8.0, min_len=STREET_ARENA_MIN_RUN_M):
                seg = pts[(sm >= a) & (sm <= b)]
                v = seg - g.cam[:2]
                along, side = v @ g.fwd / g.D, v @ g.right / g.D
                seg, along = seg[(along > 0.0) & (along < 1.0) & (np.abs(side) < 0.6)], along[(along > 0.0) & (along < 1.0) & (np.abs(side) < 0.6)]
                length = 8.0 * len(seg)
                if length < STREET_ARENA_MIN_RUN_M:
                    continue
                o = seg[int(np.argmin(along))]
                if float(np.hypot(*(g.tgt - o))) < STREET_ARENA_MIN_LEN_M or not g.in_frame(o, CROWD)[0]:
                    continue
                score = length * c["width"]
                if best is None or score > best[0]:
                    best = (score, o, c, length)
        if best is None:
            return None
        _, o, c, length = best
        return {"origin": [round(float(o[0]), 1), round(float(o[1]), 1)],
                "toward": [round(float(g.tgt[0]), 1), round(float(g.tgt[1]), 1)], "area_m2": length * c["width"],
                "kind": "street_fallback", "street": c["key"], "street_len_m": length, "width_m": c["width"]}

    def crowds_arena(self):
        a = self.find_arena()
        self.arena_kind = "open_space" if a is not None else None
        if a is None:
            a = self.find_street_arena()
            if a is not None:
                self.arena_kind = "street_fallback"
                self.notes.append(f"arena: street_fallback (no open space in frame): {a['street']!r}, {a['street_len_m']:.0f} m "
                                  f"in frame x {a['width_m']:.0f} m wide")
        if a is None:
            for part in ("arena", "fronts", "streams", "runner_corridors", "far_masses"):
                self.skip(f"crowds.{part}", "no open space (park or plaza) and no street in frame between the camera and the landmark")
            return
        O, u, n, L = _arena_frame(a)
        self.arena = {"O": O, "u": u, "n": n, "L": L}
        self.k = float(np.clip(L / self.P["ref"]["arena_len_m"], *CLAMP_K))
        self.set("crowds.arena", {"origin": a["origin"], "toward": a["toward"]})
        self.notes.append(f"arena {a['area_m2']:.0f} m2 in frame, length {L:.0f} m, scale {self.k:.2f}")
        cp = self.P["crowds"]
        S = L                                                  # arena-frame fractions are of the arena length
        Lk = lambda v: round(v * S, 1)
        for key, v in cp["lengths"].items():
            self.set(f"crowds.{key}", Lk(v))
        world = lambda s, l: O + u * s + n * l
        events = {e["type"]: e for e in self.cfg.get("timeline", []) if e.get("type") in ("police_charges", "teargas_volley")}
        charge = {int(i): t for t, i in events["police_charges"]["at"]} if "police_charges" in events else {}
        gas = events["teargas_volley"]["times_s"] if "teargas_volley" in events else []
        fronts = []
        for i, f in enumerate(cp["fronts"]):
            s = f.get("s")
            p = world(s * S if s is not None else cp["lengths"]["front_s_m"] * S, f["l"] * S)
            if not self.g.in_frame(p, CROWD)[0]:
                self.notes.append(f"front {i} dropped: out of frame")
                continue
            o = {**({"s_m": Lk(s)} if s is not None else {}), "l_m": Lk(f["l"]), "facing": f["facing"],
                 "half_width_m": Lk(f["half_width"])}
            if i in charge:
                o["charge_s"] = charge[i]
            if i < len(gas):
                o["gas_s"] = gas[i]
            fronts.append(o)
        if fronts:
            self.set("crowds.fronts", fronts)
        else:
            self.skip("crowds.fronts", "every front would fall out of frame")
        keep = lambda pts: bool(self.g.in_frame(np.array(pts), CROWD)[:].all())
        ref_val = lambda key: cp["lengths"].get(key, 0.0) * S

        def ends(s):
            out = []
            for end, ref in ((s["from"], s.get("from_ref")), (s["to"], s.get("to_ref"))):
                out.append(world(end[0] * S + (ref_val(ref) if ref else 0.0), end[1] * S))
            return out

        streams = []
        for s in cp["streams"]:
            if keep(ends(s)):
                o = {"from": [Lk(s["from"][0]), Lk(s["from"][1])], "to": [Lk(s["to"][0]), Lk(s["to"][1])],
                     "density": s["density"]}
                for rk in ("from_ref", "to_ref"):
                    if rk in s:
                        o[rk] = s[rk]
                streams.append(o)
        if streams:
            self.set("crowds.streams", streams)
        else:
            self.skip("crowds.streams", "no stream stays in frame")
        runners = [{"from": [Lk(c["from"][0]), Lk(c["from"][1])], "to": [Lk(c["to"][0]), Lk(c["to"][1])],
                    "agents": int(round(c["agents"] * self.k))}
                   for c in cp["runner_corridors"] if keep([world(c["from"][0] * S, c["from"][1] * S),
                                                             world(c["to"][0] * S, c["to"][1] * S)])]
        if runners:
            self.set("crowds.runner_corridors", runners)
        else:
            self.skip("crowds.runner_corridors", "no corridor stays in frame")
        far = []
        for m in cp["far_masses"]:
            p = world(m["at"][0] * S, m["at"][1] * S)
            if self.g.in_frame(p, CROWD)[0] and not self._in_building(p):
                far.append({"centre": [round(float(p[0]), 1), round(float(p[1]), 1)], "radius_m": Lk(m["radius"]),
                            "subclusters": m["subclusters"], "agents": int(round(m["agents"] * self.k ** 2))})
        if far:
            self.set("crowds.far_masses", far)
        else:
            self.skip("crowds.far_masses", "no far mass stays in frame")

    def _in_building(self, p):
        r = self.g.raster()
        i, j = int((p[0] - r["x0"]) / r["step"]), int((p[1] - r["y0"]) / r["step"])
        n = r["shape"][0]
        return not (0 <= i < n and 0 <= j < n) or bool(r["masks"]["blocked"][j, i])

    # --- streets ------------------------------------------------------------------------------------------------
    def armour(self, used):
        b = self._best_run(LOWER, exclude=used, min_len=100.0)
        if b is None:
            self.skip("armour", "no street crosses the lower half of the frame for 100 m")
            return None
        _, c, a, e = b
        pts = self._slice(c["chain"], a, e, step=30.0)
        if np.dot(pts[-1] - pts[0], self.g.right) < 0:           # left -> right on screen; the layer runs it reversed
            pts = pts[::-1]
        self.set("armour.fallback_path", [[round(float(x), 1), round(float(y), 1)] for x, y in pts])
        self.set("armour.direction", self.P["armour"]["direction"])
        self.set("armour.road_names", [])
        self.notes.append(f"armour on {c['key']!r}, {e - a:.0f} m in the lower half")
        return c["key"]

    def convoy(self, used):
        b = self._best_run(LOWMID, exclude=used, weight=True, min_len=80.0)
        if b is None:
            self.skip("crowds.convoy", "no carriageway stays in the mid/lower frame for 80 m")
            return None
        _, c, a, e = b
        a = max(a, e - 600.0)
        pts = self._slice(c["chain"], a, e, n=3)
        if np.hypot(*(pts[0] - self.g.tgt)) < np.hypot(*(pts[-1] - self.g.tgt)):
            pts = pts[::-1]                                       # towards the landmark
        conv = {"path": [[round(float(x), 1), round(float(y), 1)] for x, y in pts], **self.P["crowds"]["convoy"]}
        self.set("crowds.convoy", conv)
        self.notes.append(f"convoy on {c['key']!r}")
        return c["key"]

    def marches(self, used):
        tmpl = self.P["crowds"]["marches"]
        chosen, taken = [], set(used)
        for _ in range(4):
            b = self._best_run(LOWMID, exclude=taken, named_only=True, min_len=80.0)
            if b is None:
                break
            chosen.append(b)
            taken.add(b[1]["key"])
        if len(chosen) < 2:
            self.skip("crowds.marches", f"only {len(chosen)} named street(s) cross the frame for 80 m (need 2)")
            return
        out = []
        for i, (_, c, a, e) in enumerate(chosen):
            t = tmpl[i % len(tmpl)]
            e = min(e, a + 560.0 * self.k)
            segs_t = t["segments"]
            span = e - a
            # camera-side stretch first: the layer's "near" stretch is the part of the run closer to the camera
            pts, s = _resample(self._slice(c["chain"], a, e), 4.0)
            dcam = np.hypot(*(pts - self.g.cam[:2]).T)
            near_first = dcam[0] < dcam[-1]
            reverse = bool(np.hypot(*(c["chain"][0] - self.g.tgt)) < np.hypot(*(c["chain"][-1] - self.g.tgt)))
            segs = []
            for j, sg in enumerate(segs_t):
                lo = a + span * j / len(segs_t)
                hi = a + span * (j + 1) / len(segs_t)
                o = dict(sg)
                o["label"] = f"{c['key']} {j + 1}"
                o["arc_m"] = [round(lo, 1), round(hi, 1)]
                o["reverse"] = reverse                   # marching towards the landmark
                segs.append(o)
            out.append({"label": c["key"], "osm_names": [c["key"]], "segments": segs})
        self.set("crowds.marches", out)
        self.notes.append("marches on " + ", ".join(repr(c["key"]) for _, c, _, _ in chosen))
        return [c["key"] for _, c, _, _ in chosen]

    def bridge_rule(self):
        g = self.g
        best = None
        for layer in ("landmarks", "roads"):
            for f in g.feats.get(layer, []):
                t = f["tags"]
                if f["type"] != "way" or not t.get("name") or not (t.get("bridge") in ("yes", "viaduct")
                                                                    or t.get("man_made") == "bridge"):
                    continue
                c = np.asarray(f["coords"], np.float64)
                if len(c) < 2:
                    continue
                pts, _ = _resample(c, 10.0)
                ok = g.fits(g.track(pts, lift=4.0), LOWMID)
                length = float(np.hypot(*(c[-1] - c[0])))
                seen = float(ok.mean()) * length                    # metres of the deck that stay in frame
                if seen >= 60.0 and ok.mean() >= 0.5 and (best is None or seen > best[0]):
                    best = (seen, t["name"], layer, pts[ok].mean(axis=0))
        if best is None:
            self.skip("crowds.bridge", "no named OSM bridge stays in the mid/lower frame")
            return
        self.set("crowds.bridge", {"osm_name_contains": best[1], "layer": best[2]})
        self.bridge = best[3]
        self.notes.append(f"bridge {best[1]!r} ({best[0]:.0f} m in frame)")

    # --- props ---------------------------------------------------------------------------------------------------
    def press(self):
        pp = self.P["press"]
        g = self.g
        ban = self.banned("press")
        statue = g.pick_near(pp["statue"], ["open", "ground"], rad=12.0, avoid=ban)
        if statue is None:
            self.skip("press", "no open ground in the mid/lower band for the statue")
            return
        zones = [*ban, (*statue["xy"], 40.0)]
        truck = g.pick_near(pp["truck"], ["road", "open"], avoid=zones)
        if truck is None:
            self.skip("press", "no roadway or plaza in the mid/lower band for the truck")
            return
        zones.append((*truck["xy"], 18.0))
        police = g.pick_near(pp["police"], ["road", "open"], avoid=zones)
        if police is None:
            self.skip("press", "no roadway or plaza in the mid/lower band for the police")
            return
        zones.append((*police["xy"], 12.0))
        bars = []
        for t in pp["barricades"]:
            b = g.pick_near(t, ["road"], avoid=zones, allow_text=True)
            if b:
                bars.append(b)
                zones.append((*b["xy"], 25.0))
        view = np.asarray(g.fwd)
        rel = lambda p: [round(float((np.asarray(p) - g.cam[:2]) @ g.fwd), 1),
                         round(float((np.asarray(p) - g.cam[:2]) @ g.right), 1)]
        self.set("press.layout", {"statue": rel(statue["xy"]), "truck": rel(truck["xy"]), "police": rel(police["xy"]),
                                  "barricades": [rel(b["xy"]) for b in bars]})
        self.pos.update(statue=statue["xy"], truck=truck["xy"], police=police["xy"],
                        barricades=[b["xy"] for b in bars])
        for name, it, rad in (("press.statue", statue, 12.0), ("press.truck", truck, 9.0), ("press.police", police, 6.0)):
            self.check(name, it["xy"], LOWMID, radius=rad)
        for i, b in enumerate(bars):
            self.check(f"press.barricade{i}", b["xy"], LOWMID, radius=6.0)
        if statue["surface"] != "open":
            self.notes.append("statue placed on plain ground: no park or plaza in the band")

    def _cfg_with_fires(self):
        """The scene as the rave's request sees it: the fires written by this layout with x, y filled in (the solver reads
        ``fires.large[].x`` for ``dark`` and ``far_from``; a fire that is itself a request has none until resolved)."""
        large = (self.patch.get("fires") or {}).get("large")
        if not large:
            return self.cfg
        exy = self._event_xy(self._explosion())
        filled = []
        for o, xy in zip(large, self._fire_xys):
            o = {k: v for k, v in o.items() if k != "at"}
            filled.append({**o, "x": xy[0], "y": xy[1]} if xy is not None else o)
        try:                                                  # the solver memoises its fire system by process: not ours
            from src.core import placement
            placement._MEMO.pop("fires", None)
        except (ImportError, AttributeError):
            pass
        cfg = {**self.cfg, "fires": {**(self.cfg.get("fires") or {}), "large": filled},
               "timeline": self.patch.get("timeline") or self.cfg.get("timeline", [])}
        try:                                                  # time references (grow_s at the event, ...) to plain numbers
            from src.scene.resolve import resolve
            return resolve(cfg, places=False)
        except (ValueError, KeyError):
            return cfg

    def rave(self):
        from src.rave.placement import DEFAULT_REQUEST
        ev = self._explosion()
        moments = sorted({*self.key_times(), *([round(float(ev["t_s"]), 2)] if ev and isinstance(ev.get("t_s"), (int, float)) else [])})
        req = {**copy.deepcopy(DEFAULT_REQUEST), "at_s": moments}      # judged at the moments the viewer looks
        got = self.place_request(req, "rave", self._cfg_with_fires())
        if got is None and self.solver_unavailable:
            self.set("rave.centre", {"place": req})           # a config the solver cannot probe: keep the request as it was
            return
        if got is None:
            self.skip("rave", "no ground in view resolves the rave's placement request, even relaxed")
            return
        self.rave_xy = got[1]
        if "dark" in got[0] or "fires" in got[0].get("far_from", {}):
            # `dark` / `far_from fires` make the engine build the fire system while it resolves the scene, and the
            # fires are not in the scene it solves against until it is resolved (a fire that is a request has no x, y,
            # and an explosion event re-enters the loader): write the point solved here, with the fires known
            self.set("rave.centre", list(got[1]))
            self.notes.append("rave.centre written as the point solved here (judged at "
                              f"{', '.join(f'{t:g}s' for t in got[0].get('at_s', []))}): a request with fire terms "
                              "cannot be resolved by the engine at load time")
        else:
            self.set("rave.centre", {"place": got[0]})

    def blast_request(self, t, near):
        """A placement request for the explosion: in frame, off the statement block, its column seen over the roofs at
        ``t`` and just after, at about the distance of ``near`` (the hero)."""
        d = float(np.hypot(*(np.asarray(near, np.float64) - self.g.cam[:2])))
        return {"x": [0.1, 0.9], "y": [0.2, 0.8], "on": "any", "text": False, "see_height_m": SEE_BLAST_M,
                "at_s": [round(float(t) + dt, 2) for dt in BLAST_WINDOW_S], "prefer_distance_m": round(d, 1),
                "distance_m": [max(100.0, 0.3 * d), 1.8 * d]}

    def fire_request(self, hit, radius):
        """A placement request for a fire: the screen neighbourhood of the geometric pick, its flames seen over the
        roofs at the key times. Windows differ per fire, so the requests resolve to different points."""
        tr = self.g.track(np.atleast_2d(hit["xy"]))
        sx, sy = float(tr["sx0"][0]), float(tr["sy0"][0])
        d = float(np.hypot(*(np.asarray(hit["xy"], np.float64) - self.g.cam[:2])))
        return {"x": [round(max(0.03, sx - 0.1), 3), round(min(0.97, sx + 0.1), 3)],
                "y": [round(max(0.03, sy - 0.07), 3), round(min(0.97, sy + 0.07), 3)], "on": "any", "text": False,
                "see_height_m": SEE_FIRE_M, "at_s": self.key_times(), "prefer_distance_m": round(d, 1),
                "distance_m": [max(100.0, 0.5 * d), 1.6 * d], "radius_m": round(radius * 0.5, 1)}

    def fires(self):
        g = self.g
        tmpl = self.P["fires"]
        ev = next((e for e in self.cfg.get("timeline", []) if e.get("type") == "explosion"), None)
        placed, out, zones, xys = [], [], [*self.banned("fires"), *self.zone_list()], []
        count = 0
        for f in tmpl:
            if count >= 5:
                break
            o = copy.deepcopy(f)
            if o.pop("event", False):
                if ev is None:
                    self.skip("fires.large[explosion]", "the timeline has no explosion event to anchor a fire to")
                    continue
                if "at" not in ev and isinstance(ev.get("t_s"), (int, float)) and \
                        (got := self.place_request(self.blast_request(ev["t_s"], g.tgt), "fires.explosion")):
                    _, xy, _ = got                             # timeline `at` takes xy / lat-lon / event, not a request
                    self._set_event_at(ev["id"], {"xy": list(xy)})
                    self.notes.append("the explosion event had no position: solved with the placement solver "
                                      f"(its column seen over the roofs at t={ev['t_s']:g} s)")
                    ev = {**ev, "at": {"xy": list(xy)}}
                elif "at" not in ev:
                    hit = g.pick_near(self.P["explosion_target"], ["road", "open"], window=FRAME, rad=20.0,
                                      avoid=zones, allow_text=True)
                    if hit is None:
                        self.skip("fires.large[explosion]", "the explosion has no position and no roadway or plaza fits")
                        continue
                    tl = copy.deepcopy(self.cfg["timeline"])
                    next(e for e in tl if e["id"] == ev["id"])["at"] = {"xy": [round(v, 1) for v in hit["xy"]]}
                    self.set("timeline", tl)
                    self.notes.append("the explosion event had no position: set on a roadway or plaza")
                    ev = {**ev, "at": {"xy": hit["xy"]}}
                o["at"] = {"event": ev["id"]}
                o["event"] = "explosion"
                for k, off in o.pop("timing", {}).items():
                    o[k] = ({"event": ev["id"], **({"plus_s": off} if off else {})} if k.startswith("grow")
                            else round(min(ev["t_s"] + off, 14.6), 2))
                exy = self._event_xy(ev)
                xys.append(exy)
                self.check("fires.explosion", exy)
                zones.append((*exy, float(o.get("radius", 40.0))))
                out.append(o)
                count += 1
                continue
            tgt = o.pop("target")
            hit = g.pick_near(tgt, ["road", "open"], window=FRAME, rad=float(o.get("radius", 20.0)) * 0.5,
                              avoid=[(x, y, r) for x, y, r in zones], allow_text=True)
            if hit is None:
                self.skip(f"fires.large[{count}]", "no roadway or plaza in frame near the target")
                continue
            rad = float(o.get("radius", 20.0))
            got = self.place_request(self.fire_request(hit, rad), f"fires.large[{count}]")
            if got is not None and any(np.hypot(got[1][0] - zx, got[1][1] - zy) < zr for zx, zy, zr in zones):
                self.notes.append(f"fires.large[{count}]: the solver put it on another element: kept the geometric pick")
                got = None
            if got is not None:
                o["at"] = {"place": got[0]}                    # the engine resolves it at load time, to the point checked here
                hit = {**hit, "xy": list(got[1])}
            else:                                              # keep the geometric pick as fixed coordinates
                o["x"], o["y"] = (round(v, 1) for v in hit["xy"])
            zones.append((hit["xy"][0], hit["xy"][1], 2.0 * float(o.get("radius", 20.0))))
            self.check(f"fires.large[{count}]", hit["xy"], radius=float(o.get("radius", 20.0)))
            self.pos.setdefault("fires", []).append((hit["xy"][0], hit["xy"][1], float(o.get("radius", 20.0))))
            xys.append(tuple(hit["xy"]))
            out.append(o)
            count += 1
        if len(out) < 3:
            self.skip("fires.large", f"only {len(out)} fire(s) fit (need 3)")
            return
        for i, o in enumerate(out):
            o["name"] = f"fire_{i + 1}"
        self.set("fires.large", out)
        self._fire_xys = xys

    def zone_list(self):
        return [(p[0], p[1], 1.0) for p in self.pos.get("barricades", [])]

    # --- camera-relative blocks ----------------------------------------------------------------------------------
    def camera_blocks(self):
        g, P, q, D = self.g, self.P, self.q, self.g.D
        d = lambda v: round(v * D, 1)
        abs3 = lambda r: [*(round(float(v), 1) for v in g.from_cam(r[0], r[1])[0]), round(r[2] * D, 1)]
        dr = {}
        for name, e in P["drones"].items():
            o = copy.deepcopy(e)
            if name == "sweep":
                o["centre"] = abs3(e["centre"]); o["amp"] = [d(a) for a in e["amp"]]
                if self.bridge is None:
                    for k in ("bridge_cross_s", "approach_s", "cross_m", "deck_z_m"):
                        o.pop(k, None)
                dr[name] = o
                continue
            o["pts"] = [[p[0], p[1], p[2], d(p[3])] for p in e["pts"]]
            for k in ("start", "end", "search_target_start"):
                if k in e:
                    o[k] = abs3(e[k])
            if e.get("search_target_bridge") == "bridge":
                if self.bridge is not None:
                    o["search_target_bridge"] = [round(float(self.bridge[0]), 1), round(float(self.bridge[1]), 1), 8.0]
                else:
                    o.pop("search_target_bridge"); o.pop("bridge_sweep_s", None)
            dr[name] = o
        self.set("drones", dr)
        dp = {}
        for name, e in P["dieselpunk_paths"].items():
            o = copy.deepcopy(e)
            if "pts" in e:
                o["pts"] = [[p[0], p[1], p[2], d(p[3])] for p in e["pts"]]
            if "centre" in e:
                o["centre"] = [e["centre"][0], e["centre"][1], d(e["centre"][2])]
                o["drift"] = [e["drift"][0], e["drift"][1], d(e["drift"][2])]
                s = o.get("searchlights")
                if s:
                    for t in s.get("targets", []):
                        t["centre"] = abs3(t["centre"]); t["amp"] = [d(a) for a in t["amp"]]
                    if s.get("range_m") is not None:
                        s["range_m"] = d(s["range_m"])
                    else:
                        s.pop("range_m", None)
            dp[name] = o
        self.set("dieselpunk.paths", dp)
        hp = P["hero_pass"]["path"]
        self.set("hero_pass.path", {"t0": hp["t0"], "a": [hp["a"][0], hp["a"][1], d(hp["a"][2])],
                                    "t1": hp["t1"], "b": [hp["b"][0], hp["b"][1], d(hp["b"][2])]})
        if P["hero_pass"].get("bay_s"):
            self.set("hero_pass.bay_s", P["hero_pass"]["bay_s"])
        self.set("horizon", {"fresh_t0_s": P["horizon"]["fresh_t0_s"], "old": [{"name": f"old_{i + 1}", **o} for i, o in enumerate(copy.deepcopy(P["horizon"]["old"]))],
                             "fresh": copy.deepcopy(P["horizon"]["fresh"])})
        names = ["A", "B", "C"]
        strikes = []
        for i, s in enumerate(P["weather"]["strikes"]):
            o = {k: v for k, v in s.items() if k not in ("dist", "lateral")}
            o["name"] = names[i % 3] + ("" if i < 3 else str(i))
            o["dist_m"], o["lateral_m"] = d(s["dist"]), d(s["lateral"])
            strikes.append(o)
        self.set("weather.lightning", {"strikes": strikes})
        wl = P["weather"]
        lf = {"drops": copy.deepcopy(wl["drops"])}
        st = self.pos.get("statue")
        if st:
            lf["close"] = {"centre": [round(st[0], 1), round(st[1], 1)], **{k: round(v * (self.k if k.endswith("_m") else 1), 1)
                                                                          for k, v in wl["close"].items()}}
            self.set("weather.rain_splash_centre", [round(st[0], 1), round(st[1], 1)])
            if wl.get("rain_splash_spread_m"):
                self.set("weather.rain_splash_spread_m", round(wl["rain_splash_spread_m"] * self.k, 1))
        else:
            self.skip("weather.leaflets.close", "no statue position to centre the close leaflets on")
            self.skip("weather.rain_splash_centre", "no statue position to centre the splashes on")
        if self.arena and wl.get("landed"):
            ld = wl["landed"]
            heading = math.degrees(math.atan2(self.arena["u"][1], self.arena["u"][0])) % 360.0
            lf["landed"] = {"origin": [round(float(g.tgt[0]), 1), round(float(g.tgt[1]), 1)],
                            "axis_back_deg": round(heading, 1),
                            **{k: ([round(x * self.k, 1) for x in v] if k.endswith("_m") and isinstance(v, list)
                                   else round(v * self.k, 1) if k.endswith("_m") else v) for k, v in ld.items()}}
        else:
            self.skip("weather.leaflets.landed", "no arena axis to lay the landed leaflets along")
        self.set("weather.leaflets", lf)

    def exclusion_zones(self):
        cp = self.P["crowds"]
        zones = []
        if "statue" in self.pos:
            zones.append([*(round(v, 1) for v in self.pos["statue"]), round(cp["statue_zone_m"] * self.k, 1)])
        for f in self.pos.get("fires", []):
            zones.append([round(f[0], 1), round(f[1], 1), round(f[2], 1)])
        exy = self._event_xy(self._explosion())
        if exy is not None:
            zones.append([*exy, 48.0 * self.k])
        for key in ("truck", "police"):
            if key in self.pos:
                zones.append([*(round(v, 1) for v in self.pos[key]), cp["prop_zone_m"]])
        for p in self.pos.get("barricades", []):
            zones.append([*(round(v, 1) for v in p), cp["prop_zone_m"]])
        if zones:
            self.set("crowds.exclusion_zones", zones)
            if "statue" in self.pos:
                self.set("crowds.statue_centre", [round(v, 1) for v in self.pos["statue"]])
                self.set("crowds.statue_ring_agents", cp["statue_ring"].get("statue_ring_agents", 110))
                self.set("crowds.statue_ring_r0_m", round(cp["statue_ring"]["statue_ring_r0_m"] * self.k, 1))
                self.set("crowds.statue_ring_r1_m", round(cp["statue_ring"]["statue_ring_r1_m"] * self.k, 1))

    # --- visibility at the event time ----------------------------------------------------------------------------
    def _set_event_at(self, eid, at):
        tl = copy.deepcopy(self.patch.get("timeline") or self.cfg["timeline"])
        next(e for e in tl if e["id"] == eid)["at"] = at
        self.set("timeline", tl)

    def _event_xy(self, ev):
        """World xy of the explosion (its ``at`` is always a fixed point: the timeline schema takes no request)."""
        at = (ev or {}).get("at") or {}
        if "xy" in at:
            return tuple(at["xy"])
        return None

    def _explosion(self):
        return next((e for e in self.cfg.get("timeline", []) if e.get("type") == "explosion"), None)

    def explosion_in_view(self):
        """The explosion is the beat the viewer has to see: at its own ``t_s`` its ground point must be in frame, off the
        statement block and not behind a building. When its ``at`` is a fixed xy that fails, propose another: the
        nearest such ground point to the hero (a timeline merge patch; fires anchored to the event follow it)."""
        ev = self._explosion()
        if ev is None or not isinstance(ev.get("t_s"), (int, float)):
            return
        xy = self._event_xy(ev)
        if xy is None:
            return
        g, t = self.g, float(ev["t_s"])
        v = g.visibility(xy, t)
        if v["visible"] and not v["on_text"]:
            return
        why = ("out of frame" if not v["in_frame"] else "behind a building" if v["occluded"] else "under the statement block")
        if "xy" in (ev.get("at") or {}):                          # a fixed point that fails: ask the solver first
            got = self.place_request(self.blast_request(t, g.tgt), "fires.explosion")
            if got is not None:
                _, new_xy, _ = got
                self._set_event_at(ev["id"], {"xy": list(new_xy)})
                self.cfg = {**self.cfg, "timeline": self.patch["timeline"]}
                self.checks = [c for c in self.checks if c["name"] != "fires.explosion"]
                self.check("fires.explosion", new_xy)
                self.notes.append(f"the explosion at t={t:g} s was {why} at {list(map(float, xy))}: solved with the "
                                  f"placement solver (column seen over the roofs): {list(new_xy)}")
                return
        zones = [(f[0], f[1], f[2] * 1.2) for f in self.pos.get("fires", [])] + self.zone_list()
        hit = g.pick_visible_at(t, g.tgt, avoid=zones)
        if hit is None:
            self.notes.append(f"the explosion at t={t:g} s is {why} and no in-frame ground point fits: left where it is")
            return
        new = [round(c, 1) for c in hit["xy"]]
        tl = copy.deepcopy(self.cfg["timeline"])
        next(e for e in tl if e["id"] == ev["id"])["at"] = {"xy": new}
        self.set("timeline", tl)
        self.cfg = {**self.cfg, "timeline": tl}
        self.checks = [c for c in self.checks if c["name"] != "fires.explosion"]
        self.check("fires.explosion", new)
        self.notes.append(f"the explosion at t={t:g} s was {why} at {list(map(float, xy))}: moved to {new}, "
                          f"the nearest in-frame ground point to the hero")

    def key_times(self):
        ks = [float(k["t_s"]) for k in self.cfg.get("keys") or [] if isinstance(k.get("t_s"), (int, float))]
        return ks or [round(LOOP_S * f, 2) for f in (0.2, 0.5, 0.8)]

    def visibility_report(self):
        """Per layer: is each placed element visible (in frame and not hidden behind a building) at each key time, and the
        explosion-anchored ones at their event time. A layer never visible at a key time gets a note."""
        g, times = self.g, self.key_times()
        ev = self._explosion()
        items: list[tuple[str, str, tuple]] = []
        for i, f in enumerate(self.pos.get("fires", [])):
            items.append(("fires", f"fires.large[{i}]", f[:2]))
        if ev is not None and self._event_xy(ev) is not None:
            items.append(("fires", "fires.explosion", self._event_xy(ev)))
        for key in ("statue", "truck", "police"):
            if key in self.pos:
                items.append(("press", f"press.{key}", tuple(self.pos[key][:2])))
        for i, b in enumerate(self.pos.get("barricades", [])):
            items.append(("press", f"press.barricade[{i}]", tuple(b[:2])))
        rows: dict[str, dict] = {}
        for layer, name, xy in items:
            lift = (SEE_BLAST_M if name == "fires.explosion" else SEE_FIRE_M) if layer == "fires" else 8.0   # as requested
            row = {f"{t:g}s": g.visibility(xy, t, above_m=lift) for t in times}
            if name == "fires.explosion" and isinstance(ev.get("t_s"), (int, float)):
                row["at_event"] = g.visibility(xy, float(ev["t_s"]), above_m=lift)
            rows[name] = {"layer": layer, "times": row}
        layers: dict[str, dict] = {}
        for name, r in rows.items():
            slot = layers.setdefault(r["layer"], {"elements": 0, "visible_at": {f"{t:g}s": 0 for t in times}})
            slot["elements"] += 1
            for t in times:
                slot["visible_at"][f"{t:g}s"] += int(r["times"][f"{t:g}s"]["visible"])
        for layer, slot in layers.items():
            if slot["elements"] and not any(slot["visible_at"].values()):
                self.notes.append(f"{layer}: no element is visible (in frame, not behind a building) at any key time "
                                  f"({', '.join(f'{t:g}s' for t in times)})")
        return {"key_times_s": times, "layers": layers, "elements": rows}

    def run(self):
        self.crowds_arena()
        self.press()
        self.bridge_rule()
        armour = self.armour(())
        convoy = self.convoy({armour} if armour else ())
        self.marches({k for k in (armour, convoy) if k})
        self.fires()
        self.explosion_in_view()
        self.rave()                                           # after the fires: it keeps away from them
        self.camera_blocks()
        self.exclusion_zones()
        vis = self.visibility_report()
        return self.patch, {"skipped": self.skipped, "checks": self.checks, "notes": self.notes, "visibility": vis,
                            "arena": self.arena_kind, "scale": {"arena": round(self.k, 3), "camera_landmark": round(self.q, 3)}}


def plan_layout(cfg: dict, feats: dict, props: dict | None = None, geometry: "Geometry | None" = None,
                ban: dict | None = None, solver=None):
    """(merge patch, report) for a resolved scene without layer blocks (see :func:`load_scene`). ``solver`` replaces
    the engine's placement solver (tests): ``(cfg, request, feats) -> ((x, y), ranked)``."""
    return Layout(cfg, feats, props, geometry, ban, solver=solver).run()


def layout_scene(slug: str, props: dict | None = None):
    """Plan the layout of the scene folder ``slug`` from its scene.json and OSM extract."""
    from src.core.scene import paths, set_scene
    set_scene(slug)
    p = paths(slug)
    raw = json.loads(p.scene_json.read_text())
    feats = json.loads(p.features.read_text())
    return plan_layout(load_scene(raw), feats, props)


# ----------------------------------------------------------------------------- refinement (``cli layout --refine``)
REFINE_ROUNDS = 3              # at most this many fix rounds
REFINE_SECONDS = 600.0         # wall-clock budget of the whole refinement (layout + evaluation + re-layout)
REFINE_FRAMES = 24             # frames of the optional blocking render (BLOQUE_FINAL: up to 30 in coordination)
MAX_REFINE_FRAMES = 30
SPRITE_FRAC = 0.5              # share of the footprint radius that counts as covering (ground footprints are seen flat)
FOCUS_HALF_W = 0.25            # half-width of the focus region as a fraction of the landmark's projected height
BAN_FACTOR = 3.0               # a banned zone is this many element radii (at least BAN_MIN_M) around the offender
BAN_MIN_M = 20.0
# point elements the refinement can move: the layer (a top-level block) each check name belongs to
REFINE_LAYERS = {"press": "press", "fires": "fires"}
TOLERATED_ON_TEXT = ("fires", "press.barricade")   # the layout lets these sit under the type on purpose: medium, not high


def layer_of(name: str) -> str | None:
    head = name.split(".", 1)[0].split("[", 1)[0]
    return REFINE_LAYERS.get(head)


def _text_window(cfg: dict) -> tuple[float, float] | None:
    t = cfg.get("text") or {}
    starts = [v["in_s"] for k, v in t.items() if k.startswith("line") and isinstance(v, dict) and "in_s" in v]
    return (min(starts), float(t.get("out_s", LOOP_S))) if starts else None


def detect_covering(g: "Geometry", cfg: dict, checks: list[dict], times=None, frames_total: int = 450) -> list[dict]:
    """Findings (``component`` "layers") for the placed point elements that sit between the camera and the hero
    landmark, or on the statement block while it is visible, at any of ``times`` (loop fractions; default every 0.5 s).

    Geometry only: each element is projected with the film camera (a disc of its footprint radius), the landmark is
    its vertical line (base to tip, from :func:`src.agent.suggest.landmark_roi`) widened by ``FOCUS_HALF_W``."""
    from src.agent import suggest
    times = list(TIMES if times is None else times)
    roi = suggest.landmark_roi(cfg)
    lm = suggest._line_points(roi) if roi else None
    band = g.text_band
    win = _text_window(cfg)
    k = 2.0 * math.tan(math.radians(g.vfov) / 2.0)
    ar = g.H / g.W
    hits: dict[tuple[str, str], list[float]] = {}
    for c in checks:
        if layer_of(c["name"]) is None:
            continue
        P = np.c_[[c["xy"][0]], [c["xy"][1]], g.ground(np.array([c["xy"][0]]), np.array([c["xy"][1]])) + 1.5]
        rad = float(c.get("radius_m", DEFAULT_ELEMENT_M))
        for t in times:
            ex, ey, ew = (a[0] for a in _project(g.cfg, float(t), P))
            if ew <= 0:
                continue
            half = SPRITE_FRAC * rad / (ew * k)                     # footprint radius as seen (flattened), screen heights
            if lm is not None:
                lx, ly, lw = _project(g.cfg, float(t), lm)
                if (lw > 0).all():
                    top, base = float(ly.min()), float(ly.max())
                    cx, hw = float(lx.mean()), FOCUS_HALF_W * (base - top) * ar
                    if ew < float(lw.max()) and abs(ex - cx) < hw + half * ar and ey + half > top and ey - half < base:
                        hits.setdefault((c["name"], "focus_covered"), []).append(float(t))
            if band and win and win[0] <= t * LOOP_S <= win[1] and band[0] < ey < band[1]:   # the point, as the layout judges it
                hits.setdefault((c["name"], "text_covered"), []).append(float(t))
    out = []
    for (name, metric), ts in sorted(hits.items()):
        a, b = int(round(min(ts) * frames_total)), int(round(max(ts) * frames_total))
        tolerated = metric == "text_covered" and name.startswith(TOLERATED_ON_TEXT)
        what = "the hero landmark" if metric == "focus_covered" else "the statement block"
        out.append({"time_range_s": [round(min(ts) * LOOP_S, 3), round(max(ts) * LOOP_S, 3)], "component": "layers",
                    "finding": f"{name} sits over {what} ({len(ts)} of {len(times)} samples)",
                    "severity": "media" if tolerated else "alta",
                    "evidence": {"metric": metric, "frames": [a, b], "element": name, "layer": layer_of(name)},
                    "requires": ["render", "post", "encode"], "source": "layout", "suggestion": None,
                    "suggestion_note": f"`cli layout --refine` moves or drops {name}"})
    return out


def _merge_layers(old: dict, new: dict, layers) -> dict:
    """``old`` with the top-level blocks of ``layers`` taken from ``new`` (dropped when ``new`` has none). Moving
    the statue/props/fires also refreshes the crowds' exclusion zones, which are derived from them."""
    out = copy.deepcopy(old)
    for layer in layers:
        if layer in new:
            out[layer] = copy.deepcopy(new[layer])
        else:
            out.pop(layer, None)
        if layer == "fires" and "timeline" in new:
            out["timeline"] = copy.deepcopy(new["timeline"])
    if layers and "crowds" in out:
        derived = ("exclusion_zones", "statue_centre", "statue_ring_agents", "statue_ring_r0_m", "statue_ring_r1_m")
        for key in derived:
            if key in (new.get("crowds") or {}):
                out["crowds"][key] = copy.deepcopy(new["crowds"][key])
            else:
                out["crowds"].pop(key, None)
    return out


def refine_layout(cfg: dict, feats: dict, props: dict | None = None, *, evaluate_fn=None, max_rounds: int = REFINE_ROUNDS,
                  max_seconds: float = REFINE_SECONDS, clock=None, frames_total: int | None = None):
    """Lay out, then up to ``max_rounds`` rounds of: evaluate -> find the point elements that cover the focus or the
    text -> re-run the layout for ONLY those layers with the offending spots banned -> stop when no high finding
    is left, nothing can be attributed, or the budget (rounds, ``max_seconds``) is spent. Returns (patch, report);
    ``report["refine"]`` has the rounds, the banned zones, the stop reason and the budget.

    ``evaluate_fn(patch, round) -> list of findings`` (optional) is the injectable image step (a blocking render and
    ``evaluate``; see :func:`blocking_evaluator`). Its findings are reported; when one of them says the focus is
    occluded or the text covered, it makes the geometric detector run on those frames only. Without it the geometric
    detector (:func:`detect_covering`) is the evaluation, so tests and dry runs need no GPU.
    """
    import time
    clock = clock or time.monotonic
    t0 = clock()
    first = Layout(cfg, feats, props)
    patch, report = first.run()
    g = first.g
    frames_total = int(frames_total or cfg["output"]["frames"])
    ban: dict[str, list] = {}
    rounds: list[dict] = []
    stop = "max_rounds"
    clean = False

    def probe(rnd: int):
        extra = []
        if evaluate_fn is not None:
            extra = list(evaluate_fn(patch, rnd) or [])
        occ = [f for f in extra if f.get("evidence", {}).get("metric") in ("focus_visible", "text_covered", "key_text_overlap")]
        times = None
        if occ:
            times = sorted({(i / frames_total) for f in occ for i in range(f["evidence"]["frames"][0], f["evidence"]["frames"][1] + 1)})
        geo = detect_covering(g, cfg, report["checks"], times, frames_total)
        return geo, extra, bool(occ and not geo)

    for rnd in range(1, max_rounds + 2):
        if rnd > 1 and clock() - t0 >= max_seconds:
            stop = "max_seconds"
            break
        geo, extra, unexplained = probe(rnd)
        high = [f for f in geo if f["severity"] == "alta"]
        rec = {"round": rnd, "seconds": round(clock() - t0, 2),
               "findings": [{"severity": f["severity"], "metric": f["evidence"]["metric"], "element": f["evidence"]["element"],
                             "finding": f["finding"]} for f in geo],
               "image_findings": len(extra), "unexplained_by_layers": unexplained}
        rounds.append(rec)
        if not high:
            stop, clean = "clean", True
            break
        if rnd > max_rounds:
            stop = "max_rounds"
            break
        layers = sorted({f["evidence"]["layer"] for f in high})
        for f in high:
            c = next(c for c in report["checks"] if c["name"] == f["evidence"]["element"])
            r = max(BAN_MIN_M, BAN_FACTOR * float(c.get("radius_m", DEFAULT_ELEMENT_M)))
            ban.setdefault(f["evidence"]["layer"], []).append((c["xy"][0], c["xy"][1], r))
        new_patch, new_report = Layout(cfg, feats, props, geometry=g, ban=ban).run()
        patch = _merge_layers(patch, new_patch, layers)
        keep = lambda name: layer_of(name) not in layers
        report = {**report,
                  "checks": [c for c in report["checks"] if keep(c["name"])] + [c for c in new_report["checks"] if not keep(c["name"])],
                  "skipped": [s for s in report["skipped"] if keep(s["layer"])] + [s for s in new_report["skipped"] if not keep(s["layer"])],
                  "notes": report["notes"] + [n for n in new_report["notes"] if n not in report["notes"]]}
        report["visibility"] = new_report["visibility"]
        rec["moved"] = layers
        rec["ban"] = {k: [[round(a, 1) for a in z] for z in v] for k, v in ban.items()}
    report["refine"] = {"rounds": rounds, "stop": stop, "clean": clean, "seconds": round(clock() - t0, 2),
                        "budget": {"max_rounds": max_rounds, "max_seconds": max_seconds}}
    return patch, report


def refine_scene(slug: str, props: dict | None = None, *, evaluate_fn=None, **budget):
    """:func:`refine_layout` for the scene folder ``slug``."""
    from src.core.scene import paths, set_scene
    set_scene(slug)
    p = paths(slug)
    raw = json.loads(p.scene_json.read_text())
    feats = json.loads(p.features.read_text())
    return refine_layout(load_scene(raw), feats, props, evaluate_fn=evaluate_fn, **budget)


# ----------------------------------------------------------------------------- the real (GPU) image step
def gpu_is_free(max_util: int = 30, max_mem_mib: int = 3000) -> bool:
    """True when nvidia-smi shows the GPU idle enough to render a few frames (other agents may be using it)."""
    import subprocess
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, check=True).stdout
        return all(int(a) <= max_util and int(b) <= max_mem_mib for a, b in (l.split(",") for l in out.strip().splitlines()))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def blocking_evaluator(raw: dict, frames: int = REFINE_FRAMES, free_fn=gpu_is_free):
    """The default ``evaluate_fn``: clay viewport frames (270x480, ``frames`` of them, at most 30, evenly spread over
    the loop) with the patch applied in memory, then ``evaluate_sequence`` with the statement masks. Returns [] (with
    no render) when the GPU is busy. Time metrics are judged on the sampled frames, so only the layout-related
    findings (focus, text, keys) should be read from it."""
    frames = int(min(max(frames, 2), MAX_REFINE_FRAMES))

    def run(patch: dict, rnd: int):
        if not free_fn():
            return []
        import tempfile
        import cv2
        from src.agent.evaluate import _text_masks, evaluate_sequence
        from src.agent.patch import merge_patch
        from src.core.common import _lines_from_translations
        from src.core.scene import paths
        from src.pipeline.preview import PB_H, PB_W
        from src.render_frame import FrameContext
        from src.scene.resolve import resolve
        cfg = resolve(merge_patch(merge_owned_free(raw), patch))
        _lines_from_translations(cfg, paths().scene_json.with_name("translations.json"))
        n_total, fps = int(cfg["output"]["frames"]), float(cfg["output"]["fps"])
        picks = [int(i) for i in np.linspace(0, n_total - 1, frames)]
        ctx = FrameContext(cfg, stage="viewport")
        with tempfile.TemporaryDirectory(prefix="pac-refine-") as d:
            for j, f in enumerate(picks):
                img = cv2.resize(ctx.render_viewport(f), (PB_W, PB_H), interpolation=cv2.INTER_AREA)
                cv2.imwrite(f"{d}/f{j:04d}.png", np.ascontiguousarray(img[:, :, ::-1]))
            text = _text_masks(cfg, n_total, fps)
            res = evaluate_sequence(d, fps=fps * frames / n_total, text=[text[f] for f in picks], complete=False)
        out = []
        for f in res["findings"]:
            a, b = f["evidence"]["frames"]
            f = {**f, "evidence": {**f["evidence"], "frames": [picks[a], picks[min(b, len(picks) - 1)]]}}
            out.append(f)
        return out

    return run
