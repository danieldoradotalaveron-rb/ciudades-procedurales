"""G4: intent -> scene patch, on the six G1 prompts. No GPU, no network: the patch is applied to a created scene and validated."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from src.grammar import Intent, compose
from src.grammar.catalogue import catalogue
from src.grammar.compose import apply_patch_to, complete

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / "data"
FILES = sorted(DATA.glob("intent_*.json"))
BASE_DIR = ROOT / "scenes" / "barcelona-sagrada"


@pytest.fixture(scope="module")
def base():
    return json.loads((BASE_DIR / "scene.json").read_text())


def digest(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True).encode()).hexdigest()


def test_six_prompts_present():
    assert len(FILES) == 6


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_patch_applies_and_validates(path, base):
    from src.agent.patch import validate_raw
    c = compose(json.loads(path.read_text()), base)
    raw = apply_patch_to(base, c.patch)
    assert validate_raw(raw, BASE_DIR) == []
    assert c.report.ok
    assert "seed" in c.patch and "extends" in c.patch
    assert c.patch["extends"][0].startswith("looks/")
    assert 0 < len([e for e in c.explanation if e["status"] == "ok"])


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_deterministic(path, base):
    a, b = compose(json.loads(path.read_text()), base), compose(json.loads(path.read_text()), base)
    assert digest(a.patch) == digest(b.patch) and a.explanation == b.explanation


def test_the_six_scenes_are_conceptually_different(base):
    comps = [compose(json.loads(p.read_text()), base) for p in FILES]
    sig = lambda c: (c.intent.style.look, c.intent.style.atmosphere, (c.patch.get("landmarks") or [{}])[0].get("preset", "").split("/")[0] or
                     (c.patch.get("landmarks") or [{}])[0].get("type"), c.intent.axes.narrative)
    assert len({sig(c) for c in comps}) == 6
    assert len({digest(c.patch) for c in comps}) == 6
    assert len({c.intent.style.look for c in comps}) >= 4


def test_p1_uses_what_the_prompt_asked(base):
    c = compose(json.loads((DATA / "intent_p1_cathedral.json").read_text()), base)
    assert c.intent.style.look == "collapse-noir-pixel" and c.intent.style.atmosphere == "reddish_haze"
    lm = c.patch["landmarks"][0]
    assert lm["type"] == "kit" and lm["preset"] == "cathedral/brutalist_slab_nave"
    assert "drones" in c.patch["layers"] and "dieselpunk" not in c.patch["layers"]
    assert c.patch["camera"]["rig"]["use"] == "move" and c.patch["camera"]["rig"]["dz_m"] < 0
    groups = [g["generator"] for g in c.patch["details"]["groups"]]
    assert "kit:industrial_plant" in groups
    missing = [e["asked"] for e in c.explanation if e["status"] == "missing"]
    assert any("enter_interior" in m for m in missing)                         # said honestly, not hidden
    assert any(e["asked"] == "comportamiento «inspect»" and e["status"] == "approximate" for e in c.explanation)


def test_unrepresentable_requests_are_reported(base):
    c = compose(json.loads((DATA / "intent_p4_harbour.json").read_text()), base)
    assert c.patch["pixel_art"]["style"] == {"kind": "mono"}
    assert any("render mono" in e["asked"] and e["status"] == "ok" for e in c.explanation)
    from src.grammar.parse import parse_text
    c2 = compose(parse_text(json.loads((DATA / "intent_p4_harbour.json").read_text())["prompt"]), base)         # "una grúa que gira"
    assert any("rotate" in e["asked"] and e["status"] == "approximate" for e in c2.explanation)
    c = compose(json.loads((DATA / "intent_p5_towers.json").read_text()), base)
    assert any("puente cortado" in e["asked"] and e["status"] == "missing" for e in c.explanation)
    assert "Qué se entendió" in c.markdown()


def test_user_values_and_locks_beat_the_lexicon(base):
    d = json.loads((DATA / "intent_p1_cathedral.json").read_text())
    d["style"] = {"look": "storm", "atmosphere": "cold_fog"}
    d["world"]["damage"] = 0.2
    d["locks"] = [{"path": "motion.pace"}]
    d["motion"]["pace"] = "tense"
    c = compose(d, base)
    assert c.intent.style.look == "storm" and c.intent.style.atmosphere == "cold_fog"
    assert c.intent.world.damage == 0.2 and c.intent.motion.pace == "tense"
    assert c.patch["extends"][0] == "looks/storm"


def test_must_not_blocks_a_term(base):
    d = {"prompt": "una ciudad rojiza y quemada", "must_not": ["quemado"]}
    it, _, _, ids = complete(Intent.model_validate(d))
    assert "reddish" in ids and "burnt" not in ids


def test_events_stay_inside_the_loop(base):
    for p in FILES:
        c = compose(json.loads(p.read_text()), base)
        for e in c.patch.get("timeline", []):
            assert 0.0 <= e["t_s"] and e["t_s"] + e.get("dur_s", 0.0) <= 15.0 + 1e-6, (p.stem, e["id"])


def test_planes_and_recipes_exist(base):
    cat = catalogue()
    for p in FILES:
        c = compose(json.loads(p.read_text()), base)
        for plane, spec in c.patch.get("planes", {}).items():
            assert spec["recipe"] in cat["plane"] and 0 < spec["density"] <= 1


def test_no_dangling_event_references(base):
    c = compose(json.loads((DATA / "intent_p3_vigil.json").read_text()), base)
    raw = apply_patch_to(base, c.patch)
    ids = {e["id"] for e in raw["timeline"]}
    blob = json.dumps({k: v for k, v in raw.items() if k != "timeline"})
    import re
    for ref in re.findall(r'"event": "([^"]+)"', blob):
        assert ref in ids, ref


def test_minimal_intent_still_composes(base):
    c = compose({"prompt": "una ciudad quieta"}, base)
    assert c.patch["extends"][0] == "looks/collapse-noir-pixel"


def test_base_scene_is_not_mutated(base):
    before = copy.deepcopy(base)
    compose(json.loads((DATA / "intent_p1_cathedral.json").read_text()), base)
    assert base == before
