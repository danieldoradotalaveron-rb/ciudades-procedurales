"""The production loop behind ``cli run``: validate -> fetch -> playblast -> render -> post -> evaluate -> deliver.

Every stage is a function injected through ``steps`` (tests pass fakes; no GPU, network or render is needed). The
runner decides what is already cached from ``plan_fn`` (``src.pipeline.run.plan``: stage keys and frames on disk),
refuses a render above ``MAX_COORD_FRAMES`` frames without ``allow_full``, stops at the first gate that fails, says
why, and derives a ``plan-change`` from the data of the failing findings (a ``suggestion`` merge patch).

A step is ``fn(ctx) -> dict`` with ``ok`` (default True), ``detail``, optional ``cached`` (the step found its output
already there), and for evaluate ``findings``. ``ctx`` is a :class:`Ctx`.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Sequence

STAGES = ("validate", "fetch", "playblast", "render", "post", "evaluate", "deliver")
MAX_COORD_FRAMES = 30        # BLOQUE_FINAL: renders of up to 30 frames are made in coordination; more is the user's call
GATE_SEVERITY = "alta"
KEY_GATES = ("error", "warn", "off")
KEY_COMPONENT = "keys"       # component of the silhouette findings (src/metrics/silhouette.py)
_PROVISIONAL = re.compile(r"provisional(?:es|s)?", re.IGNORECASE)
_EXT = {"render": ".npz", "post": ".png"}


@dataclass
class Ctx:
    slug: str
    frames: list[int] | None = None                 # explicit subset for render/post (None: the whole sequence)
    plan: dict = field(default_factory=dict)
    todo: list[int] = field(default_factory=list)   # frames the current stage will actually do
    verify_suggestions: bool = False                # evaluate renders the key frames to verify camera suggestions


def parse_frames(spec: str | None) -> list[int] | None:
    """'0,10,20-24' -> [0, 10, 20, 21, 22, 23, 24]; None/'' -> None (all)."""
    if not spec:
        return None
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.strip().partition("-")
        out += list(range(int(a), int(b) + 1)) if b else [int(a)]
    return sorted(set(out))


def _missing(entry: Mapping, stage: str, frames: Sequence[int]) -> list[int]:
    d = Path(entry["path"])
    return [f for f in frames if not (d / f"f{f:04d}{_EXT[stage]}").exists()]


def _wanted(ctx: Ctx, entry: Mapping) -> list[int]:
    return list(ctx.frames) if ctx.frames is not None else list(range(int(entry["of"])))


def _suggestion(findings: Sequence[Mapping]) -> tuple[dict | None, Mapping | None]:
    """The merge patch of the first blocking finding that carries one (data-driven: ``suggestion`` or ``patch``)."""
    for f in findings:
        if f.get("validated") is False:               # a camera patch the proxy or a render did not back: never applied
            continue
        patch = f.get("suggestion") or f.get("patch")
        if isinstance(patch, dict) and patch:
            return patch, f
    return None, None


def brief_marks_provisional(brief_text: str) -> bool:
    """True when brief.md marks the keys as provisional (any case; 'provisional', 'provisionales', 'PROVISIONAL')."""
    return bool(_PROVISIONAL.search(brief_text or ""))


def _blocking(findings: Sequence[Mapping]) -> list[Mapping]:
    return [f for f in findings if f.get("severity") == GATE_SEVERITY]


def run_chain(slug: str, until: str, steps: Mapping[str, Callable], plan_fn: Callable, *, frames: Sequence[int] | None = None,
              allow_full: bool = False, plan_change_fn: Callable | None = None, clock: Callable = time.monotonic,
              max_coord_frames: int = MAX_COORD_FRAMES, version_fn: Callable | None = None,
              verify_suggestions: bool = False, fit_fn: Callable | None = None, key_gate: str = "error") -> dict:
    """Run the stages up to ``until`` (inclusive). Returns the report; ``report["exit"]`` is 0, 1 (gate) or 2 (refused).

    ``version_fn(slug, findings) -> str | None`` makes the immutable version when ``deliver`` succeeded (``findings``:
    those of this run's evaluate stage, or None). A failure there is reported in ``version_error`` and never fails
    the delivery; ``None`` skips versioning (``--no-version``).

    ``fit_fn(ctx) -> dict`` (``ok``, ``detail``, optional ``cached`` / ``skipped``) is the FIT step of the keys: it runs
    once, after ``fetch`` and before the first clay stage, and is recorded as the stage ``fit``. It never stops the run:
    a fit that cannot run (GPU busy, no keys) or does not apply is reported as ``skipped``.

    ``key_gate``: "error" (default) lets the key-silhouette findings (component ``keys``) stop the chain like any
    blocking finding; "warn" reports them in the stage record (``key_warnings``) without stopping; "off" ignores them."""
    if key_gate not in KEY_GATES:
        raise ValueError(f"unknown key gate {key_gate!r}; choose one of {', '.join(KEY_GATES)}")
    if until not in STAGES:
        raise ValueError(f"unknown stage {until!r}; stages: {', '.join(STAGES)}")
    ctx = Ctx(slug, list(frames) if frames is not None else None, verify_suggestions=verify_suggestions)
    rep: dict = {"scene": slug, "until": until, "stages": [], "ok": True, "stopped_at": None, "exit": 0,
                 "explanation": None, "suggested_change": None, "version": None}
    seen_findings = None

    def finish(stage, status, t0, detail="", **extra):
        rec = {"stage": stage, "status": status, "seconds": round(clock() - t0, 2), "detail": detail, **extra}
        rep["stages"].append(rec)
        return rec

    def stop(stage, status, why, code, t0, **extra):
        finish(stage, status, t0, why, **extra)
        rep.update(ok=False, stopped_at=stage, explanation=why, exit=code)
        return rep

    for stage in STAGES[:STAGES.index(until) + 1]:
        t0 = clock()
        if stage == "playblast" and fit_fn is not None and STAGES.index(until) >= STAGES.index("playblast"):
            tf = clock()
            try:
                fo = fit_fn(ctx) or {}
            except Exception as e:                    # noqa: BLE001 - a failed fit is reported, the run goes on
                fo = {"skipped": True, "detail": f"{type(e).__name__}: {e}"}
            finish("fit", "cached" if fo.get("cached") else "skipped" if fo.get("skipped") else "done", tf, fo.get("detail", ""))
            t0 = clock()
        ctx.plan = plan_fn()
        fn = steps[stage]
        if stage in ("render", "post"):
            entry = ctx.plan[stage]
            ctx.todo = _missing(entry, stage, _wanted(ctx, entry))
            if stage == "post":
                gone = _missing(ctx.plan["render"], "render", ctx.todo)
                if gone:
                    return stop(stage, "failed", f"{len(gone)} AOV frames missing under the render key "
                                f"(e.g. {gone[:5]}): render them first (`cli run {slug} --until render`)", 1, t0)
            if not ctx.todo:
                finish(stage, "cached", t0, f"{len(_wanted(ctx, entry))} frames already under key {entry['key']}")
                continue
            if stage == "render" and len(ctx.todo) > max_coord_frames and not allow_full:
                return stop(stage, "refused",
                            f"render needs {len(ctx.todo)} frames; more than {max_coord_frames} is a full render and the "
                            f"rule is up to {max_coord_frames} frames in coordination. Pass --frames (at most "
                            f"{max_coord_frames}) or --allow-full if the user approved it", 2, t0, frames=len(ctx.todo))
        elif stage == "deliver":
            entry = ctx.plan["post"]
            if _missing(entry, "post", range(int(entry["of"]))):
                return stop(stage, "failed", "deliver needs every post frame; the sequence is partial: run without "
                            "--frames (and with --allow-full) first", 1, t0)
            if ctx.plan.get("encode", {}).get("cached") == 1:
                finish(stage, "cached", t0, "encode already under the current key")
                continue
        try:
            out = fn(ctx) or {}
        except SystemExit as e:                       # the stage runners exit with a message
            return stop(stage, "failed", str(e.code) if e.code not in (None, 0, 1) else f"{stage} exited", 1, t0)
        except Exception as e:                        # noqa: BLE001 - the report must explain, never traceback the loop
            return stop(stage, "failed", f"{type(e).__name__}: {e}", 1, t0)
        if not out.get("ok", True):
            return stop(stage, "failed", out.get("detail") or f"{stage} failed", 1, t0)
        findings = out.get("findings")
        if stage == "evaluate" and findings is not None:
            seen_findings = findings
        status = "cached" if out.get("cached") else "done"
        if stage in ("playblast", "evaluate") and findings is not None:
            block = _blocking(findings)
            kw = []
            if key_gate != "error":
                kw = [f for f in block if f.get("component") == KEY_COMPONENT]
                block = [f for f in block if f.get("component") != KEY_COMPONENT]
            summary = {"findings": len(findings), "blocking": len(block)}
            if block:
                why = "; ".join(f"{f.get('component', '?')}: {f.get('finding', '')} -> {' '.join(f.get('requires', []))}"
                                for f in block[:4])
                patch, src = _suggestion(block)
                plan = None
                if patch and plan_change_fn:
                    try:
                        plan = plan_change_fn(slug, patch)
                    except Exception as e:                # noqa: BLE001 - the gate report must survive a failing plan
                        plan = {"error": f"suggested fix could not be planned: {e}"}
                rep["suggested_change"] = {"patch": patch, "finding": src.get("finding") if src else None, "plan": plan}
                before = " (clay playblast: fix the camera before paying for the render)" if stage == "playblast" else ""
                return stop(stage, "failed", f"{len(block)} blocking finding(s) ({GATE_SEVERITY}){before}: {why}", 1, t0, **summary)
            if kw and key_gate == "warn":
                summary["key_warnings"] = [f.get("finding", "") for f in kw]
            finish(stage, status, t0, out.get("detail", ""), **summary)
            continue
        finish(stage, status, t0, out.get("detail", ""))
    if until == "deliver" and version_fn is not None:
        try:
            rep["version"] = version_fn(slug, seen_findings)
        except Exception as e:                        # noqa: BLE001 - the delivery stands; say why there is no version
            rep["version_error"] = f"{type(e).__name__}: {e}"
    return rep


# ----------------------------------------------------------------------------- default (real) steps
def default_steps() -> dict[str, Callable]:
    def validate(ctx):
        import contextlib
        import io
        from src.scene.__main__ import main
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["validate", ctx.slug])
        return {"ok": rc == 0, "detail": buf.getvalue().strip()[-600:]}

    def fetch(ctx):
        from src.agent.commands.fetch import all_cached, fetch_scene
        rep = fetch_scene(ctx.slug)
        return {"cached": all_cached(rep), "detail": f"osm {rep['osm']['status']}, dem {rep['dem']['status']}"}

    def playblast(ctx):
        from src.core.scene import paths
        p = paths(ctx.slug)
        dst = p.resolve("previews/playblast.mp4")
        cached = dst.exists() and dst.stat().st_mtime >= p.scene_json.stat().st_mtime
        if not cached:
            from src.pipeline.preview import playblast as pb
            pb("previews/playblast.mp4", workers=2)
        from src.agent.playblast_eval import evaluate_scene_playblast
        res = evaluate_scene_playblast(ctx.slug)             # the gate: camera and rhythm on clay, cached by hash
        return {"cached": cached, "detail": res.get("path") or str(dst), "findings": res["findings"]}

    def render(ctx):
        from src.pipeline import run
        run.render(ctx.todo)
        return {"detail": f"{len(ctx.todo)} frames"}

    def post(ctx):
        from src.pipeline import run
        run.post(ctx.todo)
        return {"detail": f"{len(ctx.todo)} frames"}

    def evaluate(ctx):
        from src.agent.evaluate import evaluate_scene
        res = evaluate_scene(ctx.slug, verify_suggestions=ctx.verify_suggestions)
        return {"findings": res["findings"], "detail": res.get("path", "")}

    def deliver(ctx):
        from src.pipeline import run
        rc = run.deliver()
        return {"ok": rc == 0, "detail": "verify pass" if rc == 0 else "verify failed (see output/)"}

    return {"validate": validate, "fetch": fetch, "playblast": playblast, "render": render, "post": post,
            "evaluate": evaluate, "deliver": deliver}


FIT_MODES = ("key", "camera", "none")


def _fit_state(slug: str) -> str:
    """Hash of everything a fit reads: scene.json and the key images."""
    import hashlib
    from src.core.scene import paths
    p = paths(slug)
    h = hashlib.sha256(p.scene_json.read_bytes())
    raw = json.loads(p.scene_json.read_text())
    for k in raw.get("keys", []):
        f = p.scene_json.parent / k["image"]
        h.update(f.read_bytes() if f.exists() else b"-")
    return h.hexdigest()[:16]


def default_fit(mode: str = "key") -> Callable | None:
    """The fit step of ``cli run``: ``key`` (``cli key-fit``: camera + blocking against the clay class maps), ``camera``
    (``cli camera-fit``, kept for compatibility) or ``none``. Both fit and apply only when the scene has keys, only when
    the inputs changed since the last fit (``cache/fit.json``) and never if the patch lowers the current score."""
    if mode not in FIT_MODES:
        raise ValueError(f"--fit must be one of {', '.join(FIT_MODES)}")
    if mode == "none":
        return None

    def step(ctx):
        from src.core.scene import paths
        p = paths(ctx.slug)
        if not json.loads(p.scene_json.read_text()).get("keys"):
            return {"skipped": True, "detail": "the scene has no keys: nothing to fit"}
        state_f = p.cache / "fit.json"
        state = _fit_state(ctx.slug)
        if state_f.exists() and json.loads(state_f.read_text()).get("state") == state:
            return {"cached": True, "detail": f"{mode}: inputs unchanged since the last fit"}
        if mode == "key":
            from src.agent.commands.key_fit import apply_best, fit_scene
            rep = fit_scene(ctx.slug)
            if rep.get("gpu_busy"):
                return {"skipped": True, "detail": rep["note"]}
            code, msg = apply_best(ctx.slug, rep)
            b = (rep.get("solutions") or [{}])[0]
            head = (f"key-fit: mean IoU {b.get('mean_iou_before')} -> {b.get('mean_iou_after')} "
                    f"in {rep.get('evaluations')} evaluations; {msg}")
            if code:
                return {"skipped": True, "detail": head}
        else:
            from src.agent.camera_fit import fit_scene
            from src.agent.patch import apply_patch
            patch, rep = fit_scene(ctx.slug)
            px = rep.get("proxy") or {}
            if not patch or px.get("score_after", 0.0) < px.get("score_before", 0.0) - 1e-9:
                return {"skipped": True, "detail": "camera-fit: no patch, or it lowers the proxy score"}
            res = apply_patch(ctx.slug, patch, cmd="camera-fit")
            if not res["ok"]:
                return {"skipped": True, "detail": "camera-fit: refused: " + "; ".join(res["errors"])}
            head = f"camera-fit: mean IoU {rep.get('mean_before')} -> {rep.get('mean_after')} (proxy)"
        p.cache.mkdir(parents=True, exist_ok=True)
        state_f.write_text(json.dumps({"state": _fit_state(ctx.slug), "mode": mode}))
        return {"detail": head}

    return step


def default_version(slug: str, findings) -> str | None:
    """Create the next version with auto notes unless one already pins the current stage keys (a re-run that
    delivered nothing new). Returns its name, or None when the current state is already a version."""
    import json
    from src.agent import versions
    from src.core.scene import paths
    p = paths(slug)
    keys = versions._current_keys(p)
    if any(versions.load_version(p, n)["keys"] == keys for n in versions.version_names(p)):
        return None
    ev_path = p.root / "evaluations" / f"{keys['post']}.json"
    ev = json.loads(ev_path.read_text()) if ev_path.exists() else None
    if findings is None and ev is not None:
        findings = ev.get("findings")
    return versions.create_version(p, findings, evaluation=ev).name


def format_report(rep: Mapping) -> str:
    """Machine-readable: one JSON line per stage, then the closing line; then the explanation for people."""
    lines = [json.dumps(s, ensure_ascii=False) for s in rep["stages"]]
    lines.append(json.dumps({"run": rep["scene"], "until": rep["until"], "ok": rep["ok"], "stopped_at": rep["stopped_at"],
                             "seconds": round(sum(s["seconds"] for s in rep["stages"]), 2)}))
    if rep.get("version"):
        lines.append(f"[run] version {rep['version']} created (immutable; `cli versions {rep['scene']}` lists them)")
    if rep.get("version_error"):
        lines.append(f"[run] delivered, but no version was made: {rep['version_error']}")
    if rep["explanation"]:
        lines.append(f"[run] stopped at {rep['stopped_at']}: {rep['explanation']}")
    for st in rep["stages"]:
        for w in st.get("key_warnings") or ():
            lines.append(f"[run] warning (key gate = warn, {st['stage']}): {w}")
    sc = rep.get("suggested_change")
    if sc:
        lines.append(f"[run] suggested plan-change: {json.dumps(sc['patch'], ensure_ascii=False)}")
        if (sc.get("plan") or {}).get("error"):
            lines.append(f"[run] {sc['plan']['error']}")
        elif sc.get("plan"):
            lines.append(f"[run] plan: redo {','.join(sc['plan'].get('stages', []))}: {sc['plan'].get('frames')} frames, "
                         f"~{sc['plan'].get('seconds', 0):.0f} s")
    return "\n".join(lines)
