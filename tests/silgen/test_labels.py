import json

import numpy as np
import pytest

from src.pipeline.classes import CLASS_ID, CLASSES
from src.silgen.families import FAMILIES, horizon_world_y, on_theme
from src.silgen.frame import camera_params, render_view
from src.silgen.labels import LAYERS, Recorder
from src.silgen.pack import make_scenes, write_pack

VIEWS = ("elevation", "perspective")


def _sequence(scene, view):
    rec, out = Recorder(), []
    for k in range(3):
        rec.start_frame()
        im, _ = render_view(scene, k, view, rec)
        out.append((np.asarray(im) == 0, rec.arrays(), {n: e["id"] for n, e in rec.table.items()}))
    return rec, out


@pytest.mark.parametrize("view", VIEWS)
def test_labels_are_the_silhouette(view):
    for scene in make_scenes(40)[::5]:
        _, frames = _sequence(scene, view)
        for sil, a, _ in frames:
            assert np.array_equal(a["instances"] > 0, sil), scene["scene_id"]
            assert np.array_equal(a["classes"] > 0, sil)                    # no figure pixel is class "sky"
            assert np.array_equal(a["layers"] > 0, sil)
            assert a["classes"].max() < len(CLASSES) and a["layers"].max() <= len(LAYERS)


@pytest.mark.parametrize("view", VIEWS)
def test_ids_are_stable_across_keys(view):
    scene = make_scenes(3)[2]
    rec, frames = _sequence(scene, view)
    assert frames[0][2] == frames[1][2] == frames[2][2]
    hero = next(e["id"] for e in rec.table.values() if e["layer"] == "hero")
    assert all((a["instances"] == hero).any() for _, a, _ in frames)


def test_depth_layers_follow_the_painters_order():
    rec, _ = _sequence(make_scenes(1)[0], "elevation")
    layers = [LAYERS.index(e["layer"]) for e in sorted(rec.table.values(), key=lambda e: e["order"])]
    assert layers == sorted(layers)


def test_classes_come_from_the_engine():
    rec, _ = _sequence(make_scenes(1)[0], "elevation")
    assert {e["class"] for e in rec.table.values()} <= set(CLASS_ID)
    assert {"landmark", "building", "smoke", "ground"} <= {e["class"] for e in rec.table.values()}


def test_perspective_camera_and_horizon():
    scene = make_scenes(1)[0]
    cams = [camera_params(scene, k, "perspective") for k in range(3)]
    assert all(c["horizon_y_px"] < 960 / 3 for c in cams)                  # horizon in the upper third
    assert cams[0]["cam_height"] > cams[2]["cam_height"]                    # the camera descends
    assert all(c["vanishing_point_px"] == [270.0, c["horizon_y_px"]] for c in cams)
    el = camera_params(scene, 0, "elevation")
    assert abs(el["horizon_y_px"] - ((horizon_world_y(scene["family"]) - el["cam_y"]) * el["zoom"] + 480)) < 0.1


def test_perspective_kerbs_converge_to_the_vanishing_point():
    scene = make_scenes(1)[0]
    rec, frames = _sequence(scene, "perspective")
    inst = frames[1][1]["instances"]
    left, right = (rec.table[f"ground/kerb{i}"]["id"] for i in (0, 1))
    y_h = camera_params(scene, 1, "perspective")["horizon_y_px"]
    spans = []
    for y in (940, 800, 600, 450):
        xl, xr = np.nonzero(inst[y] == left)[0], np.nonzero(inst[y] == right)[0]
        assert len(xl) and len(xr)
        spans.append(xr.mean() - xl.mean())
    assert spans == sorted(spans, reverse=True) and spans[-1] < spans[0] / 3 and 450 > y_h


def test_new_in_theme_families_render_and_are_on_theme():
    new = ["collapsed_city", "barricaded_district", "fallen_bridges", "crowd_square", "smoke_city"]
    assert all(on_theme(f) for f in new)
    base = make_scenes(1)[0]
    for fam in new:
        for hero in FAMILIES[fam]["heroes"]:
            for event in ("collapse", "crowd_march", "smoke_columns", "smoke_rise"):
                for view in VIEWS:
                    sc = dict(base, family=fam, hero=hero, event=event)
                    _, frames = _sequence(sc, view)
                    assert all(0.02 < sil.mean() < 0.98 for sil, _, _ in frames), (fam, hero, event, view)


def test_extra_scenes_default_to_the_theme():
    assert all(on_theme(s["family"]) for s in make_scenes(80)[36:])
    assert any(not on_theme(s["family"]) for s in make_scenes(200, "all")[36:])


def test_labelled_pack_files(tmp_path):
    write_pack(tmp_path, 2, sheets=False, labels=True, view="perspective")
    seq = json.loads((tmp_path / "labels" / "city_001_paris_afterfall.json").read_text())
    assert seq["view"] == "perspective" and len(seq["keys"]) == 3 and seq["correspondences"]
    assert seq["hero_id"] in [c["id"] for c in seq["correspondences"]]
    z = np.load(tmp_path / "labels" / "city_001_paris_afterfall__kf02.npz")
    assert set(z.files) == {"silhouette", "instances", "classes", "layers"}
    assert z["instances"].dtype == np.uint16 and z["silhouette"].shape == (960, 540)
    assert set(np.unique(z["silhouette"]).tolist()) <= {0, 255}
    row = json.loads((tmp_path / "manifest.jsonl").read_text().splitlines()[0])
    assert row["view"] == "perspective" and row["camera_zoom"] is None
