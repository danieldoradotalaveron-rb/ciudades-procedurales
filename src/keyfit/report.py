"""Shape the raw result of ``fit.key_fit`` into what people and ``cli apply`` consume: merge patch, per-key numbers,
per-blob assignment, the proxy -> library element mapping, layout requests for the elements that become real and, for
a key that cannot reach 0.6, the "no alcanzable" explanation with its nearest alternative.

The patch holds only parameters of the procedural engine: camera keys and ``details.groups`` entries (the existing
groups are kept: a merge patch replaces lists). The proxies are NOT in the patch; ``layout_requests`` says, for each
proxy, which library element it stands for and the screen window, depth and time (``at_s``) to place the real one.
"""
from __future__ import annotations

import hashlib
import math
from typing import Any, Mapping, Sequence

import numpy as np

from .assign import Assignment
from .fit import COVERED, IOU_OK, KeyFitProblem, proxy_to_world

UNREACHABLE = "no alcanzable"
WEAK_BLOB_IOU = 0.4                # a blob matched worse than this is named in the report even when the key meets 0.6


def camera_patch(specs: Sequence[Mapping], x: Sequence[float]) -> dict:
    from src.agent.camera_fit import _round
    patch: dict = {}
    for s, v in zip(specs, x):
        nv = _round(s, v)
        old = s["v0"] % 360.0 if s["kind"] == "bearing" else s["v0"]
        if abs(nv - old) < 1e-9:
            continue
        node = patch
        for p in s["path"][:-1]:
            node = node.setdefault(p, {})
        node[s["path"][-1]] = nv
    return patch


def _seed_of(*parts) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def layout_requests(pb: KeyFitProblem, x: Sequence[float], seed: int) -> list[dict]:
    """One request per proxy: the real element (when the blob has one), its screen window and depth at the key time."""
    cam = pb.camera(x)
    out = []
    for i, p in enumerate(pb.proxies):
        u, v, wf, hf, logd, yaw = pb.proxy_params(x, i)
        d = math.exp(logd)
        k = p.key
        key = pb.keys[k]
        a = p.assignment
        win = {"x": [round(max(u - wf / 2 - 0.04, 0.0), 3), round(min(u + wf / 2 + 0.04, 1.0), 3)],
               "y": [round(max(v - hf - 0.02, 0.0), 3), round(min(v + 0.04, 1.0), 3)]}
        req = {"key": key["id"], "at_s": [float(key["t_s"])], "element": a.element, "family": a.family, "class": p.cls,
               "label": a.label, "anchored": p.anchored, "proxy_shape": p.shape,
               "place": {**win, "at_s": [float(key["t_s"])], "on": "any", "text": False,
                         "distance_m": [round(d * 0.6, 1), round(d * 1.6, 1)],
                         "see_height_m": round(max(hf, 0.02) * 2 * d * pb.world.pose(cam, k).tanv, 1) if p.anchored else None},
               "proxy": {kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in proxy_to_world(p, pb.proxy_params(x, i), pb.world.pose(cam, k)).items()}}
        if req["place"]["see_height_m"] is None:
            req["place"].pop("see_height_m")
        out.append(req)
    return out


def detail_groups(pb: KeyFitProblem, x: Sequence[float], raw: Mapping, seed: int) -> list[dict]:
    """``details.groups`` entries for the proxies whose element is a ground detail generator (existing groups first)."""
    groups = list((raw.get("details") or {}).get("groups", []))
    have = {g.get("name") for g in groups}
    new = []
    for r in layout_requests(pb, x, seed):
        if r["family"] != "detail" or not r["anchored"] or not r["element"]:
            continue
        _, gen, preset = (r["element"].split("/") + [None])[:3]
        a = next(pp.assignment for pp in pb.proxies if pp.assignment.element == r["element"] and pb.keys[pp.key]["id"] == r["key"])
        name = f"keyfit_{r['key']}_{gen}"
        if name in have:
            continue
        g = {"name": name, "generator": gen, "on": "any", "scale": [0.9, 1.4], "seed": _seed_of(seed, name),
             "count": int(min(max(round(a.area / (a.frame[0] * a.frame[1]) * 2000), 4), 120)),
             "depth_m": r["place"]["distance_m"], "x": r["place"]["x"], "y": r["place"]["y"], "at_s": r["at_s"]}
        if preset:
            g["preset"] = preset
        new.append(g)
    return groups + new if new else []


def solution_patch(pb: KeyFitProblem, x: Sequence[float], raw: Mapping, seed: int) -> dict:
    patch = {}
    cam = camera_patch(pb.specs, x[:pb.n_cam])
    if cam:
        patch["camera"] = cam["camera"]
    groups = detail_groups(pb, x, raw, seed)
    if groups:
        patch["details"] = {"groups": groups}
    return patch


# ------------------------------------------------------------------------------------------------ analysis
def _region(mask: np.ndarray) -> str:
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return "nowhere"
    h, w = mask.shape
    cx, cy = xs.mean() / w, ys.mean() / h
    return f"{'upper' if cy < 1 / 3 else 'lower' if cy > 2 / 3 else 'middle'} {'left' if cx < 1 / 3 else 'right' if cx > 2 / 3 else 'centre'}"


def analyse(pb: KeyFitProblem, x: Sequence[float]) -> list[dict]:
    """Per key, at ``x`` with proxies: IoU, per-blob coverage, the area the scene draws outside the key and where."""
    cam = pb.camera(x)
    out = []
    for k, km in enumerate(pb.masks):
        cm = pb.world.render(k, cam, pb.proxies_for(x, k, cam))
        pb.n_renders += 1
        pred = pb.predicted(k, cm)
        from .fit import _assignment_mask
        cov = []
        for a in pb.assigns[k]:
            m = _assignment_mask(a, km.shape) & km
            cov.append(float(pred[m].mean()) if m.any() else 1.0)
        fp = pred & ~km
        fn = km & ~pred
        out.append({"coverage": cov, "excess_frac": float(fp.sum() / max(pred.sum(), 1)), "excess_where": _region(fp),
                    "missing_frac": float(fn.sum() / max(km.sum(), 1)), "missing_where": _region(fn), "pred_frac": float(pred.mean())})
    return out


def _alternatives(pb: KeyFitProblem, k: int, uncovered: list[Assignment]) -> list[str]:
    from .footprints import candidates_for_blob
    out = []
    for a in uncovered:
        if a.hero:
            from .assign import blob_features
            hh, ww = a.frame
            feats = blob_features(a.bbox, a.area, a.frame, a.anchored, hh / 2, pb.cfg["camera"].get("vfov_deg"))
            alt = [c["id"] for c in candidates_for_blob(feats, top=3, families=("landmark",)) if c["id"] != a.element][:2]
            if alt:
                out.append(f"change the hero landmark: {', '.join(alt)} fit the {a.label.replace('_', ' ')} at {a.bbox} better")
        elif a.element:
            out.append(f"add {a.element} ({a.cls}) where the {a.label.replace('_', ' ')} is, or ask for another silhouette there")
        else:
            out.append(f"no library element explains the {a.label.replace('_', ' ')} at {a.bbox}: add an element class for it "
                       f"or ask for another silhouette")
    return out


def build_report(res: Mapping, cfg: Mapping, raw: Mapping, keys: Sequence[Mapping], slug: str = "") -> dict:
    """The report dict (JSON-able) and, per solution, its patch."""
    pb: KeyFitProblem | None = res.get("problem")
    blobs, assigns = res["blobs"], res["assigns"]
    rep: dict[str, Any] = {"scene": slug, "seed": res["seed"], "dry": bool(res["dry"]),
                           "hero": (res["hero"] or {}).get("id"),
                           "parameters": [s["name"] for s in res["specs"]],
                           "keys": [], "solutions": [], "evaluations": res.get("evaluations", 0), "renders": res.get("renders", 0)}
    for k, key in enumerate(keys):
        rep["keys"].append({"id": key["id"], "t_s": float(key["t_s"]), "blobs": len(blobs[k]),
                            "counted_classes": list(res["counted"][k]),
                            "assignments": [a.to_dict() for a in assigns[k]]})
    prox_by_key = {}
    for p in res.get("proxies", []):
        prox_by_key.setdefault(p.key, []).append(p.name)
    for k, kr in enumerate(rep["keys"]):
        kr["proxies"] = prox_by_key.get(k, [])
    if res["dry"] or pb is None:
        rep["proxies"] = [{"name": p.name, "key": keys[p.key]["id"], "class": p.cls, "shape": p.shape,
                           "element": p.assignment.element, "screen": {"u": round(p.u, 3), "v": round(p.v, 3), "wf": round(p.wf, 3),
                                                                           "hf": round(p.hf, 3)}, "distance_m": round(p.d, 1)}
                          for p in res.get("proxies", [])]
        rep["note"] = "dry run: decomposed, assigned and proposed; nothing was rendered or optimised"
        return rep
    start = res["start"]
    sols = []
    for rank, sol in enumerate(res["solutions"]):
        x = sol["x"]
        patch = solution_patch(pb, x, raw, res["seed"])
        an = analyse(pb, x)
        reqs = layout_requests(pb, x, res["seed"])
        krows = []
        for k, key in enumerate(keys):
            after, real, before = sol["iou"][k], sol["real"]["iou"][k], start["iou"][k]
            row = {"id": key["id"], "t_s": float(key["t_s"]), "iou_before": round(before, 3), "iou_after": round(after, 3),
                   "iou_after_real": round(real, 3), "meets": after >= IOU_OK,
                   "blob_iou_after": [round(v, 3) for v in sol["eval"].get("local", [[]] * len(keys))[k]],
                   "excess_frac": round(an[k]["excess_frac"], 3), "missing_frac": round(an[k]["missing_frac"], 3)}
            weak = [{"label": assigns[k][j].label, "element": assigns[k][j].element, "iou": v}
                    for j, v in enumerate(row["blob_iou_after"]) if v < WEAK_BLOB_IOU]
            if weak:
                row["weak_blobs"] = weak
            if after < IOU_OK:
                unc = [a for a, c in zip(assigns[k], an[k]["coverage"]) if c < COVERED]
                row[UNREACHABLE] = {
                    "best_iou": round(after, 3),
                    "uncovered_blobs": [{"blobs": a.blobs, "label": a.label, "bbox": list(a.bbox), "element": a.element,
                                         "coverage": round(c, 3)} for a, c in zip(assigns[k], an[k]["coverage"]) if c < COVERED],
                    "scene_draws_outside_key": f"{100 * an[k]['excess_frac']:.0f}% of the predicted silhouette lies outside the "
                                               f"key (mostly {an[k]['excess_where']})",
                    "key_not_covered": f"{100 * an[k]['missing_frac']:.0f}% of the key's black is not drawn (mostly {an[k]['missing_where']})",
                    "nearest_alternative": {"iou": round(after, 3), "camera": patch.get("camera", {})},
                    "suggestions": _alternatives(pb, k, unc) + (
                        [f"the scene draws {an[k]['excess_where']} what the key leaves white: ask for a silhouette that includes it, "
                         f"or reframe so it leaves the picture"] if an[k]["excess_frac"] > 0.35 else [])}
            krows.append(row)
        mean_b, mean_a = float(np.mean(start["iou"])), float(np.mean(sol["iou"]))
        sols.append({"rank": rank, "score": round(sol["score"], 4), "mean_iou_before": round(mean_b, 3), "mean_iou_after": round(mean_a, 3),
                     "mean_iou_after_real": round(float(np.mean(sol["real"]["iou"])), 3),
                     "min_iou_after": round(float(min(sol["iou"])), 3), "keys": krows, "patch": patch,
                     "layout_requests": reqs, "penalty": round(sol["eval"].get("penalty", 0.0), 3),
                     "under_ground": sol["eval"].get("under_ground", 0.0), "text_excess": round(sol["eval"].get("text", 0.0), 3),
                     "score_real": round(sol["real"]["score"], 4)})
    rep["solutions"] = sols
    rep["start"] = {"iou": [round(v, 3) for v in start["iou"]], "score": round(start["score"], 4)}
    rep["proxies"] = [{"name": p.name, "key": keys[p.key]["id"], "class": p.cls, "shape": p.shape, "element": p.assignment.element,
                       "label": p.assignment.label} for p in res.get("proxies", [])]
    rep["budget"] = {"evaluations": res.get("budget"), "per_start": res.get("per_start"), "renders": res.get("renders")}
    return rep


def format_text(rep: Mapping) -> list[str]:
    """Human lines for stderr."""
    L = [f"[key-fit] hero: {rep.get('hero')}; seed {rep['seed']}"]
    for kr in rep["keys"]:
        L.append(f"[key-fit] {kr['id']} t={kr['t_s']:g}s: {kr['blobs']} blob(s); counted classes {','.join(kr['counted_classes'])}")
        for a in kr["assignments"]:
            tag = "HERO" if a["hero"] else ("proxy" if a["needs_proxy"] else "scene")
            L.append(f"[key-fit]   {a['label']:<20} blobs {a['blobs'][:4]}{'...' if len(a['blobs']) > 4 else ''} -> "
                     f"{a['element'] or 'the city itself'} ({a['score']:.2f}) class {a['class']} [{tag}]")
    if rep["dry"]:
        L.append("[key-fit] " + rep.get("note", ""))
        for p in rep.get("proxies", []):
            L.append(f"[key-fit]   proxy {p['name']}: {p['class']} {p['shape']} stands for {p['element']}")
        return L
    L.append(f"[key-fit] {rep['evaluations']} evaluations, {rep['renders']} renders")
    for s in rep["solutions"]:
        L.append(f"[key-fit] solution {s['rank'] + 1}: mean IoU {s['mean_iou_before']:.3f} -> {s['mean_iou_after']:.3f} "
                 f"(without the proxies: {s['mean_iou_after_real']:.3f}), min {s['min_iou_after']:.3f}, penalty {s['penalty']:.3f}")
        for k in s["keys"]:
            tail = ""
            if UNREACHABLE in k:
                u = k[UNREACHABLE]
                tail = f"  {UNREACHABLE.upper()} (best {u['best_iou']:.2f}); " + "; ".join(u["suggestions"][:2])
            L.append(f"[key-fit]   {k['id']} t={k['t_s']:g}s IoU {k['iou_before']:.3f} -> {k['iou_after']:.3f} "
                     f"(real {k['iou_after_real']:.3f}){tail}")
            for wk in k.get("weak_blobs", []):
                L.append(f"[key-fit]     weak blob: {wk['label']} ({wk['element'] or 'the city itself'}) matches only IoU {wk['iou']:.2f}")
        for r in s["layout_requests"]:
            L.append(f"[key-fit]   proxy {r['key']}: {r['class']} stands for {r['element']}; place x{r['place']['x']} y{r['place']['y']} "
                     f"at {r['at_s']} s, {r['place']['distance_m']} m")
    return L
