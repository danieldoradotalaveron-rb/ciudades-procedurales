"""The intent editor's routes (agent G's grammar behind them): what the studio understood of a sentence, the intent that
results (six dimensions, adjectives, locks, references), what it can and cannot draw, and the patch it would apply.
``scenes/<slug>/intent.json`` is the document; scene.json is derived from it by `compose`, never edited by hand."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from fastapi import Body, FastAPI, HTTPException

from src.studio import scenes as S
from src.studio import taste_bridge
from src.studio.state import SceneState, StudioError


def register(app: FastAPI, scenes_root: Path, state: Callable[[str], SceneState], plan_fn: Callable, use_scene: Callable) -> None:
    def raw_scene(slug) -> dict:
        return json.loads((scenes_root / slug / "scene.json").read_text())

    def read_intent(slug):
        from src.grammar.intent import Intent
        f = scenes_root / slug / "intent.json"
        return Intent.model_validate_json(f.read_text(encoding="utf-8")) if f.exists() else None

    def report_of(intent):
        from src.grammar.validate import validate
        return validate(intent).as_dict()

    def explained(comp, slug, cost=True):
        out = {"patch": comp.patch, "explanation": comp.explanation, "markdown": comp.markdown(), "report": comp.report.as_dict(),
               "terms": comp.terms, "intent": comp.intent.canonical()}
        if cost and comp.patch:
            try:
                p = plan_fn(slug, comp.patch)
                out["cost"] = {"stages": p["stages"], "frames": p["frames"], "seconds": p["seconds"]}
            except Exception as e:                                           # noqa: BLE001
                out["cost"] = {"error": f"{type(e).__name__}: {e}"}
        return out

    @app.get("/api/scenes/{slug}/intent")
    def get_intent(slug: str):
        state(slug)
        it = read_intent(slug)
        return {"intent": it.canonical() if it else None, "report": report_of(it) if it else None,
                "read_only": state(slug).read_only}

    @app.post("/api/scenes/{slug}/intent/parse")
    def parse(slug: str, body: dict = Body(...)):
        """A sentence -> an intent, with the evidence («this word → this piece») and the clauses nothing recognised."""
        state(slug)
        text = str(body.get("text", "")).strip()
        if len(text) < 3:
            raise HTTPException(400, "write a sentence")
        from src.grammar.model_parse import parse_prompt
        parsed, info = parse_prompt(text, int(body.get("seed", 1)), use_model=body.get("model", "auto"))
        return {"intent": parsed.intent.canonical(), "evidence": parsed.evidence, "leftovers": parsed.leftovers, "info": info,
                "report": report_of(parsed.intent)}

    @app.post("/api/scenes/{slug}/intent/check")
    def check(slug: str, body: dict = Body(...)):
        from src.grammar.intent import Intent
        state(slug)
        try:
            it = Intent.model_validate(body["intent"])
        except Exception as e:                                               # noqa: BLE001 - pydantic's message is the answer
            raise HTTPException(422, str(e)[:600])
        return report_of(it)

    @app.post("/api/scenes/{slug}/intent/compose")
    def compose_(slug: str, body: dict = Body(...)):
        """What the scene would become: the patch, an explanation per piece (ok / approximate / missing) and its cost."""
        from src.grammar.compose import compose
        from src.grammar.intent import Intent
        state(slug)
        try:
            it = Intent.model_validate(body["intent"])
        except Exception as e:                                               # noqa: BLE001
            raise HTTPException(422, str(e)[:600])
        mem = taste_bridge.memory()
        with S._SCENE_LOCK:
            comp = compose(it, raw_scene(slug), taste=mem if mem.enabled else None, keep_hero=bool(body.get("keep_hero", True)))
            return explained(comp, slug)

    @app.post("/api/scenes/{slug}/intent/apply")
    def apply(slug: str, body: dict = Body(...)):
        """Save intent.json and apply what it composes to as one decision of the tree (only once the user says so)."""
        from src.grammar.compose import compose
        from src.grammar.intent import Intent
        from src.grammar.validate import locked_violations
        st = state(slug)
        if st.read_only:
            raise HTTPException(409, {"read_only": True, "why": "this scene is read-only; fork it first"})
        try:
            it = Intent.model_validate(body["intent"])
        except Exception as e:                                               # noqa: BLE001
            raise HTTPException(422, str(e)[:600])
        before = read_intent(slug)
        if before is not None:
            broken = locked_violations(before, it)
            if broken:
                raise HTTPException(409, {"why": "these locked paths changed: " + ", ".join(broken), "locked": broken})
        with S._SCENE_LOCK:
            use_scene(slug)
            comp = compose(it, raw_scene(slug), keep_hero=bool(body.get("keep_hero", True)))
            if not comp.report.ok:
                raise HTTPException(409, {"why": "the intent has errors", "report": comp.report.as_dict()})
            cost = explained(comp, slug).get("cost")
            if cost and "render" in cost.get("stages", []) and not body.get("confirm"):
                raise HTTPException(409, {"needs_confirm": True, "cost": cost, "why": "this change redoes the render"})
            try:
                node = st.commit("intent", (it.prompt[:50] or "intent"), comp.patch, by="user", intent=it.canonical(), cost=cost)
            except StudioError as e:
                raise HTTPException(409, {"why": str(e)})
            (scenes_root / slug / "intent.json").write_text(it.model_dump_json(indent=2) + "\n", encoding="utf-8")
            return {"node": node, "explanation": comp.explanation, "markdown": comp.markdown()}
