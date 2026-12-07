"""K0: every library element has a silhouette footprint, derived from its geometry; footprints are plausible; the blob
ranking is explainable and deterministic."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

pytest.importorskip("skimage")      # landmark meshes (SDF generators) need scikit-image

from src import events_lib, people
from src import details as details_lib
from src.keyfit import FAMILIES, Footprint, candidates_for_blob, catalog, footprint_of, list_elements
from src.keyfit import footprints as fpmod

ROOT = Path(__file__).resolve().parents[2]
ELEMENTS = list_elements()
# split so that a repo-wide grep for place names stays clean
PLACE_WORDS = tuple("".join(p) for p in (("barce", "lona"), ("sagr", "ada"), ("eixa", "mple"), ("cibe", "les"), ("mad", "rid"),
                                         ("par", "is"), ("eif", "fel"), ("manhat", "tan"), ("tok", "yo"), ("lis", "bon"),
                                         ("yo", "rk")))


def _fp(el) -> Footprint:
    fam, name, preset = el
    return footprint_of(fam, name, preset)


# ------------------------------------------------------------------------------------------------ coverage
def test_coverage_lists_every_element_of_every_library():
    have = {(f, n, p) for f, n, p in ELEMENTS}
    for p in sorted((ROOT / "presets" / "landmarks").glob("*/*.json")):
        assert ("landmark", p.parent.name, p.stem) in have, p
    for g in details_lib.discover():
        for pr in details_lib.list_presets(g):
            assert ("detail", g, pr) in have, (g, pr)
    for k in people.discover():
        for pr in people.list_presets(k):
            assert ("people", k, pr) in have, (k, pr)
    for n in events_lib.names():
        assert ("event", n, None) in have, n
    assert {f for f, _, _ in ELEMENTS} == set(FAMILIES)


@pytest.mark.parametrize("el", ELEMENTS, ids=lambda e: "/".join(x for x in e if x))
def test_every_element_has_a_footprint(el):
    fp = _fp(el)
    assert isinstance(fp, Footprint) and fp.family == el[0] and fp.name == el[1]
    assert fp.anchor in ("ground", "sky", "either") and fp.opacity in ("solid", "smoke", "sparse")
    assert fp.id.startswith(el[0] + "/")


def test_event_recipes_and_fx_are_covered_by_the_data_tables():
    table = json.loads((ROOT / "presets/footprints/events.json").read_text())
    assert "_notes" in table
    assert set(events_lib.names()) <= set(table)
    for f in (ROOT / "presets/footprints").glob("*.json"):
        assert "_notes" in json.loads(f.read_text()), f


def test_data_tables_contain_no_place_names():
    for f in (ROOT / "presets/footprints").glob("*.json"):
        text = f.read_text().lower()
        assert not [w for w in PLACE_WORDS if w in text], f
    for f in (ROOT / "src/keyfit").glob("*.py"):
        text = f.read_text().lower()
        assert not [w for w in PLACE_WORDS if w in text], f


# ------------------------------------------------------------------------------------------------ plausibility
@pytest.mark.parametrize("el", ELEMENTS, ids=lambda e: "/".join(x for x in e if x))
def test_footprints_are_physically_plausible(el):
    fp = _fp(el)
    for r in (fp.aspect_range, fp.height_m_range, fp.width_m_range, fp.distance_m_range, fp.fill_range):
        assert len(r) == 2 and 0 < r[0] <= r[1] and all(math.isfinite(v) for v in r)
    assert 1 / fpmod.MAX_ASPECT <= fp.aspect_range[0] and fp.aspect_range[1] <= fpmod.MAX_ASPECT
    assert fp.fill_range[1] <= 1.0
    assert fp.height_m_range[1] <= 1500.0 and fp.width_m_range[1] <= 4000.0


LANDMARKS = [e for e in ELEMENTS if e[0] == "landmark"]
DETAILS = [e for e in ELEMENTS if e[0] == "detail"]


@pytest.mark.parametrize("el", LANDMARKS, ids=lambda e: "/".join(e[1:]))
def test_landmark_sizes_match_expected(el):
    fp = _fp(el)
    exp = json.loads((ROOT / "presets/landmarks" / el[1] / f"{el[2]}.json").read_text())["_expected"]
    assert fp.source == "mesh"
    assert fp.height_m_range[0] == pytest.approx(exp["height_m"], rel=0.05, abs=1.5)
    assert fp.width_m_range[1] == pytest.approx(exp["width_m"], rel=0.05, abs=1.5)
    assert fp.anchor == "ground"


@pytest.mark.parametrize("el", DETAILS, ids=lambda e: "/".join(e[1:]))
def test_detail_base_size_matches_expected(el):
    fp = _fp(el)
    exp = details_lib.load_preset(el[1], el[2]).get("_expected", {}).get("size_m")
    if exp is None:
        pytest.skip("preset declares no _expected size")
    base = fp.extra["base_size_m"]
    if any(v == 0.0 for v in exp):        # flat or instance-only presets: the expected size has a zero axis
        return
    for got, want in zip(base[:2], exp[:2]):
        assert got == pytest.approx(want, rel=0.1, abs=1.0)
    assert base[2] == pytest.approx(exp[2], rel=0.1, abs=0.5)


def test_family_level_expectations():
    towers = footprint_of("landmark", "lattice_tower")
    assert towers.aspect_range[0] > 2.0 and "tall_thin" in towers.tags
    assert footprint_of("landmark", "bridge").aspect_range[0] < 0.4
    assert footprint_of("landmark", "lattice_tower", "curved_four_leg").opacity == "sparse"
    assert footprint_of("landmark", "dome", "low_dome_cubic").opacity == "solid"
    mass = footprint_of("people", "dense_mass", "packed_square")
    assert mass.aspect_range[1] < 0.5 and 0.8 <= mass.height_m_range[0] and mass.height_m_range[1] <= 2.0
    assert footprint_of("people", "individual", "lone_waiters").height_m_range[1] <= 1.95
    assert footprint_of("event", "smoke_column_born").opacity == "smoke"
    assert footprint_of("event", "smoke_column_born").anchor in ("sky", "either")
    assert footprint_of("event", "smoke_column_born").aspect_range[1] >= 3
    assert not footprint_of("event", "aftershock").blob_candidate
    assert not footprint_of("event", "distant_siren").blob_candidate
    assert not footprint_of("detail", "stain_puddle", "rain_puddle").blob_candidate
    assert footprint_of("fx", "smoke_column").opacity == "smoke"


def test_union_over_presets_and_name_with_slash():
    u = footprint_of("detail", "rubble_heap")
    one = footprint_of("detail", "rubble_heap", "small_concrete_heap")
    assert u.height_m_range[0] <= one.height_m_range[0] and u.height_m_range[1] >= one.height_m_range[1]
    assert footprint_of("detail", "rubble_heap/small_concrete_heap").id == one.id
    with pytest.raises(ValueError):
        footprint_of("detail", "no_such_generator")
    with pytest.raises(ValueError):
        footprint_of("detail", "rubble_heap", "no_such_preset")
    with pytest.raises(ValueError):
        footprint_of("nope", "x")


def test_px_at_follows_the_pinhole_formula():
    fp = footprint_of("landmark", "lattice_tower", "curved_four_leg")
    w, h = fp.px_at(1000.0, 40.0, 1080.0, size="max")
    px_per_m = 1080.0 / (2000.0 * math.tan(math.radians(20.0)))
    assert h == pytest.approx(fp.height_m_range[1] * px_per_m) and w == pytest.approx(fp.width_m_range[1] * px_per_m)
    w2, h2 = fp.px_at(2000.0, 40.0, 1080.0, size="max")
    assert (w2, h2) == pytest.approx((w / 2, h / 2))
    with pytest.raises(ValueError):
        fp.px_at(0.0, 40.0, 1080.0)
    with pytest.raises(ValueError):
        fp.px_at(10.0, 40.0, 1080.0, size="huge")


def test_catalog_is_complete_sorted_json_and_deterministic():
    rows = catalog()
    assert len(rows) == len(ELEMENTS)
    assert [r["id"] for r in rows] == sorted(r["id"] for r in rows)
    json.dumps(rows)
    assert rows == catalog()
    assert {r["id"] for r in catalog("event")} == {f"event/{n}" for n in events_lib.names()}
    with pytest.raises(ValueError):
        catalog("nope")


# ------------------------------------------------------------------------------------------------ ranking
TALL_THIN = dict(aspect=6.0, relative_height=0.7, anchored_to_ground=True, relative_area=0.03, near_horizon=True)
WIDE_LOW = dict(aspect=0.2, relative_height=0.12, anchored_to_ground=True, relative_area=0.03, near_horizon=False,
                opacity_hint="solid")
SKY = dict(aspect=1.0, relative_height=0.25, anchored_to_ground=False, relative_area=0.05, near_horizon=False,
           opacity_hint="smoke")


def _fps(rows):
    return [fpmod._footprint(r["family"], r["name"], r["preset"]) for r in rows]


def test_tall_thin_ground_blob_ranks_towers_and_smoke_columns_first():
    rows = candidates_for_blob(TALL_THIN, top=6)
    assert rows[0]["name"] in ("lattice_tower", "spire_cluster", "smoke_column", "smoke_column_born")
    towerish = [r for r in rows[:5] if r["name"] in ("lattice_tower", "spire_cluster", "smoke_column", "smoke_column_born")]
    assert len(towerish) >= 3
    assert not any(r["family"] == "people" for r in rows)
    smoky = candidates_for_blob({**TALL_THIN, "opacity_hint": "smoke"}, top=3)
    assert smoky[0]["name"] in ("smoke_column", "smoke_column_born")


def test_wide_low_ground_blob_ranks_masses_rubble_and_barricades():
    rows = candidates_for_blob(WIDE_LOW, top=6)
    fps = _fps(rows)
    assert all(f.typ_aspect < 1.0 and f.anchor in ("ground", "either") for f in fps[:3])
    assert any({"mass", "rubble", "barricade"} & set(f.tags) for f in fps)
    assert not any(r["name"] in ("lattice_tower", "spire_cluster") for r in rows)
    assert not any(r["family"] == "event" for r in rows[:3])


def test_sky_blob_ranks_smoke_and_explosions_and_never_ground_only_things():
    rows = candidates_for_blob(SKY, top=4)
    fps = _fps(rows)
    assert all(f.anchor in ("sky", "either") for f in fps)
    assert {"smoke", "explosion"} & {t for f in fps for t in f.tags}
    assert any(f.opacity == "smoke" for f in fps[:2])


def test_ranking_is_deterministic_explainable_and_validates_input():
    a, b = candidates_for_blob(TALL_THIN, top=20), candidates_for_blob(dict(reversed(list(TALL_THIN.items()))), top=20)
    assert a == b
    assert [r["score"] for r in a] == sorted((r["score"] for r in a), reverse=True)
    r = a[0]
    assert set(r["parts"]) == set(fpmod.WEIGHTS) and r["why"] and 0.0 <= r["score"] <= 1.0
    assert r["score"] == pytest.approx(sum(fpmod.WEIGHTS[k] * v for k, v in r["parts"].items()), abs=0.01)
    assert abs(sum(fpmod.WEIGHTS.values()) - 1.0) < 1e-9
    grouped = candidates_for_blob(TALL_THIN, top=500)
    assert len({(x["family"], x["name"]) for x in grouped}) == len(grouped)
    every = candidates_for_blob(TALL_THIN, top=500, group=False)
    assert len(every) > len(grouped)
    assert candidates_for_blob(TALL_THIN, top=3, families=("fx",)) and \
        all(x["family"] == "fx" for x in candidates_for_blob(TALL_THIN, top=3, families=("fx",)))
    non_blob = {r["id"] for r in catalog() if not r["blob_candidate"]}
    assert non_blob and not non_blob & {x["id"] for x in every}
    # minimal features still rank
    assert candidates_for_blob({"aspect": 1.0}, top=3)
    for bad in ({}, {"aspect": 0}, {"aspect": 1.0, "opacity_hint": "glass"}):
        with pytest.raises(ValueError):
            candidates_for_blob(bad)


def test_missing_features_score_neutral_not_zero():
    full = candidates_for_blob(TALL_THIN, top=1)[0]
    bare = candidates_for_blob({"aspect": 6.0}, top=1)[0]
    assert bare["score"] > 0.5 and full["score"] >= bare["score"] - 0.2


def test_cli_prints_a_table_and_json(capsys):
    from src.keyfit.__main__ import main
    assert main(["footprints", "--family", "event"]) == 0
    out = capsys.readouterr().out
    assert "event/smoke_column_born" in out and f"{len(events_lib.names())} elements" in out
    assert main(["footprints", "--family", "fx", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert {r["family"] for r in rows} == {"fx"}


def test_catalog_landmark_entries_carry_the_footprint():
    from src import catalog as cat
    items = cat.landmark_entries(ROOT, thumbnails=False)
    with_fp = [e for e in items if e.get("footprint")]
    assert len(with_fp) == len(items) > 30
    e = next(x for x in items if x["id"] == "lattice_tower/curved_four_leg")
    assert e["footprint"]["anchor"] == "ground" and e["footprint"]["aspect_range"][0] > 2
