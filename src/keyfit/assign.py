"""K1, second part: assign every blob of a key to a library element and to a blocking-proxy class.

Input: the blobs of ``decompose(mask, split=True)`` and what the scene already has (its hero landmark and the brief).
Output: one :class:`Assignment` per *group* of blobs, with the element it stands for, the class it will be drawn with in
the clay (``src/pipeline/proxies.py``), and the classes that count when the key is scored.

Rules (data from ``footprints.py``; no place is named here):

1. **Tower groups.** The tower blobs of a split mass (``role == "tower"``) and any tall thin grounded blob are grouped
   when the horizontal gap between them is under ``TOWER_GAP_FRAC`` of the frame width: a spire cluster is ONE thing
   on the screen. Each group is a composite blob (union bounding box, summed area).
2. **Hero.** The group with the best hero fit (footprint score of the scene's hero landmark preset against the
   group's features, ``HERO_MIN``) is the hero landmark: no proxy, the real landmark draws it (class ``landmark``).
   Only one group per key is the hero. A scene without a hero landmark has no hero group.
3. **Other tower groups** and every other blob go through ``candidates_for_blob`` restricted to the families that fit
   the blob's label (``LABEL_FAMILIES``), plus a small bonus for each footprint tag the brief mentions
   (``TAG_BONUS``, at most ``TAG_BONUS_MAX``). The best candidate is the assignment; the next two are kept as
   alternatives.
4. **Class of the proxy**: a wide low mass is ``building`` when it is a city-sized mass (>= ``CITY_MASS_WIDTH`` of the
   frame width) and ``people`` / ``detail`` according to its best candidate otherwise; a sky blob is ``smoke`` when it
   is plume-shaped (aspect >= ``PLUME_ASPECT``) and ``detail`` when it is a flat solid shape (aircraft, flock); other
   blobs take the class of their element's family (people, detail, landmark; fx and event by opacity).
5. **Classes that count** when the key is scored: the class of every assignment, plus ``building`` for a grounded mass,
   plus ``vehicle`` for a flat solid sky shape. Sky, ground and water never count.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .decompose import Blob, classify
from .footprints import _footprint, _score, candidates_for_blob, footprint_of

TOWER_GAP_FRAC = 0.06
HERO_MIN = 0.5
TAG_BONUS = 0.05
TAG_BONUS_MAX = 0.15
CITY_MASS_WIDTH = 0.6
PLUME_ASPECT = 0.5
NEAR_HORIZON = 0.1

LABEL_FAMILIES = {
    "tower_or_column": ("landmark", "detail", "event", "fx"),
    "ground_mass_group": ("landmark", "detail"),
    "mass_low_wide": ("people", "detail"),
    "band_horizon": ("people", "detail"),
    "scatter": ("people", "detail"),
    "sky_plume_or_blast": ("fx", "event", "detail"),
    "ring_or_gap": ("event", "detail"),
}
FAMILY_CLASS = {"people": "people", "detail": "detail", "landmark": "landmark"}


@dataclass
class Assignment:
    key_id: str
    blobs: list[int]                       # indices of the member blobs
    label: str
    bbox: tuple[int, int, int, int]        # x0, y0, x1, y1 in key pixels (union of the members)
    area: int
    frame: tuple[int, int]                 # H, W of the key
    anchored: bool
    element: str | None                    # library element id ("family/name/preset"), None for an unexplained blob
    family: str | None
    score: float
    cls: str                               # class the proxy is drawn with / the class that must cover the blob
    shape: str                             # proxy shape: box | cylinder | cone
    hero: bool = False
    needs_proxy: bool = True
    alternatives: list[dict] = field(default_factory=list)
    counts: tuple[str, ...] = ()           # classes this blob adds to the key's predicted silhouette
    reasons: list[str] = field(default_factory=list)

    @property
    def screen(self) -> dict:
        """Bounding box as frame fractions: u (centre x), v (bottom y), wf, hf."""
        h, w = self.frame
        x0, y0, x1, y1 = self.bbox
        return {"u": (x0 + x1) / 2 / w, "v": y1 / h, "wf": (x1 - x0) / w, "hf": (y1 - y0) / h}

    def to_dict(self) -> dict:
        return {"key": self.key_id, "blobs": self.blobs, "label": self.label, "bbox": list(self.bbox), "element": self.element,
                "family": self.family, "score": round(self.score, 3), "class": self.cls, "shape": self.shape,
                "hero": self.hero, "needs_proxy": self.needs_proxy, "anchored": self.anchored,
                "alternatives": self.alternatives, "reasons": self.reasons}


# ------------------------------------------------------------------------------------------------ features
def blob_features(bbox, area: int, frame: tuple[int, int], anchored: bool, horizon_y: float, vfov_deg: float | None,
                  opacity_hint: str | None = None) -> dict:
    """The feature dict of ``candidates_for_blob`` from a (possibly composite) blob's bounding box."""
    h, w = frame
    x0, y0, x1, y1 = bbox
    bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
    f = {"aspect": bh / bw,                                  # px height / px width
         "relative_height": bh / h, "anchored_to_ground": bool(anchored), "relative_area": area / (h * w),
         "near_horizon": abs(y1 - horizon_y) / h <= NEAR_HORIZON, "frame_hw": h / w}
    if vfov_deg:
        f["vfov_deg"] = float(vfov_deg)
    if opacity_hint:
        f["opacity_hint"] = opacity_hint
    return f


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-záéíóúñ]{3,}", (text or "").lower()))


def tag_bonus(tags, brief_words: set[str]) -> float:
    hits = sum(1 for t in tags if t.lower() in brief_words)
    return min(TAG_BONUS_MAX, TAG_BONUS * hits)


# ------------------------------------------------------------------------------------------------ grouping
def _is_tower(b: Blob) -> bool:
    if b.role == "tower":
        return True
    return b.role == "" and b.anchored_ground and classify(b)[0][0] == "tower_or_column"


def group_towers(blobs: list[Blob], gap_frac: float = TOWER_GAP_FRAC) -> list[list[Blob]]:
    """Tower blobs grouped by horizontal proximity (single linkage on the x extent), left to right."""
    towers = sorted((b for b in blobs if _is_tower(b)), key=lambda b: b.bbox[0])
    groups: list[list[Blob]] = []
    reach = -1e9
    for b in towers:
        w = b.frame[1]
        if groups and b.bbox[0] - reach <= gap_frac * w:
            groups[-1].append(b)
        else:
            groups.append([b])
        reach = max(reach, b.bbox[2]) if len(groups[-1]) > 1 else b.bbox[2]
    return groups


def _union_bbox(bs: list[Blob]) -> tuple[int, int, int, int]:
    return (min(b.bbox[0] for b in bs), min(b.bbox[1] for b in bs), max(b.bbox[2] for b in bs), max(b.bbox[3] for b in bs))


def hero_footprint(hero: dict | None):
    """Footprint of the scene's hero landmark (a ``landmarks[]`` entry), or None when the library has no such preset."""
    if not hero:
        return None
    kind, preset = hero.get("type"), hero.get("preset")
    if not kind:
        return None
    try:
        return footprint_of("landmark", str(kind), str(preset).replace(".json", "") if preset else None)
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------------ assignment
def _proxy_class(label: str, fam: str | None, opacity: str | None, bb, frame, plume: bool) -> tuple[str, str]:
    h, w = frame
    rel_w = (bb[2] - bb[0]) / w
    if label in ("mass_low_wide", "band_horizon", "ground_mass_group", "scatter"):
        if rel_w >= CITY_MASS_WIDTH:
            return "building", "box"
        return FAMILY_CLASS.get(fam or "", "building") if fam in ("people", "detail") else "building", "box"
    if label == "sky_plume_or_blast":
        return ("smoke", "cone") if plume else ("detail", "box")
    if label == "tower_or_column":
        if fam in ("fx", "event") and opacity == "smoke":
            return "smoke", "cone"
        return FAMILY_CLASS.get(fam or "", "detail") if fam != "landmark" else "landmark", "cone"
    cls = FAMILY_CLASS.get(fam or "", "smoke" if opacity == "smoke" else "detail")
    return cls, "box"


def _best_candidate(feats: dict, label: str, brief_words: set[str]) -> tuple[dict | None, list[dict]]:
    fams = LABEL_FAMILIES.get(label, ("detail",))
    rows = candidates_for_blob(feats, top=40, families=fams)
    ok = ("ground", "either") if feats.get("anchored_to_ground") else ("sky", "either")
    rows = [r for r in rows if footprint_of(r["family"], r["name"], r["preset"]).anchor in ok][:12]
    for r in rows:
        r["score"] = round(r["score"] + tag_bonus(footprint_of(r["family"], r["name"], r["preset"]).tags, brief_words), 4)
    rows.sort(key=lambda r: (-r["score"], r["family"], r["name"], r["preset"] or ""))
    return (rows[0] if rows else None), rows[1:3]


def assign_blobs(blobs: list[Blob], *, key_id: str = "k", hero: dict | None = None, brief: str = "",
                 vfov_deg: float | None = None) -> list[Assignment]:
    """One assignment per tower group and per remaining blob (see the module doc). Deterministic."""
    brief_words = _words(brief)
    hero_fp = hero_footprint(hero)
    out: list[Assignment] = []
    towers = group_towers(blobs)
    in_group = {b.index for g in towers for b in g}

    # --- tower groups: the hero first
    best_hero, best_score = None, 0.0
    group_feats = []
    for g in towers:
        bb = _union_bbox(g)
        area = sum(b.area for b in g)
        feats = blob_features(bb, area, g[0].frame, True, g[0].horizon_y, vfov_deg)
        group_feats.append((g, bb, area, feats))
        if hero_fp is not None:
            s, _, _ = _score(hero_fp, feats)
            if s * (1.0 + 0.1 * min(len(g), 5) / 5) > best_score and s >= HERO_MIN:
                best_hero, best_score = g, s * (1.0 + 0.1 * min(len(g), 5) / 5)
    for g, bb, area, feats in group_feats:
        h, w = g[0].frame
        if best_hero is g:
            s, parts, why = _score(hero_fp, feats)
            out.append(Assignment(key_id, [b.index for b in g], "tower_or_column", bb, area, (h, w), True, hero_fp.id, "landmark",
                                  s, "landmark", "cone", hero=True, needs_proxy=False, counts=("landmark",),
                                  reasons=["hero landmark footprint matches this group"] + why))
            continue
        cand, alts = _best_candidate(feats, "tower_or_column", brief_words)
        fp = footprint_of(cand["family"], cand["name"], cand["preset"]) if cand else None
        cls, shape = _proxy_class("tower_or_column", cand["family"] if cand else None, fp.opacity if fp else None, bb, (h, w), False)
        out.append(Assignment(key_id, [b.index for b in g], "tower_or_column", bb, area, (h, w), True,
                              cand["id"] if cand else None, cand["family"] if cand else None, cand["score"] if cand else 0.0,
                              cls, shape, alternatives=[_alt(a) for a in alts], counts=(cls,),
                              reasons=cand["why"] if cand else ["no candidate"]))

    # --- everything else
    for b in blobs:
        if b.index in in_group:
            continue
        label = classify(b)[0][0]
        if label == "tower_or_column":                       # a tower that is not anchored: treat as a plain blob
            label = "scatter" if b.area_frac < 0.01 else "ground_mass_group"
        plume = False
        hint = None
        if label == "sky_plume_or_blast" or (not b.anchored_ground and b.floating_sky):
            label = "sky_plume_or_blast"
            plume = b.aspect >= PLUME_ASPECT
            hint = "smoke" if plume else "solid"
        feats = blob_features(b.bbox, b.area, b.frame, b.anchored_ground, b.horizon_y, vfov_deg, hint)
        cand, alts = _best_candidate(feats, label, brief_words)
        city = label in ("mass_low_wide", "band_horizon", "ground_mass_group") and b.rel_width >= CITY_MASS_WIDTH
        if city:                                              # a city-sized mass is the city itself, not one element
            cand, alts = None, []
        fp = footprint_of(cand["family"], cand["name"], cand["preset"]) if cand else None
        cls, shape = _proxy_class(label, cand["family"] if cand else None, fp.opacity if fp else None, b.bbox, b.frame, plume)
        counts = {cls}
        if label in ("mass_low_wide", "band_horizon", "ground_mass_group") and b.anchored_ground:
            counts.add("building")
        if label == "sky_plume_or_blast" and not plume:
            counts.add("vehicle")
        out.append(Assignment(key_id, [b.index], label, b.bbox, b.area, b.frame, b.anchored_ground,
                              cand["id"] if cand else None, cand["family"] if cand else None, cand["score"] if cand else 0.0,
                              cls, shape, alternatives=[_alt(a) for a in alts], counts=tuple(sorted(counts)),
                              reasons=(cand["why"] if cand else ["city-sized mass: made by the scene's own buildings"
                                                                  if city else "no candidate"])))
    out.sort(key=lambda a: (-a.area, a.bbox[0], a.bbox[1]))
    return out


def _alt(c: dict) -> dict:
    return {"element": c["id"], "score": c["score"]}


def counted_classes(assignments: list[Assignment]) -> tuple[str, ...]:
    """Classes that make up the predicted silhouette of a key (sky, ground and water never count)."""
    s: set[str] = set()
    for a in assignments:
        s.update(a.counts or (a.cls,))
    s -= {"sky", "ground", "water"}
    return tuple(sorted(s))
