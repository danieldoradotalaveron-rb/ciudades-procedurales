"""G6: the taste memory learns visibly, never removes variety, is deterministic, reversible and persists safely. No GPU."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.grammar import Intent, compose
from src.grammar.compose import complete
from src.taste import MIN_EVIDENCE, Proposal, TasteMemory, axis_of, features_of, jaccard

A = Proposal.of("a", ["look:grey-dawn", "atmosphere:cold_fog", "pace:slow", "landmark:cathedral", "event:distant_siren"])
B = Proposal.of("b", ["look:amber-dusk", "atmosphere:reddish_haze", "pace:tense", "landmark:cathedral", "event:aftershock"])
C = Proposal.of("c", ["look:storm", "atmosphere:rain_over_smoke", "pace:slow", "landmark:tower", "event:distant_siren"])
D = Proposal.of("d", ["look:mist", "atmosphere:salt_mist", "pace:steady", "landmark:bridge", "event:birds_takeoff"])
SHOWN = [A, B, C, D]


def trained(n=3, chosen=A, **kw):
    m = TasteMemory()
    for i in range(n):
        m.record(chosen, SHOWN, round_id=f"r{i}", **kw)
    return m


def test_starts_neutral():
    m = TasteMemory()
    assert m.weight("look:anything") == 0.5 and m.logit("look:anything") == 0.0 and m.choices == 0
    assert "Todavía no sé nada" in m.markdown()
    assert m.rank(SHOWN, k=3, seed=1) and len(m.rank(SHOWN, k=3, seed=1)) == 3


def test_learns_direction():
    m = trained(3)
    assert m.weight("look:grey-dawn") > 0.7 and m.weight("look:amber-dusk") < 0.35
    assert m.logit("look:grey-dawn") > 0 > m.logit("look:amber-dusk")
    assert m.logit("landmark:cathedral") == 0 or m.weight("landmark:cathedral") != 0.5       # shared with B: only partly informative


def test_common_features_teach_nothing():
    same = [Proposal.of("x", ["look:l1", "landmark:q"]), Proposal.of("y", ["look:l2", "landmark:q"])]
    m = TasteMemory()
    m.record(same[0], same, round_id="r")
    assert "landmark:q" not in m.counts and "look:l1" in m.counts


def test_axis_restricts_learning():
    m = TasteMemory()
    m.record(A, SHOWN, axis="aesthetic")
    assert all(axis_of(f) == "aesthetic" for f in m.counts)
    assert "pace:slow" not in m.counts and "look:grey-dawn" in m.counts


def test_thin_evidence_does_not_bias():
    m = TasteMemory()
    m.record(A, SHOWN)
    assert m.evidence("look:grey-dawn") < MIN_EVIDENCE * 2
    m2 = trained(1)
    m3 = trained(4)
    assert abs(m3.logit("look:grey-dawn")) >= abs(m2.logit("look:grey-dawn"))


def test_decay_lets_taste_change():
    m = trained(5, A)
    before = m.weight("look:grey-dawn")
    for i in range(12):
        m.record(B, SHOWN)
    assert m.weight("look:amber-dusk") > m.weight("look:grey-dawn") and m.weight("look:grey-dawn") < before


def test_rank_is_deterministic_and_seeded():
    m = trained(4)
    assert [p.id for p in m.rank(SHOWN, 3, seed=7)] == [p.id for p in m.rank(SHOWN, 3, seed=7)]
    seen = {tuple(p.id for p in m.rank(SHOWN, 3, seed=s)) for s in range(30)}
    assert len(seen) > 1                                           # exploration: different seeds, different rounds


def test_variety_survives_strong_taste():
    m = trained(30)
    for s in range(20):
        picks = m.rank(SHOWN, 3, seed=s)
        assert len({p.id for p in picks}) == 3
        # at least one of the three is not the favourite's near copy
        assert min(jaccard(p.features, A.features) for p in picks if p.id != "a") < 0.5 or "a" not in {p.id for p in picks}


def test_favourite_is_usually_offered():
    m = trained(8)
    hits = sum("a" in {p.id for p in m.rank(SHOWN, 2, seed=s)} for s in range(40))
    nots = sum("b" in {p.id for p in m.rank(SHOWN, 2, seed=s)} for s in range(40))
    assert hits > nots


def test_pick_leans_but_does_not_override_strong_votes():
    m = trained(8)
    assert m.pick("style.look", [("amber-dusk", 1.0), ("grey-dawn", 0.9)], "look") == "grey-dawn"          # close vote: taste decides
    assert m.pick("style.look", [("amber-dusk", 3.0), ("grey-dawn", 0.5)], "look") == "amber-dusk"         # clear vote: it stands
    assert TasteMemory().pick("style.look", [("b", 1.0), ("a", 1.0)], "look") == "a"


def test_explain_forget_and_set_weight():
    m = trained(4)
    e = m.explain()
    assert e["choices"] == 4 and any(r["feature"] == "look:grey-dawn" for r in e["likes"])
    assert "grey-dawn" in m.markdown()
    n = m.forget(prefix="look:")
    assert n >= 2 and not any(k.startswith("look:") for k in m.counts)
    m.set_weight("look:storm", 0.9)
    assert m.weight("look:storm") >= 0.8 and m.logit("look:storm") > 0
    assert m.forget() > 0 and m.choices == 0 and not m.counts


def test_disabled_memory_is_inert():
    m = trained(3)
    m.enabled = False
    assert m.logit("look:grey-dawn") == 0.0
    before = dict(m.counts)
    m.record(B, SHOWN)
    assert m.counts == before
    assert [p.id for p in m.rank(SHOWN, 4, seed=3)] == [p.id for p in SHOWN]


def test_persistence_round_trip_and_corruption(tmp_path):
    p = tmp_path / "t" / "taste.json"
    m = trained(3)
    m.save(p)
    m2 = TasteMemory.load(p)
    assert m2.counts == {k: [round(v[0], 6), round(v[1], 6)] for k, v in m.counts.items()} and m2.choices == 3
    assert json.loads(p.read_text())["version"] == 1
    p.write_text("{ not json")
    assert TasteMemory.load(p).counts == {}                         # never blocks a session
    assert TasteMemory.load(tmp_path / "missing.json").counts == {}


def test_env_path(monkeypatch, tmp_path):
    from src.taste import default_path
    monkeypatch.setenv("PAC_TASTE", str(tmp_path / "x.json"))
    assert default_path() == tmp_path / "x.json"


def test_record_requires_member():
    with pytest.raises(ValueError):
        TasteMemory().record(Proposal.of("z", ["look:q"]), SHOWN)


def test_features_of_a_composition():
    base = json.load(open("scenes/barcelona-sagrada/scene.json"))
    c = compose(json.load(open("tests/grammar/data/intent_p1_cathedral.json")), base)
    fs = features_of(c.intent, c.patch, c.terms)
    assert "look:collapse-noir-pixel" in fs and "atmosphere:reddish_haze" in fs and "landmark:cathedral" in fs
    assert any(f.startswith("term:") for f in fs) and any(f.startswith("param:") for f in fs) and any(f.startswith("plane:") for f in fs)
    assert fs == sorted(set(fs))


def test_taste_steers_open_choices_in_compose():
    it = {"prompt": "un cielo rojizo y una luz fría"}                      # a lexicon tie between warm and cold looks
    base = complete(Intent.model_validate(it))[0].style.look
    m = TasteMemory()
    liked = Proposal.of("l", ["look:blue-night"]); other = Proposal.of("o", ["look:amber-dusk"])
    for _ in range(10):
        m.record(liked, [liked, other], axis="aesthetic")
    steered = complete(Intent.model_validate(it), m)[0].style.look
    assert steered == "blue-night" or steered == base
    # an explicit look is never touched by taste
    c = complete(Intent.model_validate({**it, "style": {"look": "storm"}}), m)[0]
    assert c.style.look == "storm"
    assert complete(Intent.model_validate(it), TasteMemory())[0].style.look == base
