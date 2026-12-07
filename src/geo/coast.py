"""Sea polygons from OSM ``natural=coastline`` ways (pure Python, no engine imports).

Coordinates are the local frame of the scene: x east, y north, metres. OSM convention: the sea is on the RIGHT of
the way direction (land on the left). Coastline ways are joined end to start, clipped to the bbox and closed
against the bbox border walking clockwise (y up) from each exit to the next entry, which keeps the water on the
right of every coast piece.

Limitations: a coastline chain that starts or ends *inside* the bbox (truncated data) is ignored; closed island
rings are not subtracted from the sea (the engine's water mask has no holes), and a closed ring that is
water-inside (clockwise) is returned as a sea polygon.

    rings = sea_polygons(ways, (xmin, ymin, xmax, ymax), sea_point=(x, y))
    feats = as_water_features(rings)
"""
from __future__ import annotations

import math
import warnings

_KEY_DIGITS = 3  # endpoints closer than ~1 mm are the same node


class CoastDirectionError(ValueError):
    """The coastline ways run against the OSM convention (or disagree with each other)."""


def _way_coords(w):
    return [(float(p[0]), float(p[1])) for p in (w["coords"] if isinstance(w, dict) else w)]


def _key(p):
    return (round(p[0], _KEY_DIGITS), round(p[1], _KEY_DIGITS))


def join_ways(ways) -> list[list[tuple]]:
    """Join ways end to start. Returns chains (closed ones have first == last). Mixed-direction ways stay apart."""
    lines = [c for c in (_way_coords(w) for w in ways) if len(c) >= 2]
    by_start: dict = {}
    for i, c in enumerate(lines):
        by_start.setdefault(_key(c[0]), []).append(i)
    ends = {_key(c[-1]) for c in lines}
    used = [False] * len(lines)
    chains = []

    def extend(chain):
        while _key(chain[-1]) != _key(chain[0]) or len(chain) < 3:
            nxt = [j for j in by_start.get(_key(chain[-1]), []) if not used[j]]
            if not nxt:
                break
            used[nxt[0]] = True
            chain.extend(lines[nxt[0]][1:])
        return chain

    # start from lines whose start is not the end of another line (true chain heads), then leftovers (rings)
    for i, c in enumerate(lines):
        if not used[i] and _key(c[0]) not in ends:
            used[i] = True
            chains.append(extend(list(c)))
    for i, c in enumerate(lines):
        if not used[i]:
            used[i] = True
            chains.append(extend(list(c)))
    return chains


def _clip_segment(a, b, box):
    """Liang-Barsky. Returns (t0, t1) of the part of a->b inside the box, or None."""
    xmin, ymin, xmax, ymax = box
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - xmin), (dx, xmax - a[0]), (-dy, a[1] - ymin), (dy, ymax - a[1])):
        if p == 0:
            if q < 0:
                return None
        else:
            t = q / p
            if p < 0:
                if t > t1:
                    return None
                t0 = max(t0, t)
            else:
                if t < t0:
                    return None
                t1 = min(t1, t)
    return (t0, t1) if t0 < t1 else None


def _snap(p, box, tol=1e-9):
    x, y = p
    xmin, ymin, xmax, ymax = box
    if abs(x - xmin) < tol: x = xmin
    if abs(x - xmax) < tol: x = xmax
    if abs(y - ymin) < tol: y = ymin
    if abs(y - ymax) < tol: y = ymax
    return (x, y)


def _clip_chain(chain, box):
    """Pieces of a chain inside the box: list of (points, enters_from_border, exits_to_border)."""
    closed = _key(chain[0]) == _key(chain[-1]) and len(chain) >= 4
    xmin, ymin, xmax, ymax = box
    inside = lambda p: xmin <= p[0] <= xmax and ymin <= p[1] <= ymax
    if closed:
        pts = chain[:-1]
        k = next((i for i, p in enumerate(pts) if not inside(p)), None)
        if k is None:
            return [(list(chain), False, False)]  # ring entirely inside
        chain = pts[k:] + pts[:k] + [pts[k]]
    pieces, cur, start_border = [], None, False
    for a, b in zip(chain, chain[1:]):
        c = _clip_segment(a, b, box)
        if c is None:
            if cur is not None:  # cannot happen mid-run, defensive
                pieces.append((cur, start_border, False)); cur = None
            continue
        t0, t1 = c
        pa = _snap((a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0), box)
        pb = _snap((a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1), box)
        if cur is None:
            cur, start_border = [pa], t0 > 0 or not inside(a)
        cur.append(pb)
        if t1 < 1:  # leaves the box
            pieces.append((cur, start_border, True)); cur = None
    if cur is not None:
        pieces.append((cur, start_border, False))
    return pieces


def _perimeter_pos(p, box):
    """Clockwise (y up) position along the border, from (xmin, ymin) up the west side."""
    xmin, ymin, xmax, ymax = box
    w, h = xmax - xmin, ymax - ymin
    x, y = p
    if x == xmin: return y - ymin
    if y == ymax: return h + (x - xmin)
    if x == xmax: return h + w + (ymax - y)
    if y == ymin: return 2 * h + w + (xmax - x)
    raise ValueError(f"point {p} is not on the bbox border")


def _corners(box):
    xmin, ymin, xmax, ymax = box
    w, h = xmax - xmin, ymax - ymin
    return [(0.0, (xmin, ymin)), (h, (xmin, ymax)), (h + w, (xmax, ymax)), (2 * h + w, (xmax, ymin))]


def _signed_area(ring):
    return 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))


def _in_ring(pt, ring):
    x, y = pt
    n, c = len(ring), False
    for i in range(n):
        (x1, y1), (x2, y2) = ring[i], ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def _collect(ways, box):
    """-> (border_pieces, inside_rings, mixed). Border pieces run border to border."""
    mixed = _mixed_direction(ways)
    border, rings = [], []
    for chain in join_ways(ways):
        for pts, enters, exits in _clip_chain(chain, box):
            if enters and exits and len(pts) >= 2:
                border.append(pts)
            elif not enters and not exits and len(pts) >= 4 and _key(pts[0]) == _key(pts[-1]):
                rings.append(pts)
    return border, rings, mixed


def _mixed_direction(ways) -> bool:
    """Two ways sharing an endpoint both starting (or both ending) there cannot follow one coast direction."""
    starts, ends = {}, {}
    for c in (_way_coords(w) for w in ways):
        if len(c) < 2 or _key(c[0]) == _key(c[-1]):
            continue
        starts[_key(c[0])] = starts.get(_key(c[0]), 0) + 1
        ends[_key(c[-1])] = ends.get(_key(c[-1]), 0) + 1
    return any(v > 1 for v in starts.values()) or any(v > 1 for v in ends.values())


def _crossings_alternate(border, box) -> bool:
    ev = sorted([(_perimeter_pos(p[0], box), "in") for p in border] + [(_perimeter_pos(p[-1], box), "out") for p in border])
    kinds = [k for _, k in ev]
    return all(kinds[i] != kinds[(i + 1) % len(kinds)] for i in range(len(kinds))) if kinds else True


def _close(border, box):
    """Assemble sea rings from border-to-border pieces, walking the border clockwise from each exit."""
    total = 2 * (box[2] - box[0]) + 2 * (box[3] - box[1])
    entries = sorted((_perimeter_pos(p[0], box), i) for i, p in enumerate(border))
    corners = _corners(box)
    seen, rings = set(), []
    for i0 in range(len(border)):
        if i0 in seen:
            continue
        ring, i = [], i0
        while i not in seen:
            seen.add(i)
            ring.extend(border[i])
            s = _perimeter_pos(border[i][-1], box)
            # next entry clockwise after s (cyclic); an entry at exactly s (touching) is taken first
            cand = [(((e - s) % total), j) for e, j in entries]
            d, j = min(cand)
            e = (s + d) % total
            for cs, cp in sorted(corners, key=lambda c: (c[0] - s) % total):
                if 0 < (cs - s) % total < d:
                    ring.append(cp)
            i = j
        if _key(ring[0]) != _key(ring[-1]):
            ring.append(ring[0])
        rings.append(ring)
    return rings


def _sea_rings(ways, box, reverse=False):
    if reverse:
        ways = [_way_coords(w)[::-1] for w in ways]
    border, inner, mixed = _collect(ways, box)
    rings = _close(border, box) if border else []
    # clockwise inner rings enclose water (y up); counter-clockwise ones are islands and are ignored
    rings += [r for r in inner if _signed_area(r[:-1]) < 0]
    return rings, border, mixed


def _norm_box(bbox):
    xmin, ymin, xmax, ymax = (float(v) for v in bbox)
    if not (xmax > xmin and ymax > ymin):
        raise ValueError("bbox_local must be (xmin, ymin, xmax, ymax) with positive extent")
    return (xmin, ymin, xmax, ymax)


def _seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _coast_distance(pt, border, inner) -> float:
    """Distance from ``pt`` to the nearest coast line piece inside the box (inf when there is none)."""
    best = math.inf
    for line in list(border) + list(inner):
        for a, b in zip(line, line[1:]):
            best = min(best, _seg_dist(pt, a, b))
    return best


def _default_margin(box) -> float:
    # a hint closer to the coast than this cannot tell the sense: harbours, piers and imprecise hints put a
    # perfectly good water point on the wrong side of a coast line that is only a few metres away
    return min(250.0, 0.02 * min(box[2] - box[0], box[3] - box[1]))


def check_direction(coastline_ways, bbox_local, *, sea_point=None, land_point=None, hint_margin_m=None) -> str:
    """'ok', 'reversed', 'mixed' or 'unknown'.

    'mixed': ways disagree on direction (shared endpoints start-start / end-end, or border crossings that do not
    alternate in/out). 'reversed': a known sea_point falls on land or a land_point falls in the sea under the OSM
    convention. 'unknown': consistent, but no usable hint (none given, outside the bbox, no coast line crosses
    the bbox, the hint lies inside a closed island / dock ring, or it is closer than ``hint_margin_m`` to the coast
    line, default 2 % of the box capped at 250 m): topology alone cannot tell the sense."""
    box = _norm_box(bbox_local)
    rings, border, mixed = _sea_rings(coastline_ways, box)
    if mixed or not _crossings_alternate(border, box):
        return "mixed"
    if not border:
        return "unknown"  # no coast line crosses the box: nothing to tell the sense from
    xmin, ymin, xmax, ymax = box
    margin = _default_margin(box) if hint_margin_m is None else float(hint_margin_m)
    inner = _collect(coastline_ways, box)[1]
    main = _close(border, box)
    for pt, want_sea in ((sea_point, True), (land_point, False)):
        if pt is None:
            continue
        if not (xmin <= pt[0] <= xmax and ymin <= pt[1] <= ymax):
            continue  # a hint outside the box says nothing about the rings inside it
        if any(_in_ring(pt, r[:-1]) for r in inner):
            continue  # inside a closed island / dock / basin: says nothing about the main coast
        if margin > 0 and _coast_distance(pt, border, inner) < margin:
            continue
        in_sea = any(_in_ring(pt, r[:-1]) for r in main)
        return "ok" if in_sea == want_sea else "reversed"
    return "unknown"


def _area(rings) -> float:
    return sum(abs(_signed_area([tuple(p) for p in r[:-1]])) for r in rings)


def sea_polygons(coastline_ways, bbox_local, *, sea_point=None, land_point=None, on_reversed="flip",
                 land_points=None, land_fraction_max=0.05, max_sea_fraction=0.9, hint_margin_m=None) -> list:
    """Sea rings (closed lists of [x, y], first == last) inside ``bbox_local = (xmin, ymin, xmax, ymax)``.

    ``coastline_ways``: ways (dicts with ``coords`` or plain coordinate lists) in OSM direction, local metres.
    Direction check: ways that disagree with each other raise ``CoastDirectionError``. A uniformly reversed coast
    can only be detected with a hint: ``sea_point`` (a known water location) or ``land_point``. When the hint
    contradicts the result, ``on_reversed`` decides: "flip" (reverse the lines, warn), "raise" or "ignore".
    Without hints the OSM convention is trusted.

    A hint is only evidence, so a flip is refused (warning, OSM convention kept) when the flipped sea is
    implausible: it covers more than ``max_sea_fraction`` of the box, it holds more than ``land_fraction_max`` of
    the optional ``land_points`` (known dry places, e.g. building centroids), or the hint is closer than
    ``hint_margin_m`` to the coast (see ``check_direction``). ``max_sea_fraction`` also guards the final result: a
    sea covering more of the box is dropped (warning, ``[]``) instead of flooding the scene. ``None`` disables."""
    if on_reversed not in ("flip", "raise", "ignore"):
        raise ValueError("on_reversed must be flip, raise or ignore")
    box = _norm_box(bbox_local)
    box_area = (box[2] - box[0]) * (box[3] - box[1])
    state = check_direction(coastline_ways, box, sea_point=sea_point, land_point=land_point,
                            hint_margin_m=hint_margin_m)
    if state == "mixed":
        raise CoastDirectionError("coastline ways disagree on direction; fix the data or reverse some ways")

    def plausible(rings):
        if max_sea_fraction is not None and _area(rings) > max_sea_fraction * box_area:
            return "covers %.0f%% of the box" % (100 * _area(rings) / box_area)
        if land_points:
            inside = sum(any(_in_ring((float(q[0]), float(q[1])), r[:-1]) for r in rings) for q in land_points)
            if inside > land_fraction_max * len(land_points):
                return "holds %.0f%% of the known land points" % (100 * inside / len(land_points))
        return None

    rings = _sea_rings(coastline_ways, box)[0]
    if state == "reversed" and on_reversed != "ignore":
        flipped = _sea_rings(coastline_ways, box, reverse=True)[0]
        why = plausible(flipped)
        if why:
            warnings.warn(f"coastline direction hint contradicts the OSM convention, but flipping would give an "
                          f"implausible sea ({why}); keeping the OSM convention", stacklevel=2)
        elif on_reversed == "raise":
            raise CoastDirectionError("coastline runs against the OSM convention (sea on the left)")
        else:
            warnings.warn("coastline direction reversed; flipping it", stacklevel=2)
            rings = flipped
    why = plausible(rings)
    if why:
        warnings.warn(f"sea dropped: it {why}; check the coastline data and the sea hint", stacklevel=2)
        return []
    return [[[x, y] for x, y in r] for r in rings]


def as_water_features(rings, *, first_id: int = -1) -> list:
    """Rings -> features in the ``features_local.json`` ``land`` format (negative synthetic ids)."""
    return [{"id": first_id - i, "type": "way", "tags": {"natural": "water", "source": "coastline"},
             "coords": [list(map(float, p)) for p in r]} for i, r in enumerate(rings)]
