"""Stages 1-3 for a video that does not exist yet: brief (the look and mood the prompt asks for), place (where in the
world) and subject (which landmark). Proposals merge into the draft's ``choices``; their cards are drawn on the CPU.
"""
from __future__ import annotations

import textwrap
from types import SimpleNamespace

import numpy as np

from src.studio import rounds as R
from src.studio.state import StudioError


def _card(lines: list[str], size=(270, 150), accent=(232, 163, 61), sil: np.ndarray | None = None) -> np.ndarray:
    import cv2
    img = np.full((size[1], size[0], 3), 22, np.uint8)
    if sil is not None:
        s = cv2.resize(sil.astype(np.uint8) * 255, (size[0] // 2, size[1]), interpolation=cv2.INTER_AREA)
        img[:, size[0] // 2:, :] = s[:, :, None]
    y = 18
    for i, line in enumerate(lines):
        for part in textwrap.wrap(line, 26 if sil is not None else 40)[:3]:
            cv2.putText(img, part, (8, y), cv2.FONT_HERSHEY_SIMPLEX, 0.42 if i else 0.5, accent if i == 0 else (205, 205, 210), 1, cv2.LINE_AA)
            y += 17
        y += 4
    return img


def _save(ctx, c, img, tag):
    import cv2
    out = ctx["st"].dir / "thumbcache"
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{tag}_{R.patch_hash(c['patch'])}.jpg"
    cv2.imwrite(str(p), img[:, :, ::-1])
    c["thumbs"] = [str(p)]
    return R.image_features(np.ascontiguousarray(img), grid=(8, 5))


def _prompt(ctx):
    return ctx["st"].doc().get("prompt", "")


def _catalog(ctx):
    if "catalog" not in ctx:
        from src import catalog
        ctx["catalog"] = catalog.entries(ctx["root"], ctx["st"].scenes_root / "_drafts" / ".catalog", thumbnails=True)
    return ctx["catalog"]


def _ranked(ctx, kind, top):
    from src.catalog.search import rank
    items = [e for e in _catalog(ctx) if e["kind"] == kind]
    got = rank(items, _prompt(ctx), top=top)
    return got + [e for e in items if e not in got][: max(0, top - len(got))]


# ----------------------------------------------------------------------------- 1. brief: look and mood
def _brief_candidates(ctx, action, seed, around=None, exclude=frozenset()):
    looks = _ranked(ctx, "look", 12)
    rng = np.random.default_rng(seed)
    order = list(rng.permutation(len(looks))) if action != "start" else range(len(looks))
    return [{"id": f"look-{looks[i]['id']}", "title": looks[i]["title"].replace("-", " ").capitalize(),
             "note": looks[i]["summary"], "patch": {"choices": {"look": looks[i]["id"]}},
             "features": [f"look:{looks[i]['id']}"],
             "by": {"kind": "code", "how": "catalog TF-IDF over the prompt"}} for i in order]


def _brief_previews(ctx, cands, emit):
    n = max(1, len(cands))
    for i, c in enumerate(cands):
        c["feat"] = _save(ctx, c, _card([c["title"], c["note"][:160]]), "brief") + i * 0.001


brief = SimpleNamespace(STAGE="brief", candidates=_brief_candidates, previews=_brief_previews, frames=lambda ctx: [])


# ----------------------------------------------------------------------------- 2. place
def _place_candidates(ctx, action, seed, around=None, exclude=frozenset()):
    q = ctx["st"].doc()["choices"].get("place_query") or _prompt(ctx)
    if not q.strip():
        raise StudioError("write the place or the prompt first")
    geo = ctx.get("geocode") or __import__("src.studio.drafts", fromlist=["x"]).geocode_candidates
    hits = geo(q, 8 if action != "start" else 5)
    if action == "other":
        hits = hits[5:] or hits
    return [{"id": f"place-{h['lat']:.4f},{h['lon']:.4f}", "title": h["name"].split(",")[0], "note": h["name"],
             "patch": {"choices": {"place": {"name": h["name"], "lat": h["lat"], "lon": h["lon"], "country": h.get("country")}}},
             "by": {"kind": "code", "how": "Nominatim (cached)"}, "hit": h} for h in hits]


def _place_previews(ctx, cands, emit):
    for c in cands:
        h = c["hit"]
        c["feat"] = _save(ctx, c, _card([c["title"], f"{h['lat']:.4f}, {h['lon']:.4f}", f"{h.get('kind', '')} · {h.get('country', '')}",
                                         c["note"][:90]]), "place") + np.array([h["lat"], h["lon"]] * 1, np.float32).mean() * 0.01


place = SimpleNamespace(STAGE="place", candidates=_place_candidates, previews=_place_previews, frames=lambda ctx: [])


# ----------------------------------------------------------------------------- 3. subject: landmarks that fit key 1
def _key_mask(ctx):
    from src.scene.keys import load_key
    ks = ctx["st"].key_files()
    return load_key(ks[0]) if ks else None


def _silhouette_of(ctx, e):
    import cv2
    base = ctx.get("catalog_dir") or ctx["st"].scenes_root / "_drafts" / ".catalog"
    p = base / e["thumbnail"] if e.get("thumbnail") else None
    if p is None or not p.exists():
        return None
    im = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
    if im is None:
        return None
    a = im[:, :, 3] > 127 if im.ndim == 3 and im.shape[2] == 4 else im.mean(-1) < 127 if im.ndim == 3 else im < 127
    return a


def _fit(key, sil) -> float:
    """IoU of the two shapes after cropping each to its bounding box and scaling to the same box: shape, not position."""
    import cv2

    def crop(m):
        ys, xs = np.where(m)
        if len(ys) == 0:
            return None
        return cv2.resize(m[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8), (48, 96), interpolation=cv2.INTER_AREA) > 0
    a, b = crop(key), crop(sil)
    if a is None or b is None:
        return 0.0
    return float((a & b).sum() / max(1, (a | b).sum()))


def _subject_candidates(ctx, action, seed, around=None, exclude=frozenset()):
    lms = _ranked(ctx, "landmark", 40)
    key = _key_mask(ctx)
    out = []
    for e in lms:
        sil = _silhouette_of(ctx, e)
        score = _fit(key, sil) if key is not None and sil is not None else None
        out.append({"id": f"lm-{e['id']}", "title": e["title"], "note": e["summary"],
                    "patch": {"choices": {"landmark": e["id"]}}, "features": [f"landmark:{e['id'].split('/')[0]}"], "sil": sil, "key": key, "fit": score,
                    "metrics": {"shape_iou": None if score is None else round(score, 3)},
                    "by": {"kind": "code", "how": "catalog TF-IDF + silhouette overlap with key 1"}})
    out.sort(key=lambda c: -(c["fit"] or 0))
    if action == "other":
        out = out[5:] + out[:5]
    return out


def _subject_previews(ctx, cands, emit):
    for c in cands:
        sil, key = c["sil"], c["key"]
        lines = [c["title"], c["note"][:90], "" if c["fit"] is None else f"encaje con la key 1: {c['fit']:.2f}"]
        img = _card(lines, sil=sil)
        c["feat"] = _save(ctx, c, img, "subject") + (0 if c["fit"] is None else c["fit"])
        for k in ("sil", "key"):
            c.pop(k, None)


subject = SimpleNamespace(STAGE="subject", candidates=_subject_candidates, previews=_subject_previews, frames=lambda ctx: [])


# ----------------------------------------------------------------------------- 4. keys: sets of three silhouettes (agent K)
def _keys_candidates(ctx, action, seed, around=None, exclude=frozenset()):
    """Suggestions from ``propose_keys``: sets of three silhouettes with why/gaps. Nothing is written into the draft until the
    user chooses one (drafts_api.choose copies the chosen set's PNGs to keys/ and its times)."""
    from src.silgen.propose import propose_keys
    c = ctx["st"].doc()["choices"]
    fam = around["patch"]["choices"]["keys"]["family"] if action == "more_like" and around else None
    sets = propose_keys(intent=_prompt(ctx) or None, family=fam, tone=c.get("tone"), progression=c.get("progression", "approach"),
                        view=c.get("view", "elevation"), n=8, seed=seed)
    out = []
    for ks in sets:
        meta = ks.meta()
        out.append({"id": f"keys-{ks.id}", "title": f"{ks.family} · {ks.hero} · {ks.event}".replace("_", " "),
                    "note": ks.why + (f" Huecos de la biblioteca: {'; '.join(ks.gaps)}." if ks.gaps else ""),
                    "patch": {"choices": {"keys": {"id": ks.id, "family": ks.family, "hero": ks.hero, "event": ks.event,
                                                   "gaps": ks.gaps, "on_theme": ks.on_theme}}, "times": ks.key_times_s},
                    "features": [f"landmark:{ks.hero}", f"event:{ks.event}"], "_set": ks, "metrics": {"gaps": len(ks.gaps)},
                    "by": {"kind": "code", "how": f"silgen.propose_keys seed {seed}"}})
    return out


def _keys_previews(ctx, cands, emit):
    import cv2
    out = ctx["st"].dir / "thumbcache"
    out.mkdir(parents=True, exist_ok=True)
    for c in cands:
        ks = c.pop("_set")
        paths = []
        for i, b in enumerate(ks.pngs, 1):
            p = out / f"keys_{ks.id}_k{i}.png"
            p.write_bytes(b)
            paths.append(str(p))
        c["thumbs"] = paths
        tiles = [cv2.resize(cv2.imread(p), (27, 48), interpolation=cv2.INTER_AREA) for p in paths]
        c["feat"] = R.image_features(np.ascontiguousarray(np.hstack(tiles)[:, :, ::-1]), grid=(12, 8))


keys = SimpleNamespace(STAGE="keys", candidates=_keys_candidates, previews=_keys_previews, frames=lambda ctx: [])

STAGES = {"brief": brief, "place": place, "subject": subject, "keys": keys}
