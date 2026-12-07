"""The studio API (FastAPI, local) and the static front end in web/."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from src.studio import scenes as S
from src.studio.jobs import Bus, JobQueue
from src.studio import questions as questions_mod
from src.studio import taste_bridge
from src.studio import rounds as rounds_mod
from src.studio.rounds import camera as camera_mod, engine as engine_mod, look as look_mod
from src.studio.rounds import intent as intent_mod, planes as planes_mod, text as text_mod, timeline as timeline_mod
from src.studio.state import SceneState, StudioError

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"

STAGE_MODS = {"camera": camera_mod, "planes": planes_mod, "timeline": timeline_mod, "text": text_mod, "intent": intent_mod}
STAGE_BLOCKS = {"look": ["grading", "pixel_art"], "camera": ["camera"], "planes": ["details"], "timeline": ["timeline"],
                "text": ["text"], "intent": ["camera", "grading", "smoke", "atmosphere"]}
GPU_STAGES = ("planes", "intent")

# kind -> (lane, cli args). The studio never builds a command from free text: only these and their typed options.
CLI_JOBS = {
    "validate": ("cpu", ["validate"]), "status": ("cpu", ["status"]),
    "fetch": ("cpu", ["fetch"]), "evaluate": ("cpu", ["evaluate"]),
    "playblast": ("gpu", ["playblast"]), "frame": ("gpu", ["frame"]),
    "render": ("gpu", ["render"]), "audio": ("cpu", ["audio"]), "post": ("cpu", ["post"]), "deliver": ("cpu", ["deliver"]),
}
NEEDS_CONFIRM = ("render", "deliver")           # long or outward: the user confirms, seeing the estimate


def estimate(scenes_root: Path, slug: str, kind: str, frames: int | None = None) -> float | None:
    """Seconds, from the manifest's s_per_frame for render/post; None when there is nothing measured."""
    try:
        m = json.loads((Path(scenes_root) / slug / "manifest.json").read_text())
        raw = json.loads((Path(scenes_root) / slug / "scene.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    st = m.get("stages", {}).get(kind)
    spf = (st or {}).get("s_per_frame")
    if spf is None:
        return None
    n = frames if frames is not None else int(raw.get("output", {}).get("frames", 0))
    return round(spf * n, 1)


def create_app(scenes_root: Path | None = None, queue: JobQueue | None = None) -> FastAPI:
    if scenes_root is None:
        from src.core.scene import SCENES
        scenes_root = SCENES
    scenes_root = Path(scenes_root)
    bus = Bus()

    def persist(job):
        if job.slug and (scenes_root / job.slug).exists():
            st = SceneState(scenes_root, job.slug)
            st.append("jobs.jsonl", {**job.public(), "log": job.log[-40:]})

    jobs = queue or JobQueue(ROOT, on_finish=persist, bus=bus)
    bus = jobs.bus
    app = FastAPI(title="Paris after collapse: studio")
    app.state.jobs, app.state.scenes_root = jobs, scenes_root

    def state(slug) -> SceneState:
        if not (scenes_root / slug / "scene.json").exists():
            raise HTTPException(404, f"unknown scene {slug}")
        return SceneState(scenes_root, slug)

    # ------------------------------------------------------------------ scenes
    @app.get("/api/scenes")
    def scenes():
        return S.list_scenes(scenes_root)

    @app.get("/api/scenes/{slug}")
    def scene(slug: str):
        state(slug)
        return S.summary(scenes_root, slug)

    @app.get("/api/scenes/{slug}/file")
    def file(slug: str, path: str = Query(...)):
        p = S.safe_file(scenes_root, slug, path)
        if p is None:
            raise HTTPException(404, "no such file")
        return FileResponse(p)

    @app.get("/api/scenes/{slug}/frame/{n}")
    def frame(slug: str, n: int):
        p = S.post_frame_path(scenes_root, slug, n)
        if p is None:
            raise HTTPException(404, "that frame is not in the post cache")
        return FileResponse(p)

    # ------------------------------------------------------------------ decision tree and questions
    @app.get("/api/scenes/{slug}/tree")
    def tree(slug: str):
        return {**state(slug).tree(), "read_only": state(slug).read_only}

    @app.post("/api/scenes/{slug}/checkout")
    def checkout(slug: str, body: dict = Body(...)):
        try:
            return state(slug).checkout(body["id"])
        except StudioError as e:
            raise HTTPException(409, str(e))

    @app.get("/api/scenes/{slug}/questions")
    def questions(slug: str):
        return state(slug).questions()

    @app.post("/api/scenes/{slug}/questions/{qid}/answer")
    def answer(slug: str, qid: str, body: dict = Body(...)):
        st = state(slug)

        def text_fn(text, q):
            blocks = [q["context"].get("finding", {}).get("component")] if q.get("context", {}).get("finding") else None
            from src.agent.evaluate import COMPONENT_BLOCK
            blocks = [COMPONENT_BLOCK.get(b, b) for b in blocks] if blocks else None

            def work(job, emit):
                return look_mod.text_round(round_ctx(slug), text, emit=emit, blocks=blocks)["id"]
            return jobs.submit("round", slug=slug, lane="cpu", fn=work, title=f"text · {slug}", estimate_s=10).public()
        try:
            with S._SCENE_LOCK:
                S.use_scene(slug)
                return questions_mod.answer(st, qid, body.get("choice"), body.get("text"),
                                            submit_fn=lambda b: submit_job(b, internal=True), text_fn=text_fn)
        except StudioError as e:
            raise HTTPException(409, str(e))

    @app.get("/api/scenes/{slug}/audio")
    def audio(slug: str):
        state(slug)
        return S.audio_measures(scenes_root, slug) or {}

    @app.post("/api/scenes/{slug}/render-request")
    def render_request(slug: str, body: dict = Body(default={})):
        """The final render is long and uses the GPU: it becomes a question with the estimate and waits for the user."""
        st = state(slug)
        if any(q.get("status") == "open" and q.get("context", {}).get("render") for q in st.questions()):
            raise HTTPException(409, "a render question is already open")
        q = questions_mod.ask_gpu(st, "render", estimate(scenes_root, slug, "render"))
        st.append("questions.jsonl", {"id": q["id"], "context": {**q["context"], "render": True}})
        return q

    @app.post("/api/scenes/{slug}/deliver-request")
    def deliver_request(slug: str):
        st = state(slug)
        open_ = [q for q in st.questions() if q.get("status") == "open"]
        if any(q.get("context", {}).get("deliver") for q in open_):
            raise HTTPException(409, "a delivery question is already open")
        q = questions_mod.ask_deliver(st, estimate(scenes_root, slug, "post"))
        return q

    # ------------------------------------------------------------------ rounds of proposals
    def round_ctx(slug):
        st = state(slug)
        info = S.summary(scenes_root, slug)
        return {"st": st, "scenes_root": scenes_root, "root": ROOT, "info": info, "plan_fn": plan_fn}

    def plan_fn(slug, patch):
        with S._SCENE_LOCK:
            from src.agent.patch import plan_change
            if not S.use_scene(slug):
                raise RuntimeError(f"the engine does not know the scene {slug}")
            return plan_change(slug, patch)

    @app.post("/api/scenes/{slug}/fork")
    def fork(slug: str):
        state(slug)
        return {"slug": S.fork(scenes_root, slug)}

    @app.get("/api/scenes/{slug}/rounds")
    def rounds(slug: str):
        return [{k: r[k] for k in ("id", "stage", "action", "created", "head")} | {"n": len(r["proposals"])}
                for r in rounds_mod.list_rounds(state(slug))]

    @app.get("/api/scenes/{slug}/rounds/{rid}")
    def get_round(slug: str, rid: str):
        try:
            return rounds_mod.load_round(state(slug), rid)
        except StudioError as e:
            raise HTTPException(404, str(e))

    @app.post("/api/scenes/{slug}/rounds")
    def new_round(slug: str, body: dict = Body(...)):
        stage, action = body.get("stage", "look"), body.get("action", "start")
        if stage != "look" and stage not in STAGE_MODS:
            raise HTTPException(400, f"stage {stage!r} has no rounds; one of {['look', *STAGE_MODS]}")
        state(slug)
        kw = {k: body[k] for k in ("of", "n", "seed", "axis") if body.get(k) is not None}
        if body.get("mix"):
            kw["mix"] = tuple(int(i) for i in body["mix"])

        def work(job, emit):
            ctx = round_ctx(slug)
            try:
                if action == "text":
                    return look_mod.text_round(ctx, str(body.get("text", "")), emit=emit, blocks=STAGE_BLOCKS[stage])["id"]
                if stage == "look":
                    return look_mod.propose(ctx, action, emit=emit, **kw)["id"]
                return engine_mod.propose(ctx, STAGE_MODS[stage], action, emit=emit, plan_fn=plan_fn, **kw)["id"]
            except rounds_mod.Incompatible as e:
                raise RuntimeError(str(e))
        lane = "gpu" if stage in GPU_STAGES else "cpu"
        return jobs.submit("round", slug=slug, lane=lane, fn=work, title=f"{stage} · {action} · {slug}",
                           estimate_s=10 if lane == "cpu" else 90).public()

    @app.post("/api/scenes/{slug}/rounds/{rid}/choose")
    def choose(slug: str, rid: str, body: dict = Body(...)):
        st = state(slug)
        if st.read_only:
            raise HTTPException(409, {"read_only": True, "why": "this scene is read-only; fork it first"})
        try:
            rnd = rounds_mod.load_round(st, rid)
            prop = rnd["proposals"][int(body["n"]) - 1]
            if prop.get("needs_render") and not body.get("confirm"):
                raise HTTPException(409, {"needs_confirm": True, "cost": prop.get("cost"),
                                          "why": "this change redoes the render"})
            with S._SCENE_LOCK:
                S.use_scene(slug)
                node = st.commit(rnd["stage"], prop["title"], prop["patch"], by=prop["by"].get("model") or prop["by"]["kind"],
                                 round_id=rid, proposal=int(body["n"]), cost=prop.get("cost"))
                taste_bridge.record_choice(rnd, int(body["n"]))
                return node
        except StudioError as e:
            raise HTTPException(409, str(e))
        except (IndexError, KeyError):
            raise HTTPException(404, "no such proposal")

    # ------------------------------------------------------------------ taste memory (agent G's src/taste)
    @app.get("/api/taste")
    def taste():
        m = taste_bridge.memory()
        return {**m.explain(top=15), "markdown": m.markdown()}

    @app.post("/api/taste/forget")
    def taste_forget(body: dict = Body(default={})):
        m = taste_bridge.memory()
        n = m.forget(feature=body.get("feature"), prefix=body.get("prefix"))
        m.save()
        return {"forgotten": n}

    @app.post("/api/taste/enabled")
    def taste_enabled(body: dict = Body(...)):
        m = taste_bridge.memory()
        m.enabled = bool(body.get("enabled"))
        m.save()
        return {"enabled": m.enabled}

    @app.post("/api/taste/weight")
    def taste_weight(body: dict = Body(...)):
        m = taste_bridge.memory()
        m.set_weight(str(body["feature"]), float(body["weight"]))
        m.save()
        return {"ok": True}

    # ------------------------------------------------------------------ jobs
    @app.get("/api/jobs")
    def list_jobs():
        return jobs.list()

    def submit_job(body: dict, internal: bool = False):
        kind, slug = body.get("kind"), body.get("slug")
        if kind not in CLI_JOBS:
            raise HTTPException(400, f"unknown job kind {kind!r}; one of {sorted(CLI_JOBS)}")
        st = state(slug)
        lane, base = CLI_JOBS[kind]
        frames = body.get("frames")
        spec = None
        if frames:
            spec = ",".join(str(int(f)) for f in frames) if isinstance(frames, list) else str(frames)
            if not all(c.isdigit() or c in ",-" for c in spec):
                raise HTTPException(400, "frames: digits, commas and dashes only")
        n = len(spec.split(",")) if spec else None
        est = estimate(scenes_root, slug, kind, n)
        if n is None and kind in ("render", "post"):            # the whole film: the progress bar needs the count
            try:
                n = int(json.loads((scenes_root / slug / "scene.json").read_text())["output"]["frames"])
            except (OSError, KeyError, ValueError):
                n = None
        if kind == "deliver":
            blocked = questions_mod.blockers(st, "deliver")
            if blocked:
                raise HTTPException(409, {"blocked_by": [q["id"] for q in blocked],
                                          "why": "unanswered questions block the delivery"})
        if kind in NEEDS_CONFIRM and not body.get("confirm"):
            raise HTTPException(409, {"needs_confirm": True, "kind": kind, "estimate_s": est,
                                      "why": "long or final; confirm with the estimate"})
        argv = [sys.executable, "-m", "src.cli", *base, slug]
        if kind == "audio":                                      # the engine's own synth, into the scene's previews
            out = scenes_root / slug / "previews" / "audio_preview.wav"
            out.parent.mkdir(parents=True, exist_ok=True)
            argv = [sys.executable, "-m", "src.audio.synth", "--out", str(out)]
        if spec and kind in ("frame", "render", "post"):
            argv += ["--frames", spec]
        if kind == "frame" and body.get("stage") in ("viewport", "blocking", "final"):
            argv += ["--stage", body["stage"]]
        after = None
        if kind == "evaluate":                                    # the findings become questions before the job reads "done"
            def after(job, st=st):
                got = questions_mod.latest_evaluation(st.root)
                if got:
                    questions_mod.ingest_evaluation(st, got[0], got[1], plan_fn=plan_fn)
        job = jobs.submit(kind, slug=slug, lane=lane, argv=argv, estimate_s=est, title=f"{kind} {slug}", total=n, after=after)
        return job.public()

    @app.post("/api/jobs")
    def submit(body: dict = Body(...)):
        return submit_job(body)

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        if job_id not in jobs.jobs:
            raise HTTPException(404, "unknown job")
        return jobs.cancel(job_id).public()

    @app.get("/api/events")
    def events():
        q = bus.subscribe()

        def gen():
            try:
                yield "retry: 2000\n\n"
                while True:
                    try:
                        ev = q.get(timeout=15)
                        yield f"data: {json.dumps(ev)}\n\n"
                    except Exception:                                 # noqa: BLE001 - queue.Empty: heartbeat
                        yield ": keep-alive\n\n"
            finally:
                bus.unsubscribe(q)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    from src.studio import drafts_api, intent_api
    drafts_api.register(app, scenes_root, jobs, ROOT)
    intent_api.register(app, scenes_root, state, plan_fn, S.use_scene)

    if WEB.exists():
        app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
