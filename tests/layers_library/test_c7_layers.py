"""C7 plugin layers (paper_drift, bird_flock, cable_sparks): validation, opt-in, determinism, loop seam, ids, budget. No GPU."""
from __future__ import annotations

import numpy as np
import pytest

from src.layers import LIBRARY_IDS, REGISTRY, LibraryLayer, layer_names
from src.layers.shader_hooks import fx_code
from tests.layers_library.conftest import make_fc

NAMES = ("paper_drift", "bird_flock", "cable_sparks")
BLOCKS = {
    "paper_drift": {"count": 60, "wind_deg": 20, "wind_mps": 3.0,
                    "bands": [{"depth_m": [6, 40], "share": 2}, {"depth_m": [40, 140], "share": 1}]},
    "bird_flock": {"mode": "wheel", "count": 30, "flocks": 2, "anchor": {"fwd_m": 300, "h_m": 60}},
    "cable_sparks": {"points": [{"fwd_m": 80, "lat_m": -5, "h_m": 1.0}, {"xy": [20.0, -200.0], "h_m": 4.0}],
                     "bursts_per_loop": 3},
}
TAKEOFF = {"mode": "takeoff", "count": 30, "anchor": {"fwd_m": 200, "h_m": 3}, "t_s": 13.5, "dur_s": 6.0}


def build(name, block=None):
    import src.layers.builtin  # noqa: F401
    from src.layers import discover_library
    discover_library()
    return REGISTRY[name](make_fc({name: block if block is not None else BLOCKS[name]}))


def contribution(layer, name, t, view):
    return layer.fx(t, view)[name]


@pytest.mark.parametrize("name", NAMES)
def test_registered_opt_in_and_catalog(name):
    layer_names({})
    assert name in REGISTRY and issubclass(REGISTRY[name], LibraryLayer)
    assert name not in layer_names({"seed": 1})                       # absent block = layer not built
    assert name in layer_names({name: BLOCKS[name]})
    d = REGISTRY[name].describe()
    assert d["name"] == name and d["summary"] and d["params"]
    from src.catalog import layer_entries
    e = {x["id"]: x for x in layer_entries()}[name]
    assert e["summary"] and e["fx_kinds"]


def test_ids_are_in_the_c_range_and_do_not_collide():
    for attr in ("fx_kinds", "materials"):
        seen = {}
        for name, cls in REGISTRY.items():
            for k in getattr(cls, attr):
                assert k not in seen, f"{attr} id {k} claimed by {name} and {seen[k]}"
                seen[k] = name
    for name in NAMES:
        ids = REGISTRY[name].fx_kinds | REGISTRY[name].materials
        assert ids and ids <= LIBRARY_IDS and all(101 <= i <= 199 for i in ids), (name, ids)
    assert REGISTRY["dust_motes"].fx_kinds == {100}


def test_glsl_hooks_are_spliced():
    code = fx_code()
    for name in NAMES:
        assert f"int lib_{name}_fx(" in code and f"r = lib_{name}_fx(" in code


@pytest.mark.parametrize("name,bad", [
    ("paper_drift", {"count": -1}), ("paper_drift", {"wind_mps": "fast"}), ("paper_drift", {"size_m": [0.5, 0.1]}),
    ("paper_drift", {"colour": [1, 1]}), ("bird_flock", {"mode": "swim"}), ("bird_flock", {"t_s": "soon"}),
    ("bird_flock", {"flocks": 0}), ("cable_sparks", {"points": []}), ("cable_sparks", {"points": [{"h_m": 1}]}),
    ("cable_sparks", {"points": [{"xy": [1, 2]}], "max_lights": 99}), ("cable_sparks", {}),
])
def test_block_validation_rejects(name, bad):
    with pytest.raises(ValueError, match=name):
        REGISTRY[name].validate(bad)


@pytest.mark.parametrize("name", NAMES)
def test_valid_blocks_pass(name):
    REGISTRY[name].validate(BLOCKS[name])
    if name == "bird_flock":
        REGISTRY[name].validate(TAKEOFF)


@pytest.mark.parametrize("name", NAMES)
def test_deterministic(name, view):
    a, b = build(name), build(name)
    for t in (0.0, 3.3, 9.1):
        np.testing.assert_array_equal(contribution(a, name, t, view), contribution(b, name, t, view))
    other = REGISTRY[name](make_fc({"seed": 7, name: BLOCKS[name]}))
    assert contribution(a, name, 3.3, view).shape != contribution(other, name, 3.3, view).shape or \
        not np.array_equal(contribution(a, name, 3.3, view), contribution(other, name, 3.3, view))


@pytest.mark.parametrize("name,block", [("paper_drift", None), ("bird_flock", None), ("bird_flock", TAKEOFF),
                                        ("cable_sparks", None)])
def test_loop_seam(name, block, view):
    L = build(name, block)
    for eps in (0.0, 1e-4):
        a = contribution(L, name, 15.0 + eps, view)
        b = contribution(L, name, 0.0 + eps, view)
        np.testing.assert_allclose(a, b, atol=1e-3)
    if name == "cable_sparks":
        la, lb = L.lights(15.0)["cable_sparks"], L.lights(0.0)["cable_sparks"]
        np.testing.assert_allclose(la[0], lb[0], atol=1e-4); np.testing.assert_allclose(la[1], lb[1], atol=1e-4)


def test_paper_moves_with_wind_and_has_depth_bands(view):
    L = build("paper_drift")
    P0, _, _ = L._state(0.0)
    P1, _, _ = L._state(0.5)
    assert np.linalg.norm(P1 - P0, axis=1).mean() > 0.2
    near = (L.depth < 40).mean()
    assert 0.5 < near < 0.85                                          # shares 2:1
    assert contribution(L, "paper_drift", 2.0, view).shape[1] == 12
    assert (L.size * 1.0 > 0).all()


def test_paper_legibility_floor():
    L = build("paper_drift", {**BLOCKS["paper_drift"], "bands": [{"depth_m": [200, 220]}], "size_m": [0.2, 0.2]})
    assert L.size.min() > 0.2                                          # raised to span >= 3 art px


def test_birds_takeoff_is_event_keyed(view):
    L = build("bird_flock", TAKEOFF)
    assert len(contribution(L, "bird_flock", 7.0, view)) == 0         # before the event: nothing
    assert len(contribution(L, "bird_flock", 14.0, view)) > 0         # during
    assert len(contribution(L, "bird_flock", 14.0, view)) > 0
    assert len(contribution(L, "bird_flock", 3.0, view)) > 0          # the flight crosses the seam (13.5 + 6 s)
    assert len(contribution(L, "bird_flock", 10.0, view)) == 0        # after it
    P, a, _ = L._positions(14.5)
    P2, _, _ = L._positions(15.5)
    assert P2[:, 2].mean() > P[:, 2].mean()                            # climbing


def test_birds_count_follows_block():
    assert len(build("bird_flock", {**BLOCKS["bird_flock"], "count": 12}).fid) == 12


def test_sparks_lights_respect_budget_and_trim(view):
    pts = [{"fwd_m": 40 + 10 * i, "lat_m": 0, "h_m": 1.0} for i in range(10)]
    L = build("cable_sparks", {"points": pts, "t_s": [2.0], "max_lights": 4})
    pos, col = L.lights(2.05)["cable_sparks"]
    assert 1 <= len(pos) <= 4 and pos.shape[1] == 4 and col.shape == pos.shape
    assert len(L.lights(8.0)["cable_sparks"][0]) == 0                 # quiet outside the burst
    cls = REGISTRY["cable_sparks"]
    assert cls.LIGHTS["cable_sparks"] and "cable_sparks" in cls.TRIM and not cls.SPOTS
    assert "cable_sparks" in cls.FX
    assert len(build("cable_sparks", {**BLOCKS["cable_sparks"], "max_lights": 0}).lights(1.0)["cable_sparks"][0]) == 0


def test_sparks_event_keyed_and_fx_additive_kinds(view):
    L = build("cable_sparks", {"points": [{"fwd_m": 60, "h_m": 1.0}], "t_s": [6.0]})
    assert len(L.fx(2.0, view)["cable_sparks"]) == 0
    v = L.fx(6.1, view)["cable_sparks"]
    assert len(v) > 0 and set(np.unique(v[:, 8])) <= {103.0, 104.0}


def test_orderable_by_the_engine(view):
    """The engine's `ordered` accepts every group the layers return."""
    from src.layers import ordered
    layers = [build(n, TAKEOFF if n == "bird_flock" else None) for n in NAMES]
    ordered(layers, "fx", "FX", 6.0, view)
    ordered(layers, "lights", "LIGHTS", 6.0)


def test_plane_recipes_use_the_layers_and_expand_to_valid_blocks():
    from src import planes_lib as pl
    from src.layers import discover_library
    discover_library()
    used = set()
    for name in pl.recipe_names():
        for seed in (1, 2, 3):
            for dens in (0.3, 1.0):
                ex = pl.expand_recipe(name, seed, dens)
                for lname, blk in ex["layers"].items():
                    if hasattr(REGISTRY[lname], "validate"):
                        REGISTRY[lname].validate(blk)
                    used.add(lname)
                    REGISTRY[lname](make_fc({lname: blk}))
    assert {"paper_drift", "bird_flock", "cable_sparks"} <= used


def test_no_place_names_in_the_new_layers():
    from pathlib import Path
    words = tuple("".join(w) for w in (("barce", "lona"), ("sagr", "ada"), ("eixa", "mple"), ("cibe", "les"), ("mad", "rid"),
                                       ("pa", "ris"), ("eif", "fel"), ("manhat", "tan"), ("to", "kyo"), ("lis", "bon"), ("yo", "rk")))
    root = Path(__file__).resolve().parents[2] / "src" / "layers" / "library"
    for n in NAMES:
        for f in (root / n).glob("*"):
            if f.is_file():
                assert not [w for w in words if w in f.read_text().lower()], f
