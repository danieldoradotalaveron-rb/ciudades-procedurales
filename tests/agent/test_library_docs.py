"""docs/BIBLIOTECA.md and docs/PLANOS.md stay true to the library.

Conventions the docs follow (and this test reads):
  * a path in backticks starting with src/, presets/, docs/ or scenes/ must exist (globs, <placeholders> and `...` skipped,
    a trailing `::symbol` is dropped);
  * a fenced block tagged ``names`` has lines `registry: a, b, c`; every name must exist in that registry, and for the
    BIBLIOTECA block no registry entry may be missing;
  * a fenced block tagged ``counts`` has lines `registry=N` checked against the registries;
  * a fenced block tagged ``json scene-base`` is the minimal valid scene config (it must equal BASE here);
  * a fenced block tagged ``json validate-scene`` is a scene patch: it is merged over BASE and must pass
    src.scene.schema.validate with no errors; its `planes` recipes must expand and its detail groups must point to a
    real generator and preset.
"""
import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BIB = ROOT / "docs" / "BIBLIOTECA.md"
PLA = ROOT / "docs" / "PLANOS.md"
DOCS = [BIB, PLA]
PATH_RE = re.compile(r"`((?:src|presets|docs|scenes)/[^`\s]*)`")
FENCE_RE = re.compile(r"^```([^\n]*)\n(.*?)^```[ \t]*$", re.S | re.M)

BASE = {"version": 1, "seed": 11,
        "place": {"name": "Example", "origin": {"lat": 0.0, "lon": 0.0},
                  "relief": {"type": "dem", "sources": ["copernicus-glo-30"], "res_m": 10.0}},
        "output": {"width": 1080, "height": 1920, "fps": 30, "frames": 300, "pixel_scale": 2},
        "camera": {"height_m": 60, "vfov_deg": 30}}


def _blocks(doc, tag):
    return [m.group(2) for m in FENCE_RE.finditer(doc.read_text(encoding="utf-8")) if m.group(1).strip() == tag]


def _ls(d, ext=".json"):
    return sorted(p[:-len(ext)] for p in os.listdir(ROOT / d)
                  if p.endswith(ext) and not p.startswith("_") and p not in ("palettes.json", "poses.json", "README.md"))


def registries():
    from src import details, events_lib, people, planes_lib
    gens = sorted(details.discover())
    kinds = sorted(people.discover())
    lm = sorted(os.listdir(ROOT / "presets" / "landmarks"))
    return {
        "details": gens,
        "detail_presets": [f"{g}/{p}" for g in gens for p in _ls(f"presets/details/{g}")],
        "people": kinds,
        "people_presets": [f"{k}/{p}" for k in kinds for p in _ls(f"presets/people/{k}")],
        "events": sorted(events_lib.names()),
        "atmospheres": _ls("presets/atmospheres"),
        "looks": _ls("presets/looks"),
        "planes": planes_lib.recipe_names(),
        "damage": _ls("presets/damage"),
        "cameras": _ls("presets/cameras"),
        "moods": _ls("presets/moods"),
        "landmark_generators": lm,
        "landmark_presets": [f"{g}/{p}" for g in lm for p in _ls(f"presets/landmarks/{g}")],
    }


def _names(block):
    out = {}
    for line in block.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = [x.strip() for x in v.split(",") if x.strip()]
    return out


def test_docs_exist():
    for d in DOCS:
        assert d.is_file(), d
        assert len(d.read_text(encoding="utf-8")) > 3000


@pytest.mark.parametrize("doc", DOCS, ids=lambda d: d.name)
def test_every_cited_path_exists(doc):
    cited = set()
    for raw in PATH_RE.findall(doc.read_text(encoding="utf-8")):
        p = raw.split("::")[0].rstrip(".,;:")
        if any(c in p for c in "<>*{}") or "..." in p:
            continue
        cited.add(p)
    assert len(cited) >= 5
    missing = sorted(p for p in cited if not (ROOT / p).exists())
    assert not missing, missing


def test_names_exist_and_bibliography_is_complete():
    reg = registries()
    block = _names(_blocks(BIB, "names")[0])
    assert set(block) == set(reg), set(block) ^ set(reg)
    for key, names in block.items():
        assert not set(names) - set(reg[key]), (key, sorted(set(names) - set(reg[key])))
        assert not set(reg[key]) - set(names), (key, "missing in doc", sorted(set(reg[key]) - set(names)))
    planes = _names(_blocks(PLA, "names")[0])["planes"]
    assert sorted(planes) == reg["planes"]


def test_counts_match_registries():
    reg = registries()
    got = dict(line.split("=") for line in _blocks(BIB, "counts")[0].split())
    assert set(got) == set(reg)
    for k, v in got.items():
        assert int(v) == len(reg[k]), (k, v, len(reg[k]))


def test_recipe_like_names_in_prose_exist():
    from src import planes_lib
    known = set(planes_lib.recipe_names())
    pat = re.compile(r"`((?:xfg|fg|mid|bg|far)_[a-z_]+)`")
    for doc in DOCS:
        for n in pat.findall(doc.read_text(encoding="utf-8")):
            assert n in known, (doc.name, n)


def test_prose_events_atmospheres_and_looks_exist():
    reg = registries()
    text = BIB.read_text(encoding="utf-8") + PLA.read_text(encoding="utf-8")
    for pat, key in ((r"`((?:extends|looks)/[a-z-]+)`", None),):
        for n in re.findall(pat, text):
            assert n.split("/")[-1] in reg["looks"], n
    for m in re.finditer(r"\blook `([a-z-]+)`", text):
        assert m.group(1) in reg["looks"], m.group(1)
    for m in re.finditer(r"atmósfera `([a-z_]+)`", text):
        assert m.group(1) in reg["atmospheres"], m.group(1)
    for m in re.finditer(r"receta `([a-z_]+)`", text):
        assert m.group(1) in reg["events"] + reg["planes"], m.group(1)


def test_moods_cited_in_the_docs_exist():
    reg = registries()
    for m in re.finditer(r"`cli mood <slug> ([a-z_]+)`|mood `([a-z_]+)`", BIB.read_text(encoding="utf-8")):
        assert (m.group(1) or m.group(2)) in reg["moods"]
    rows = re.findall(r"^\| `([a-z_]+)` \| `([a-z-]+)` \| `([a-z_]+)` \| `([a-z_]+)` \| `([a-z_]+)` \|$",
                      BIB.read_text(encoding="utf-8"), re.M)
    assert sorted(r[0] for r in rows) == reg["moods"]
    for _, look, atm, dmg, cam in rows:
        assert look in reg["looks"] and atm in reg["atmospheres"] and dmg in reg["damage"] and cam in reg["cameras"]


def test_base_block_matches():
    assert json.loads(_blocks(BIB, "json scene-base")[0]) == BASE


def _examples():
    out = []
    for doc in DOCS:
        for i, b in enumerate(_blocks(doc, "json validate-scene")):
            out.append(pytest.param(json.loads(b), id=f"{doc.stem}-{i}"))
    return out


def test_enough_examples():
    assert len(_blocks(BIB, "json validate-scene")) >= 4
    assert len(_blocks(PLA, "json validate-scene")) >= 1


@pytest.mark.parametrize("patch", _examples())
def test_example_validates(patch):
    from src.scene.resolve import merge
    from src.scene.schema import validate
    errors, _ = validate(merge(BASE, patch), ROOT / "scenes" / "__none__")
    assert errors == []


@pytest.mark.parametrize("patch", _examples())
def test_example_pieces_are_real(patch):
    from src import details, planes_lib
    for name, plane in (patch.get("planes") or {}).items():
        rec = plane.get("recipe")
        if name == "atmosphere":
            assert (ROOT / "presets" / "atmospheres" / f"{rec}.json").is_file(), rec
        else:
            assert rec in planes_lib.recipe_names(), rec
            out = planes_lib.expand_recipe(rec, seed=3, density=float(plane.get("density", 1.0)), duration_s=10)
            assert out["details"]["groups"] or out["events"] or out["people"] or out["layers"]
            for g in out["details"]["groups"]:
                assert g["preset"] in details.list_presets(g["generator"]), g
    gens = details.discover()
    for g in (patch.get("details") or {}).get("groups", []):
        assert g["generator"] in gens, g["generator"]
        if g.get("preset"):
            assert g["preset"] in details.list_presets(g["generator"]), g
    for ref in patch.get("extends", []):
        assert (ROOT / "presets" / f"{ref}.json").is_file(), ref
