"""G2: intent schema, compatibility rules, explanations and alternatives, locks. No GPU."""
from __future__ import annotations

import copy
import json

import pytest
from pydantic import ValidationError

from src.grammar import Intent, validate
from src.grammar.catalogue import catalogue
from src.grammar.validate import load_compat, locked_violations, capability_status

P1 = {
    "prompt": "Una catedral brutalista abandonada, parcialmente sumergida, rodeada de estructuras industriales oxidadas.",
    "adjectives": ["abandonada", "oxidada"],
    "axes": {"structural": "industrial_complex", "aesthetic": "pixel_noir", "narrative": "aftermath"},
    "world": {"landmark": {"family": "spire_cluster", "traits": ["brutalist"], "interior": False}, "water": "partial", "damage": 0.6},
    "props": [{"kind": "layer", "id": "drones"}],
    "style": {"look": "collapse-noir-pixel", "atmosphere": "reddish_haze", "render": "pixel", "light": ["reddish"]},
    "motion": {"camera_moves": ["descend"], "pace": "slow", "behaviours": ["inspect"]},
}


def codes(rep):
    return {i.code for i in rep.issues}


def test_minimal_intent_is_valid_and_clean():
    rep = validate({"prompt": "una ciudad quieta"})
    assert rep.ok and not rep.issues


def test_schema_is_strict():
    with pytest.raises(ValidationError):
        Intent.model_validate({"prompt": "x y z", "bogus": 1})
    with pytest.raises(ValidationError):
        Intent.model_validate({"prompt": "x y z", "world": {"damage": 1.5}})
    with pytest.raises(ValidationError):
        Intent.model_validate({"prompt": "ab"})


def test_canonical_roundtrip_is_deterministic():
    a = Intent.model_validate(P1).canonical()
    b = Intent.model_validate(json.loads(json.dumps(a))).canonical()
    assert a == b
    assert json.dumps(a, sort_keys=True) == json.dumps(Intent.model_validate(P1).canonical(), sort_keys=True)


def test_p1_is_accepted_with_warnings_and_owners():
    rep = validate(P1)
    assert rep.ok, rep.render()
    c = codes(rep)
    assert {"inspect_representable", "submerged_needs_water"} <= c
    assert "descend_rig" not in c                      # A delivered the descend rig: no longer a gap
    owners = {i.owner for i in rep.warnings}
    assert "A" in owners
    assert "inspect_representable" in {i.code for i in rep.warnings}


def test_unknown_names_get_alternatives():
    d = copy.deepcopy(P1)
    d["style"]["look"] = "collapse-noir-pixl"
    d["events"] = [{"recipe": "facade_colapse"}]
    rep = validate(d)
    errs = {i.path: i for i in rep.errors}
    assert "collapse-noir-pixel" in {a["value"] for a in errs["style.look"].alternatives}
    assert "facade_collapse" in {a["value"] for a in errs["events[0].recipe"].alternatives}
    assert not rep.ok


def test_interior_conflict_and_alternatives():
    d = {"prompt": "entrar en la torre", "world": {"landmark": {"family": "lattice_tower", "interior": True}},
         "motion": {"camera_moves": ["enter_interior"]}}
    rep = validate(d)
    assert "interior_needs_family_with_interior" in {i.code for i in rep.errors}
    alt = next(i for i in rep.errors if i.code == "interior_needs_family_with_interior").alternatives
    assert {"cathedral", "brutalist_block"} <= {a["value"] for a in alt}


def test_enter_interior_without_interior():
    rep = validate({"prompt": "entrar sin interior", "motion": {"camera_moves": ["enter_interior"]}})
    assert "enter_interior_needs_interior" in {i.code for i in rep.errors}


def test_inspect_needs_drones():
    rep = validate({"prompt": "inspeccion sin nadie", "motion": {"behaviours": ["inspect"]}})
    assert "inspect_needs_drones" in {i.code for i in rep.errors}


def test_contradictions_in_the_intent():
    rep = validate({"prompt": "contradictorio", "must_have": ["drones"], "must_not": ["drones"]})
    assert "must_conflict" in codes(rep)
    rep = validate({"prompt": "contradictorio", "props": [{"kind": "layer", "id": "drones"}], "must_not": ["drones"]})
    assert "forbidden_present" in codes(rep)


def test_narrative_vs_events():
    rep = validate({"prompt": "calma y derrumbe", "axes": {"narrative": "calm"}, "events": [{"recipe": "facade_collapse"}]})
    assert "calm_vs_catastrophe_events" in {i.code for i in rep.errors}


def test_alt_render_is_a_warning_not_a_rejection():
    rep = validate({"prompt": "todo en monocromo", "style": {"render": "mono"}})
    assert rep.ok and "alt_render_representable" not in codes(rep)          # A delivered pixel_art.style: nothing left to warn about
    rep = validate({"prompt": "interiores", "world": {"landmark": {"interior": True}}})
    assert rep.ok and "interior_view_unavailable" in codes(rep)


def test_pace_still_conflicts_with_moves():
    rep = validate({"prompt": "quieto pero se mueve", "motion": {"pace": "still", "camera_moves": ["orbit"]}})
    assert "still_vs_moves" in {i.code for i in rep.errors}


def test_locks():
    base = Intent.model_validate({**P1, "locks": [{"path": "style.look"}, {"path": "world.landmark.family"}]})
    changed = base.model_copy(deep=True)
    changed.style.look = "storm"
    assert locked_violations(base, changed) == ["style.look"]
    assert locked_violations(base, base) == []
    dropped = base.model_copy(update={"locks": []})
    assert "locks" in locked_violations(base, dropped)
    rep = validate({"prompt": "candado vacío", "locks": [{"path": "style.atmosphere"}]})
    assert "lock_empty" in codes(rep)


def test_compat_data_is_well_formed():
    compat = load_compat()
    cat = catalogue()
    ids = [r["id"] for r in compat["rules"]]
    assert len(ids) == len(set(ids))
    for r in compat["rules"]:
        assert r["kind"] in ("conflict", "requires") and r["when"] and r["message"]
        for need in r.get("needs", []):
            assert need in compat["capabilities"], r["id"]
            assert capability_status(need, compat, cat)["status"] in ("available", "approximate", "pending")
        if r["kind"] == "conflict":
            assert r.get("alternatives"), f"{r['id']} needs alternatives"
    for fam in compat["family_tags"]:
        assert fam in cat["landmark"] or fam in {"cathedral", "brutalist_block", "industrial_plant", "tower", "ruin_field"}


def test_catalogue_comes_from_registries():
    cat = catalogue()
    assert "collapse-noir-pixel" in cat["look"] and "orbit_pivot" in cat["rig"] and "drones" in cat["layer"]
    assert "spire_cluster" in cat["landmark"] and "facade_collapse" in cat["event"]
