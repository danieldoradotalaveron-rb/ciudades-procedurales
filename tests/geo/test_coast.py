import pytest

from src.geo.coast import CoastDirectionError, as_water_features, check_direction, join_ways, sea_polygons

BOX = (0.0, 0.0, 100.0, 100.0)


def area(r):
    return abs(0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:])))


def inside(r, p):
    from src.geo.coast import _in_ring
    return _in_ring(p, [tuple(q) for q in r[:-1]])


# Sea on the right of the direction: walking east, the right is south.
STRAIGHT = [[(-10, 60), (50, 60), (120, 60)]]


def test_straight_line_sea_is_south():
    (r,) = sea_polygons(STRAIGHT, BOX)
    assert r[0] == r[-1]
    assert area(r) == pytest.approx(100 * 60)
    assert inside(r, (50, 10)) and not inside(r, (50, 90))


def test_straight_line_north_going_sea_is_east():
    (r,) = sea_polygons([[(40, -5), (40, 105)]], BOX)
    assert area(r) == pytest.approx(60 * 100)
    assert inside(r, (90, 50))


def test_joined_ways_equal_single_way():
    a, b = [(-10, 60), (40, 60)], [(40, 60), (70, 60), (120, 60)]
    assert len(join_ways([b, a])) == 1
    (r,) = sea_polygons([b, a], BOX)
    assert area(r) == pytest.approx(6000)


def test_bay():
    # sea south; the coast dips into a rectangular bay (land is north)
    way = {"coords": [(-10, 60), (30, 60), (30, 80), (70, 80), (70, 60), (120, 60)]}
    # walking east with the bay going north: bay is sea? right of an eastward step is south -> bay interior is
    # on the right of the northward leg at x=30? Northward leg: right is east -> bay interior is sea.
    (r,) = sea_polygons([way], BOX)
    assert area(r) == pytest.approx(6000 + 40 * 20)
    assert inside(r, (50, 70)) and not inside(r, (10, 70))


def test_coast_leaves_and_reenters_bbox_two_seas_or_one():
    # exits through the north edge and comes back: land peninsula poking out; sea stays one polygon
    way = [(-10, 50), (30, 50), (30, 130), (60, 130), (60, 50), (120, 50)]
    (r,) = sea_polygons([way], BOX)
    assert area(r) == pytest.approx(5000 + 30 * 50)
    assert inside(r, (45, 80)) and not inside(r, (10, 80))


def test_two_separate_seas():
    # a land corridor cuts the box: two coast pieces, each closing its own sea
    ways = [[(-10, 20), (110, 20)], [(110, 80), (-10, 80)]]
    # first: sea south of y=20; second runs west so its right is north: sea north of y=80
    rings = sea_polygons(ways, BOX)
    assert sorted(round(area(r)) for r in rings) == [2000, 2000]


def test_corner_cut():
    (r,) = sea_polygons([[(-10, 50), (50, 110)]], BOX, max_sea_fraction=None)  # 92 % sea: above the default guard
    # direction north-east: sea on the right = south-east, so land is the NW triangle (40*40/2)
    assert area(r) == pytest.approx(10000 - 800)


def test_reversed_with_hint_flips():
    rev = [list(reversed(STRAIGHT[0]))]
    assert check_direction(rev, BOX, sea_point=(50, 10)) == "reversed"
    with pytest.warns(UserWarning):
        (r,) = sea_polygons(rev, BOX, sea_point=(50, 10))
    assert inside(r, (50, 10))
    with pytest.raises(CoastDirectionError):
        sea_polygons(rev, BOX, sea_point=(50, 10), on_reversed="raise")
    assert check_direction(STRAIGHT, BOX, sea_point=(50, 10)) == "ok"
    assert check_direction(STRAIGHT, BOX, land_point=(50, 90)) == "ok"
    assert check_direction(STRAIGHT, BOX) == "unknown"


def test_mixed_direction_detected():
    ways = [[(-10, 60), (40, 60)], [(120, 60), (40, 60)]]  # both end at (40, 60)
    assert check_direction(ways, BOX) == "mixed"
    with pytest.raises(CoastDirectionError):
        sea_polygons(ways, BOX)


def test_island_ignored_and_water_ring_kept():
    ccw = [(40, 40), (60, 40), (60, 60), (40, 60), (40, 40)]  # island (land inside, water outside on the right)
    assert sea_polygons([ccw], BOX) == []
    cw = ccw[::-1]
    (r,) = sea_polygons([cw], BOX)
    assert area(r) == pytest.approx(400)


def test_no_intersection():
    assert sea_polygons([[(200, 0), (200, 100)]], BOX) == []


def test_as_water_features_format():
    (r,) = sea_polygons(STRAIGHT, BOX)
    (f,) = as_water_features([r])
    assert f["type"] == "way" and f["tags"] == {"natural": "water", "source": "coastline"}
    assert f["coords"][0] == f["coords"][-1] and all(len(p) == 2 for p in f["coords"])


def test_bad_bbox():
    with pytest.raises(ValueError):
        sea_polygons(STRAIGHT, (0, 0, 0, 10))


def test_hint_outside_bbox_is_ignored_not_a_flip():
    # correct coast, but the sea hint lies east of the box: it must not flip the coast
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        (r,) = sea_polygons(STRAIGHT, BOX, sea_point=(500, 10))
    assert area(r) == pytest.approx(100 * 60)
    assert check_direction(STRAIGHT, BOX, sea_point=(500, 10)) == "unknown"
    assert check_direction(STRAIGHT, BOX, land_point=(500, 10)) == "unknown"


def test_second_hint_inside_bbox_still_used_when_first_is_outside():
    assert check_direction(STRAIGHT, BOX, sea_point=(500, 10), land_point=(50, 90)) == "ok"


def test_no_coast_crossing_the_box_gives_unknown_even_with_hint():
    far = [[(-50, 500), (150, 500)]]
    assert check_direction(far, BOX, sea_point=(50, 50)) == "unknown"
    assert sea_polygons(far, BOX, sea_point=(50, 50)) == []


# --- hint robustness: a hint is evidence, not an order -------------------------------------------------------------
import json
import warnings
from pathlib import Path


def _fixture():
    d = json.loads((Path(__file__).parent / "data" / "coast_harbour_basin.json").read_text())
    return d["coast_ways"], tuple(d["bbox"]), tuple(d["sea_point"]), d["land_points"]


def _share(rings, pts):
    from src.geo.coast import _in_ring
    return sum(any(_in_ring(tuple(p), [tuple(q) for q in r[:-1]]) for r in rings) for p in pts) / len(pts)


def test_harbour_hint_does_not_flood_real_extract():
    ways, bbox, hint, land = _fixture()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        rings = sea_polygons(ways, bbox, sea_point=hint)
    assert rings, "the sea must survive"
    assert _share(rings, land) == 0.0
    assert sum(area(r) for r in rings) < 0.5 * (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
    assert check_direction(ways, bbox, sea_point=hint) == "unknown"  # hint too close to the coast to decide


def test_land_points_veto_a_flip():
    # hint far from the coast says "reversed", but the flipped sea would swallow the known dry points
    line = [[(-10, 60), (50, 60), (120, 60)]]
    with pytest.warns(UserWarning, match="implausible"):
        (r,) = sea_polygons(line, BOX, sea_point=(50, 90), hint_margin_m=0, land_points=[(50, 80), (20, 95)])
    assert inside(r, (50, 10))  # OSM convention kept
    with pytest.warns(UserWarning, match="flipping"):  # without the veto the flip happens
        (r,) = sea_polygons(line, BOX, sea_point=(50, 90), hint_margin_m=0)
    assert inside(r, (50, 90))


def test_flip_refused_when_it_would_flood_the_box():
    line = [[(-10, 5), (50, 5), (120, 5)]]  # sea south (5 %); flipped sea would be 95 %
    with pytest.warns(UserWarning, match="implausible"):
        (r,) = sea_polygons(line, BOX, sea_point=(50, 50), hint_margin_m=0)
    assert area(r) == pytest.approx(100 * 5)


def test_max_sea_fraction_guard_returns_empty():
    with pytest.warns(UserWarning, match="dropped"):
        assert sea_polygons([[(-10, 95), (120, 95)]], BOX) == []
    assert len(sea_polygons([[(-10, 95), (120, 95)]], BOX, max_sea_fraction=None)) == 1


def test_hint_near_the_coast_is_ignored_but_far_hint_still_flips():
    line = [[(-10, 60), (50, 60), (120, 60)]]
    assert check_direction(line, BOX, sea_point=(50, 61), hint_margin_m=5) == "unknown"
    assert check_direction(line, BOX, sea_point=(50, 90), hint_margin_m=5) == "reversed"


def test_hint_inside_closed_dock_ring_is_ignored():
    coast = [[(-10, 60), (120, 60)], [(30, 20), (30, 30), (40, 30), (40, 20), (30, 20)]]  # clockwise ring = water
    assert check_direction(coast, BOX, sea_point=(35, 25), hint_margin_m=0) == "unknown"
