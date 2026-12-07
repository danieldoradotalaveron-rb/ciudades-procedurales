"""HTTP routes for drafts (a video that does not exist yet): /api/drafts/..."""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

from src.studio import drafts as D
from src.studio import rounds as rounds_mod
from src.studio import taste_bridge
from src.studio.jobs import JobQueue
from src.studio.rounds import draft_stages, engine as engine_mod
from src.studio.state import StudioError


def register(app: FastAPI, scenes_root: Path, jobs: JobQueue, root: Path) -> None:
    def draft(slug) -> D.Draft:
        d = D.Draft(scenes_root, slug)
        if not (d.root / "draft.json").exists():
            raise HTTPException(404, f"unknown draft {slug}")
        return d

    @app.get("/api/drafts")
    def list_drafts():
        return D.list_drafts(scenes_root)

    @app.post("/api/drafts")
    def create(body: dict = Body(...)):
        try:
            d = D.Draft.create(scenes_root, str(body.get("slug", "")), str(body.get("prompt", "")))
        except StudioError as e:
            raise HTTPException(409, str(e))
        return d.doc()

    @app.get("/api/drafts/{slug}")
    def get(slug: str):
        d = draft(slug)
        return {**d.doc(), "keys": [p.name for p in d.key_files()], "tree": d.tree(),
                "rounds": [{k: r[k] for k in ("id", "stage", "action")} for r in rounds_mod.list_rounds(d)]}

    @app.post("/api/drafts/{slug}/set")
    def set_fields(slug: str, body: dict = Body(...)):
        d = draft(slug)
        patch = {}
        if "place_query" in body:
            patch["choices"] = {"place_query": str(body["place_query"])}
        for k, allowed in (("tone", ("melancholic", "tense", "epic", "calm")), ("progression", ("approach", "pull_back", "hold")),
                           ("view", ("elevation", "perspective"))):
            if body.get(k):
                if body[k] not in allowed:
                    raise HTTPException(400, f"{k}: one of {allowed}")
                patch.setdefault("choices", {})[k] = body[k]
        if "times" in body:
            t = [float(x) for x in body["times"]]
            if len(t) != 3:
                raise HTTPException(400, "three key times")
            patch["times"] = t
        d.apply_choices(slug, patch)
        return d.doc()

    @app.put("/api/drafts/{slug}/keys/{n}")
    async def put_key(slug: str, n: int, request: Request):
        d = draft(slug)
        try:
            d.set_key(n, await request.body())
        except StudioError as e:
            raise HTTPException(400, str(e))
        return {"keys": [p.name for p in d.key_files()]}

    @app.get("/api/drafts/{slug}/file")
    def file(slug: str, path: str):
        d = draft(slug)
        p = (d.root / path).resolve()
        if not p.is_file() or d.root.resolve() not in p.parents:
            raise HTTPException(404, "no such file")
        return FileResponse(p)

    @app.get("/api/drafts/{slug}/rounds")
    def rounds(slug: str):
        return [{k: r[k] for k in ("id", "stage", "action", "created", "head")} | {"n": len(r["proposals"])}
                for r in rounds_mod.list_rounds(draft(slug))]

    @app.get("/api/drafts/{slug}/rounds/{rid}")
    def get_round(slug: str, rid: str):
        try:
            return rounds_mod.load_round(draft(slug), rid)
        except StudioError as e:
            raise HTTPException(404, str(e))

    @app.post("/api/drafts/{slug}/rounds")
    def new_round(slug: str, body: dict = Body(...)):
        stage, action = body.get("stage"), body.get("action", "start")
        if stage not in draft_stages.STAGES:
            raise HTTPException(400, f"one of {sorted(draft_stages.STAGES)}")
        d = draft(slug)
        kw = {k: body[k] for k in ("of", "n", "seed") if body.get(k) is not None}
        if body.get("mix"):
            kw["mix"] = tuple(int(i) for i in body["mix"])

        def work(job, emit):
            ctx = {"st": D.Draft(scenes_root, slug), "scenes_root": scenes_root, "root": root, "info": {}}
            try:
                return engine_mod.propose(ctx, draft_stages.STAGES[stage], action, emit=emit, **kw)["id"]
            except rounds_mod.Incompatible as e:
                raise RuntimeError(str(e))
        return jobs.submit("round", slug=None, lane="cpu", fn=work, title=f"{stage} · {action} · {slug}", estimate_s=5).public()

    @app.post("/api/drafts/{slug}/rounds/{rid}/choose")
    def choose(slug: str, rid: str, body: dict = Body(...)):
        d = draft(slug)
        try:
            rnd = rounds_mod.load_round(d, rid)
            prop = rnd["proposals"][int(body["n"]) - 1]
            node = d.commit(rnd["stage"], prop["title"], prop["patch"], by=prop["by"]["kind"], round_id=rid,
                            proposal=int(body["n"]))
            taste_bridge.record_choice(rnd, int(body["n"]))
            if rnd["stage"] == "keys":                              # only now does the chosen set become the draft's keys
                import shutil
                for i, t in enumerate(prop["thumbs"], 1):
                    shutil.copy(d.root / t, d.root / "keys" / f"k{i}.png")
            return node
        except StudioError as e:
            raise HTTPException(409, str(e))
        except (IndexError, KeyError):
            raise HTTPException(404, "no such proposal")

    @app.post("/api/drafts/{slug}/checkout")
    def checkout(slug: str, body: dict = Body(...)):
        try:
            return draft(slug).checkout(body["id"])
        except StudioError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/drafts/{slug}/create-scene")
    def create_scene(slug: str):
        """Run `cli new` with what was chosen (needs the three keys and the place). The scene appears when it finishes."""
        d = draft(slug)
        try:
            args = d.cli_new_args()
        except StudioError as e:
            raise HTTPException(409, str(e))
        return jobs.submit("new", slug=None, lane="cpu", argv=[sys.executable, "-m", "src.cli", *args],
                           title=f"new scene {slug}", estimate_s=60).public()
