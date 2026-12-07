"""K1 parts without an engine: split_by_peaks, blob assignment on synthetic keys, the CMA-ES."""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("cv2")

from src.keyfit.assign import assign_blobs, counted_classes, group_towers
from src.keyfit.cmaes import minimize
from src.keyfit.decompose import decompose, split_by_peaks

H, W = 480, 270


def blank():
    return np.zeros((H, W), bool)


def cluster_on_mass(spires=(100, 118, 138, 160), tops=(150, 110, 130, 190), mass_top=330, mass=(30, 240)):
    m = blank()
    m[mass_top:, mass[0]:mass[1]] = True
    for x, t in zip(spires, tops):
        m[t:mass_top + 5, x - 5:x + 5] = True
    return m


# ------------------------------------------------------------------------------------------------ split_by_peaks
def test_default_decompose_fuses_the_cluster_and_the_mass():
    bl = decompose(cluster_on_mass())
    assert len(bl) == 1 and bl[0].role == ""            # the old API is unchanged: one fused blob


def test_split_gives_a_mass_and_one_blob_per_tower():
    bl = decompose(cluster_on_mass(), split=True)
    roles = sorted(b.role for b in bl)
    assert roles == ["mass"] + ["tower"] * 4
    mass = next(b for b in bl if b.role == "mass")
    assert mass.rel_width > 0.7 and mass.rel_height < 0.4 and mass.anchored_ground
    towers = [b for b in bl if b.role == "tower"]
    assert all(b.anchored_ground and b.aspect > 5 for b in towers)
    # nothing is lost or invented: the parts partition the black pixels of the key
    assert sum(b.area for b in bl) == int(cluster_on_mass().sum())


def test_split_towers_that_touch_above_the_mass_are_still_separated():
    m = blank()
    m[330:, 20:250] = True
    for apex_x, top in ((110, 150), (140, 110)):             # two spires whose bases overlap above the mass
        for y in range(top, 335):
            half = int(2 + (y - top) * 15 / (335 - top))
            m[y, apex_x - half:apex_x + half] = True
    bl = decompose(m, split=True)
    assert sorted(b.role for b in bl) == ["mass", "tower", "tower"]
    xs = sorted((b.bbox[0] + b.bbox[2]) / 2 for b in bl if b.role == "tower")
    assert xs[1] - xs[0] >= 20


def test_split_leaves_a_plain_mass_and_a_lone_tower_alone():
    m = blank()
    m[330:, 20:250] = True
    assert [b.role for b in decompose(m, split=True)] == [""]
    t = blank()
    t[150:480, 120:140] = True
    assert [b.role for b in decompose(t, split=True)] == [""]


def test_split_ignores_texture_smaller_than_a_column():
    m = blank()
    m[330:, 20:250] = True
    m[322:330, 100:104] = True          # a chimney-sized bump
    assert [b.role for b in decompose(m, split=True)] == [""]


def test_split_by_peaks_is_deterministic_and_marks_the_parent():
    b = decompose(cluster_on_mass())[0]
    a1, a2 = split_by_peaks(b), split_by_peaks(b)
    assert [(p.bbox, p.role) for p in a1] == [(p.bbox, p.role) for p in a2]
    assert all(p.parent == b.index for p in a1)


# ------------------------------------------------------------------------------------------------ assignment
def test_tower_cluster_on_a_mass_is_hero_plus_city_mass(hero_stub):
    hero = {"id": "hero", "type": "tower", "preset": "p"}
    bl = decompose(cluster_on_mass(), split=True)
    al = assign_blobs(bl, key_id="k1", hero=hero, vfov_deg=28.0)
    assert len(group_towers(bl)) == 1
    heroes = [a for a in al if a.hero]
    assert len(heroes) == 1 and heroes[0].element == hero_stub.id and heroes[0].cls == "landmark"
    assert not heroes[0].needs_proxy and len(heroes[0].blobs) == 4
    mass = [a for a in al if not a.hero]
    assert len(mass) == 1 and mass[0].label == "mass_low_wide" and mass[0].cls == "building"
    assert mass[0].element is None                       # a city-sized mass is the city itself
    assert set(counted_classes(al)) == {"landmark", "building"}


def test_without_a_hero_the_towers_become_a_library_element():
    bl = decompose(cluster_on_mass(), split=True)
    al = assign_blobs(bl, key_id="k1", hero=None, vfov_deg=28.0)
    tw = [a for a in al if a.label == "tower_or_column"]
    assert len(tw) == 1 and not tw[0].hero and tw[0].element and tw[0].family in ("landmark", "detail", "event", "fx")


def test_sky_blobs_are_plume_or_flat_shape():
    m = blank()
    m[330:, 20:250] = True
    m[40:150, 190:240][np.tri(110, 50, 10, dtype=bool)] = True     # a widening plume up in the sky
    m[60:72, 20:150] = True                                          # a flat aircraft-like bar
    al = assign_blobs(decompose(m, split=True), key_id="k3", hero=None, vfov_deg=28.0)
    sky = [a for a in al if a.label == "sky_plume_or_blast"]
    assert sky and all(not a.anchored for a in sky)
    flat = [a for a in sky if (a.bbox[3] - a.bbox[1]) / (a.bbox[2] - a.bbox[0]) < 0.5]
    assert flat and all(a.cls == "detail" and "vehicle" in a.counts for a in flat)
    assert all(a.element is None or a.family in ("fx", "event", "detail") for a in sky)
    assert {"sky", "ground", "water"}.isdisjoint(counted_classes(al))


def test_assignment_is_deterministic(hero_stub):
    hero = {"id": "hero", "type": "tower", "preset": "p"}
    runs = [[a.to_dict() for a in assign_blobs(decompose(cluster_on_mass(), split=True), key_id="k", hero=hero)] for _ in range(2)]
    assert runs[0] == runs[1]


# ------------------------------------------------------------------------------------------------ CMA-ES
TARGET = np.array([3.0, -2.0, 10.0, 0.5, 1.0, 7.0])
SCALE = np.array([1.0, 1.0, 10.0, 0.1, 0.2, 3.0])
BOUNDS = [(-10, 10), (-10, 10), (0, 50), (0, 1), (0, 2), (0, 20)]


def sphere(x):
    return float((((np.asarray(x) - TARGET) / SCALE) ** 2).sum())


def test_cmaes_converges_on_a_scaled_sphere():
    r = minimize(sphere, [0, 0, 25, 0.5, 1.0, 10], BOUNDS, max_evals=400, popsize=12, seed=1)
    assert r.f < 0.05 and r.evals <= 400
    assert np.allclose(r.x, TARGET, atol=0.5 * SCALE)


def test_cmaes_same_seed_same_result_other_seed_differs():
    a = minimize(sphere, [0, 0, 25, 0.5, 1.0, 10], BOUNDS, max_evals=150, popsize=10, seed=5)
    b = minimize(sphere, [0, 0, 25, 0.5, 1.0, 10], BOUNDS, max_evals=150, popsize=10, seed=5)
    c = minimize(sphere, [0, 0, 25, 0.5, 1.0, 10], BOUNDS, max_evals=150, popsize=10, seed=6)
    assert np.array_equal(a.x, b.x) and a.f == b.f and a.history == b.history
    assert not np.array_equal(a.x, c.x)


def test_cmaes_respects_bounds_and_budget():
    seen = []

    def f(x):
        seen.append(np.array(x))
        return float(-x.sum())              # pushes every coordinate to its upper bound

    r = minimize(f, [1, 1, 1], [(0, 2)] * 3, max_evals=60, popsize=8, seed=0)
    assert len(seen) == r.evals <= 60
    assert all((s >= -1e-12).all() and (s <= 2 + 1e-12).all() for s in seen)
    assert r.x.min() > 1.8


def test_cmaes_never_worse_than_the_start():
    r = minimize(sphere, TARGET + 0.01 * SCALE, BOUNDS, max_evals=30, popsize=8, seed=3)
    assert r.f <= sphere(TARGET + 0.01 * SCALE) + 1e-12
