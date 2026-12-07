import json

import numpy as np
import pytest

from src.silbench import report, run
from src.silbench.pack import load_pack
from src.silbench.scene import available_bases, bench_slug, pick_base


def _res(sid, ok, family="gothic", on_theme=True, status="ok"):
    keys = [run.KeyResult(k, t, 0.1, 0.7 if ok else 0.2, ok) for k, t in zip(("k1", "k2", "k3"), (2.5, 8.6, 12.4))]
    return run.SeqResult(sid, family, "cathedral", "smoke_rise", "test", on_theme, status=status, keys=keys,
                         keys_ok=3 if ok else 0, coherent=ok, seconds=2.0)


def test_summary_groups_and_counts():
    rs = [run.asdict(_res("a", True)), run.asdict(_res("b", False)), run.asdict(_res("c", False, "alien", False))]
    s = report.summarise(rs)
    assert s["all"]["keys_ok"] == 3 and s["all"]["keys"] == 9 and s["all"]["sequences_reached"] == 1
    assert s["on_theme"]["sequences"] == 2 and s["off_theme (stress)"]["sequences"] == 1
    assert s["by_family"]["alien"]["keys_ok"] == 0


def test_reached_needs_every_key():
    assert _res("a", True).reached and not _res("a", False).reached


def test_base_pick_is_deterministic():
    bases = {"x": 1, "y": 2, "z": 3}
    assert pick_base("city_001", bases) == pick_base("city_001", bases)
    assert {pick_base(f"city_{i:03d}", bases) for i in range(40)} == set(bases)


def test_slug():
    assert bench_slug("city_007_cliff_tenements") == "bench-city-007-cliff-tenements"


def test_unknown_fitter():
    with pytest.raises(ValueError):
        run.get_fitter("nope")


def test_hero_key_masks_follow_the_generator():
    seq = load_pack("test")[0]
    masks = run.hero_key_masks(seq)
    assert len(masks) == 3 and all(m.shape == (960, 540) and m.any() for m in masks)
    assert masks[2].sum() > masks[0].sum()                     # the camera approaches: the hero grows


def test_sequence_without_landmark_is_reported_not_fitted(tmp_path):
    seq = next(s for s in load_pack() if s.hero == "pagoda")
    r = run.run_sequence(seq, "none", tmp_path, lambda *a, **k: pytest.fail("must not fit"), 10, "camera-fit")
    assert r.status == "no_landmark" and "tiered" in r.reason and r.gaps


@pytest.mark.skipif(not available_bases(), reason="no base scene with OSM data on disk")
def test_scene_builds_and_validates(tmp_path):
    from src.scene.schema import validate
    from src.silbench import mapping
    from src.silbench.scene import build_scene
    seq = next(s for s in load_pack() if s.hero == "cathedral")
    bases = available_bases()
    b = pick_base(seq.scene_id, bases)
    built = build_scene(seq, mapping.plan_for(seq), b, bases[b], tmp_path)
    raw = json.loads((built.root / "scene.json").read_text())
    assert [k["t_s"] for k in raw["keys"]] == [2.5, 8.6, 12.4] and raw["camera"]["rig"]["use"] == "spline"
    assert (built.root / "data").is_symlink() and (built.root / "brief.md").read_text()
    errs, _ = validate(raw, built.root)
    assert errs == []
