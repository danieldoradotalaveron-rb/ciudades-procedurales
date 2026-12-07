"""Questions to the user: one message type (question, context, options with a recommended one, free answer).

Who asks: the findings of ``evaluate`` (one question each, grouped and capped), decisions the pipeline must not take
alone (deliver, a long GPU render, the final keys) and the small agents when they are not confident. Few questions:
low-severity findings are noted, not asked; a finding already answered is not asked again; at most ``MAX_OPEN``
evaluation questions are open at a time (the most severe first).

An option may carry a ``patch`` (applied as a decision when chosen) and/or ``then`` (a job to resume when chosen:
the work that was blocked on this answer). A question with ``blocks`` stops that action until it is answered.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable

from src.studio.state import SceneState, StudioError

MAX_OPEN = 3
ASKED = ("alta", "media")
SEVERITY_ORDER = {"alta": 0, "media": 1, "baja": 2}
IGNORE = {"id": "ignore", "label": "Dejarlo como está"}
OTHER = {"id": "text", "label": "Otra cosa (escríbela)", "text": True}


def finding_sig(post_key: str, f: dict) -> str:
    ev = f.get("evidence", {})
    raw = json.dumps([post_key, f.get("component"), f.get("finding"), ev.get("frames"), ev.get("metric")], sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def latest_evaluation(root: Path) -> tuple[str, dict] | None:
    files = sorted((root / "evaluations").glob("*.json"), key=lambda p: p.stat().st_mtime) if (root / "evaluations").exists() else []
    if not files:
        return None
    f = files[-1]
    try:
        return f.stem, json.loads(f.read_text())
    except json.JSONDecodeError:
        return None


def _image_for(f: dict, stem: str, root: Path) -> dict | None:
    frames = f.get("evidence", {}).get("frames") or []
    if not frames:
        return None
    n = int(frames[0])
    if stem.startswith("playblast"):
        rel = f"previews/playblast_frames/f{n:04d}.png"
        return {"file": rel, "frame": n} if (root / rel).exists() else {"frame": n}
    return {"frame": n}


def options_for(f: dict, plan_fn: Callable | None) -> list[dict]:
    """What the user can do about a finding: the suggested patch (recommended), the alternatives B provides (a list
    of {patch, note}), leaving it, or writing something else."""
    opts = []
    cands = []
    if f.get("suggestion"):
        cands.append((f["suggestion"], f.get("suggestion_note") or "Aplicar la corrección sugerida"))
    for alt in f.get("alternatives") or []:
        if alt.get("patch"):
            cands.append((alt["patch"], alt.get("note") or "Alternativa"))
    for i, (patch, note) in enumerate(cands):
        o = {"id": f"fix{i + 1}", "label": note, "patch": patch, "recommended": i == 0}
        if plan_fn:
            try:
                p = plan_fn(patch)
                o["cost"] = {"stages": p["stages"], "frames": p["frames"], "seconds": p["seconds"]}
            except Exception as e:                                          # noqa: BLE001
                o["cost"] = {"error": f"{type(e).__name__}: {e}"}
        opts.append(o)
    opts += [dict(IGNORE, recommended=not cands), dict(OTHER)]
    return opts


def ingest_evaluation(st: SceneState, stem: str, doc: dict, plan_fn: Callable | None = None,
                      max_open: int = MAX_OPEN) -> dict:
    """Turn the findings of one evaluation into questions. Returns {asked, noted, deferred, already}."""
    known = {q.get("sig") for q in st.questions()}
    open_now = sum(1 for q in st.questions() if q.get("status") == "open" and q.get("source") == "evaluate")
    findings = sorted(doc.get("findings", []), key=lambda f: SEVERITY_ORDER.get(f.get("severity"), 3))
    out = {"asked": [], "noted": 0, "deferred": 0, "already": 0}
    for f in findings:
        sig = finding_sig(stem, f)
        if sig in known:
            out["already"] += 1
            continue
        if f.get("severity") not in ASKED:
            out["noted"] += 1
            continue
        if open_now >= max_open:
            out["deferred"] += 1
            continue
        ev = f.get("evidence", {})
        fr = ev.get("frames") or [0, 0]
        span = f"{fr[0]}" if fr[0] == fr[-1] else f"{fr[0]}–{fr[-1]}"
        q = st.ask(f"{f.get('component', '?')}: {f.get('finding', '')} (frames {span})",
                   options_for(f, (lambda patch: plan_fn(st.slug, patch)) if plan_fn else None),
                   context={"finding": f, "image": _image_for(f, stem, st.root), "evaluation": stem,
                            "requires": f.get("requires", [])},
                   by="evaluate", blocks="deliver" if f.get("severity") == "alta" else None, sig=sig, source="evaluate")
        known.add(sig)
        open_now += 1
        out["asked"].append(q["id"])
    return out


# ----------------------------------------------------------------------------- decisions the pipeline must not take alone
def ask_deliver(st: SceneState, estimate_s: float | None, verify: str | None = None) -> dict:
    return st.ask("¿Entregar la película? Genera el mp4 final y los créditos; no publica nada.",
                  [{"id": "yes", "label": f"Sí, entregar{f' (~{round(estimate_s)} s)' if estimate_s else ''}", "recommended": True,
                    "then": {"job": {"kind": "deliver", "confirm": True}}},
                   {"id": "no", "label": "Todavía no"}],
                  context={"estimate_s": estimate_s, "verify": verify, "deliver": True}, by="code", blocks="deliver")


def ask_gpu(st: SceneState, kind: str, estimate_s: float | None, frames: str | None = None) -> dict:
    job = {"kind": kind, "confirm": True, **({"frames": frames} if frames else {})}
    return st.ask(f"Esto usa la GPU durante unos {round(estimate_s) if estimate_s else '?'} s. ¿Lanzar {kind}?",
                  [{"id": "yes", "label": "Sí, lanzar", "then": {"job": job}, "recommended": True},
                   {"id": "no", "label": "No"}],
                  context={"estimate_s": estimate_s}, by="code")


def ask_low_confidence(st: SceneState, what: str, options: list[dict], model: str, confidence: float) -> dict:
    return st.ask(f"No estoy seguro de {what} (confianza {confidence:.0%}). ¿Cuál es?", options,
                  context={"model": model, "confidence": confidence}, by=f"model {model}")


# ----------------------------------------------------------------------------- answering
def blockers(st: SceneState, action: str) -> list[dict]:
    return [q for q in st.questions() if q.get("status") == "open" and q.get("blocks") == action]


def answer(st: SceneState, qid: str, choice: str | None, text: str | None = None, *, commit_fn=None,
           submit_fn: Callable | None = None, text_fn: Callable | None = None) -> dict:
    """Record the answer and do what the chosen option says: apply its patch as a decision, resume its job, or turn
    the free text into a proposal (``text_fn(request, question) -> job``)."""
    q = next((x for x in st.questions() if x["id"] == qid), None)
    if q is None:
        raise StudioError(f"unknown question {qid}")
    if q.get("status") == "answered":
        raise StudioError(f"{qid} is already answered")
    opt = next((o for o in q.get("options", []) if o["id"] == choice), None)
    if opt is None and choice != "text":
        raise StudioError(f"{qid} has no option {choice!r}")
    effects: dict = {}
    job_spec = (opt or {}).get("then", {}).get("job")
    if job_spec:                                                  # the work can only resume when nothing else blocks it
        others = [b["id"] for b in blockers(st, job_spec.get("kind", "")) if b["id"] != qid]
        if others:
            raise StudioError(f"answer first: {', '.join(others)} also block the {job_spec['kind']}")
    if choice == "text" and not (text or "").strip():
        raise StudioError("write what you want")
    if opt and opt.get("patch"):                                  # first: a patch that does not validate leaves the question open
        node = (commit_fn or st.commit)("evaluate", opt["label"][:60], opt["patch"], by="user", question=qid)
        effects["decision"] = node["id"]
    row = st.answer(qid, choice, text)
    if opt and opt.get("then", {}).get("job") and submit_fn:     # then the blocked work resumes (its own blocker is now gone)
        effects["job"] = submit_fn({**opt["then"]["job"], "slug": st.slug})["id"]
    if choice == "text" and text_fn:
        effects["job"] = text_fn(text, q)["id"]
    return {**row, "effects": effects}
