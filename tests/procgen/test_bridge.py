from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from src.procgen.bridge import BridgeParameters, generate_bridge

PRESETS = sorted((Path(__file__).parents[2] / "presets/landmarks/bridge").glob("*.json"))


def _load(path):
    return BridgeParameters.from_dict(json.loads(path.read_text()))


def _clusters(xs, gap=3.0):
    xs = np.sort(np.unique(np.round(xs, 3)))
    return 1 + int((np.diff(xs) > gap).sum()) if xs.size else 0


def test_three_presets_one_per_type():
    assert {_load(p).bridge_type for p in PRESETS} == {"arch", "suspension", "truss"}


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.stem)
def test_contract_length_deck_and_determinism(path):
    p = _load(path)
    m = generate_bridge(p)
    assert m.positions.dtype == np.float32 and m.faces.dtype == np.int32
    assert np.allclose(np.linalg.norm(m.normals, axis=1), 1, atol=1e-3)
    lo, hi = m.bounds
    assert hi[0] - lo[0] == pytest.approx(p.length_m, rel=0.05)
    assert (hi[0] + lo[0]) / 2 == pytest.approx(0, abs=0.1)
    assert lo[2] == pytest.approx(-p.pier_depth_m, abs=1e-4)  # documented exception
    assert hi[1] - lo[1] >= p.deck_width_m * 0.95
    deck = m.positions[np.isclose(m.positions[:, 2], p.deck_height_m, atol=1e-4)]
    assert deck.size and deck[:, 0].min() == pytest.approx(-p.length_m / 2, abs=0.1)
    m2 = generate_bridge(p)
    assert np.array_equal(m.positions, m2.positions) and np.array_equal(m.faces, m2.faces)


def test_arch_count_matches_preset():
    p = _load(next(x for x in PRESETS if "arch" in x.stem))
    m = generate_bridge(p)
    assert m.bounds[1][2] == pytest.approx(p.deck_height_m, abs=1e-4)
    below = m.positions[m.positions[:, 2] < -0.5]
    assert _clusters(below[:, 0]) == p.arch_count + 1  # n arches need n+1 piers


def test_suspension_tower_count_and_height():
    p = _load(next(x for x in PRESETS if "suspension" in x.stem))
    m = generate_bridge(p)
    assert m.bounds[1][2] == pytest.approx(p.deck_height_m + p.tower_height_m, abs=1e-4)
    top = m.positions[m.positions[:, 2] > p.deck_height_m + p.tower_height_m - 0.3]  # legs and crossbeam only, not the cable
    assert _clusters(top[:, 0], gap=8.0) == 2


def test_truss_height_and_panels():
    p = _load(next(x for x in PRESETS if "truss" in x.stem))
    m = generate_bridge(p)
    assert m.bounds[1][2] == pytest.approx(p.deck_height_m + p.truss_depth_m, abs=1e-4)
    # vertical posts: n panels need n+1 posts, seen as clusters at the top chord height
    top = m.positions[np.isclose(m.positions[:, 2], p.deck_height_m + p.truss_depth_m, atol=1e-3)]
    assert _clusters(top[:, 0], gap=1.0) == p.panel_count + 1


def test_invalid_parameters_raise():
    base = json.loads(next(x for x in PRESETS if "arch" in x.stem).read_text())
    for bad in ({"bridge_type": "tunnel"}, {"length_m": -1}, {"pier_depth_m": 5},
                {"deck_thickness_m": 99}, {"bogus": 1}):
        with pytest.raises(ValueError):
            BridgeParameters.from_dict({**base, **bad})
    with pytest.raises(ValueError):
        BridgeParameters.from_dict({"bridge_type": "arch"})
    with pytest.raises(ValueError):
        BridgeParameters.from_dict({**base, "arch_count": 0})


# ----------------------------------------------------------------------------- damage block
import hashlib  # noqa: E402

GOLDEN = json.loads((Path(__file__).parent / "bridge_golden.json").read_text())


def _hash(m):
    return hashlib.sha256(m.positions.tobytes() + m.normals.tobytes() + m.faces.tobytes()).hexdigest()


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_intact_presets_are_bit_identical_to_before_the_damage_block(name):
    d = json.loads((Path(__file__).parents[2] / f"presets/landmarks/bridge/{name}.json").read_text())
    assert generate_bridge(BridgeParameters.from_dict(d)) is not None
    assert _hash(generate_bridge(BridgeParameters.from_dict(d))) == GOLDEN[name]
    for empty in (None, {}):                                             # absent / empty block = intact
        assert _hash(generate_bridge(BridgeParameters.from_dict({**d, "damage": empty}))) == GOLDEN[name]


BROKEN = sorted(p for p in PRESETS if "damage" in json.loads(p.read_text()))


def test_three_broken_presets_one_per_type():
    assert {_load(p).bridge_type for p in BROKEN} == {"arch", "suspension", "truss"}


@pytest.mark.parametrize("path", BROKEN, ids=lambda p: p.stem)
def test_broken_bridge_differs_keeps_extent_and_loses_deck(path):
    d = json.loads(path.read_text())
    intact = generate_bridge(BridgeParameters.from_dict({k: v for k, v in d.items() if k != "damage"}))
    broken = generate_bridge(BridgeParameters.from_dict(d))
    assert _hash(intact) != _hash(broken)
    assert np.allclose(intact.bounds, broken.bounds, atol=1e-4)           # same extent, same min z
    p = _load(path)
    g = d["damage"]["gaps"][0]
    xc = -p.length_m / 2 + g["at"] * p.length_m
    def inside(m):                                                         # vertices strictly inside the gap, at or below the deck
        x, z = m.positions[:, 0], m.positions[:, 2]
        return int(np.sum((np.abs(x - xc) < g["width_m"] / 2 - 0.5) & (z <= p.deck_height_m + 0.5)))
    assert (inside(intact) > 0 or p.bridge_type == "truss") and inside(broken) == 0                      # the span / panel / hangers are gone
    assert broken.positions[:, 2].min() == pytest.approx(-p.pier_depth_m, abs=1e-4)
    assert generate_bridge(BridgeParameters.from_dict(d)).positions.tobytes() == broken.positions.tobytes()


def test_damage_options_and_validation():
    base = json.loads((Path(__file__).parents[2] / "presets/landmarks/bridge/suspension_two_towers.json").read_text())
    hang = lambda dm: generate_bridge(BridgeParameters.from_dict({**base, "damage": dm}))  # noqa: E731
    assert _hash(hang({"missing_hangers": 2})) != _hash(hang({}))
    assert _hash(hang({"gaps": [{"at": 0.5, "width_m": 40}], "collapsed_span": True})) != _hash(hang({"gaps": [{"at": 0.5, "width_m": 40}]}))
    assert generate_bridge(BridgeParameters.from_dict({**base, "damage": {"collapsed_span": True}})).faces.size
    for bad in ({"nope": 1}, {"gaps": [{"at": 1.2, "width_m": 5}]}, {"gaps": [{"at": 0.5, "width_m": 999}]},
                {"deck_tilt_deg": 90}, {"missing_hangers": -1}, {"collapsed_span": "yes"}):
        with pytest.raises(ValueError):
            BridgeParameters.from_dict({**base, "damage": bad})
    arch = json.loads((Path(__file__).parents[2] / "presets/landmarks/bridge/stone_arch_five.json").read_text())
    with pytest.raises(ValueError):
        BridgeParameters.from_dict({**arch, "damage": {"missing_hangers": 1}})
