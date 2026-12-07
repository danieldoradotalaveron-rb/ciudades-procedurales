"""G3: the lexicon is well-formed, only names things that exist, and docs/LEXICO.md is generated from it."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.grammar import lexicon as L
from src.grammar.catalogue import PRESETS, ROOT, catalogue
from src.grammar.intent import Intent
from src.grammar.validate import validate

LEX = L.load_lexicon()
TERMS = LEX["terms"]
PENDING_KITS = {"cathedral", "brutalist_block", "industrial_plant", "tower", "ruin_field"}
SCENE_KEYS = {
    "grading.exposure", "grading.saturation", "grading.contrast", "grading.vignette", "grading.shadow_lift",
    "grading.warm_bias", "grading.bloom_amount", "grading.halation_amount", "grading.s_curve",
    "atmosphere.haze_density", "atmosphere.ash_density", "atmosphere.ember_density", "smoke.density",
    "fires.global_intensity", "weather.rain_strength", "camera.drama.dolly_m", "camera.drama.crane_m",
    "camera.drama.lateral_m", "camera.drama.shake.pos_m", "pixel_art.palette_size", "planes.density",
}
INTENT_KEYS = {
    "style.look", "style.atmosphere", "style.render", "style.light", "motion.pace", "motion.camera_moves",
    "motion.behaviours", "world.damage", "world.water", "world.landmark.family", "world.landmark.traits",
    "world.landmark.interior", "axes.narrative", "axes.structural", "composition.focus", "composition.framing",
    "composition.horizon",
}


def test_size_and_unique_ids():
    ids = [t["id"] for t in TERMS]
    assert len(ids) >= 40 and len(ids) == len(set(ids))


def test_every_term_is_complete_and_multi_dimensional():
    for t in TERMS:
        assert t["es"] and t["en"] and t["desc"], t["id"]
        assert t["effects"]["intent"] or t["effects"]["scene"], t["id"]
    multi = [t for t in TERMS if len(t["effects"]["intent"]) + len(t["effects"]["scene"]) >= 3]
    assert len(multi) >= 35          # most terms move several parameters at once


def test_effects_reference_real_things():
    cat = catalogue()
    ids = {t["id"] for t in TERMS}
    for t in TERMS:
        e = t["effects"]
        assert set(e["scene"]) <= SCENE_KEYS, (t["id"], set(e["scene"]) - SCENE_KEYS)
        assert set(e["intent"]) <= INTENT_KEYS, (t["id"], set(e["intent"]) - INTENT_KEYS)
        for op in e["scene"].values():
            assert set(op) <= {"mul", "add", "set"} and op, t["id"]
        for path, v in e["intent"].items():
            for c in (v["prefer"] if isinstance(v, dict) else []):
                kind = {"style.look": "look", "style.atmosphere": "atmosphere"}.get(path)
                if kind:
                    assert c in cat[kind], (t["id"], c)
        if "style.render" in e["intent"]:
            assert e["intent"]["style.render"] in ("pixel", "mono", "halftone", "plain")
        for name in e.get("events", {}).get("prefer", []) + e.get("events", {}).get("avoid", []):
            assert name in cat["event"], (t["id"], name)
        for p in e.get("props", []):
            if p["kind"] == "kit":
                assert p["id"] in PENDING_KITS | cat["kit"]
            elif p["kind"] == "layer":
                assert p["id"] in cat["layer"]
            elif p["kind"] == "detail":
                assert (PRESETS / "details" / p["id"] / f"{p['preset']}.json").exists(), (t["id"], p)
            elif p["kind"] == "people":
                assert (PRESETS / "people" / p["id"] / f"{p['preset']}.json").exists(), (t["id"], p)
        for c in t["conflicts"]:
            assert c in ids


def test_conflicts_are_symmetric():
    by = {t["id"]: set(t["conflicts"]) for t in TERMS}
    asym = [(a, b) for a, cs in by.items() for b in cs if a not in by[b]]
    assert not asym, asym


def test_no_word_belongs_to_two_terms():
    seen = {}
    for t in TERMS:
        for w in t["es"] + t["en"]:
            k = L.norm(w)
            assert seen.setdefault(k, t["id"]) == t["id"], (w, seen[k], t["id"])


def test_find_terms_accents_and_longest_match():
    ids = [h["id"] for h in L.find_terms("Una catedral brutalista, abandonada y parcialmente SUMERGIDA, con luz rojiza")]
    assert ids == ["brutalist", "abandoned", "flooded", "reddish"]
    assert [h["id"] for h in L.find_terms("la hora dorada")] == ["golden"]
    assert [h["id"] for h in L.find_terms("una camara que desciende")] == ["descending"]
    assert [h["id"] for h in L.find_terms("una camara que desciendo")] == []      # only the listed forms
    assert [h["id"] for h in L.find_terms("descenso lento, en ruinas")] == ["descending", "slow", "ruined"]


def test_resolve_is_deterministic_and_order_free():
    a = L.resolve(["melancholic", "foggy", "cold"])
    b = L.resolve(["cold", "melancholic", "foggy", "cold"])
    assert a == b
    assert a["intent"]["motion.pace"][0][0] == "slow"
    assert a["scene"]["atmosphere.haze_density"]["mul"] > 2.0
    assert a["scene"]["grading.warm_bias"]["add"] < 0


def test_strength_scales_effects_and_caps_hold():
    weak = L.resolve(["foggy"], {"foggy": 0.5})["scene"]["atmosphere.haze_density"]["mul"]
    full = L.resolve(["foggy"])["scene"]["atmosphere.haze_density"]["mul"]
    assert 1.0 < weak < full
    many = L.resolve(["foggy", "oppressive", "claustrophobic", "dusty", "bleak", "eerie", "smoky"])
    assert many["scene"]["atmosphere.haze_density"]["mul"] <= L.MUL_RANGE[1]


def test_conflicts_and_event_avoid_win():
    r = L.resolve(["serene", "frantic"])
    assert ["frantic", "serene"] in r["conflicts"]
    r = L.resolve(["catastrophic", "serene"])
    assert "facade_collapse" not in r["events"]["prefer"] and "facade_collapse" in r["events"]["avoid"]


def test_lexicon_intent_values_pass_the_intent_validator():
    for t in TERMS:
        e = t["effects"]["intent"]
        d = {"prompt": f"termino {t['id']}"}
        if "motion.pace" in e:
            d.setdefault("motion", {})["pace"] = e["motion.pace"]
        if "style.render" in e:
            d.setdefault("style", {})["render"] = e["style.render"]
        if "world.damage" in e:
            d.setdefault("world", {})["damage"] = e["world.damage"]
        if "world.water" in e:
            d.setdefault("world", {})["water"] = e["world.water"]
        Intent.model_validate(d)


def test_doc_is_in_sync():
    assert (ROOT / "docs" / "LEXICO.md").read_text(encoding="utf-8") == L.render_doc()
