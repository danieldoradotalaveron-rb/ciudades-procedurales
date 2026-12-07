"""Machine-usable suggestions of the findings (src/agent/suggest.py). GPU-free, no render."""
from __future__ import annotations

import copy

import numpy as np
import pytest

from src.agent import suggest as S
from src.agent.patch import merge_patch
from test_layout import synth, synthetic_features      # noqa: F401  (fixture)
from src.agent import layout as L


def _finding(metric, component, frames=(10, 20), **ev):
    return {"time_range_s": [frames[0] / 30, (frames[1] + 1) / 30], "component": component, "finding": "x", "severity": "alta",
            "evidence": {"metric": metric, "frames": list(frames), **ev}, "requires": ["render"]}


@pytest.fixture
def cfg(synth):
    return L.load_scene(synth["raw"])


def _ctx(cfg, **kw):
    return {"cfg": cfg, "frames_total": 450, "fps": 30.0, "ui": None, "text": None, "keys": [], "limits": {}, **kw}


def test_every_finding_carries_both_fields(cfg):
    out = S.annotate([_finding("flicker", "post"), _finding("dead_stretch", "timeline")], _ctx(cfg))
    assert all("suggestion" in f and "suggestion_note" in f for f in out)
    assert out[0]["suggestion"] is None and "flicker" in out[0]["suggestion_note"]


def test_dead_stretch_is_a_note_with_a_time_and_no_patch(cfg):
    f = _finding("dead_stretch", "timeline", frames=(90, 180))
    f["time_range_s"] = [3.0, 6.03]
    out = S.annotate([f], _ctx(cfg))[0]
    assert out["suggestion"] is None and "3.0-6.0 s" in out["suggestion_note"] and "t_s 4.52" in out["suggestion_note"]


def test_focus_low_gets_a_bounded_camera_patch_that_improves_the_framing(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["camera"]["vfov_deg"] = 12.0                                  # too tight: the landmark line falls out of frame
    cfg["camera"]["pitch_deg"] = -18.0
    roi = S.landmark_roi(cfg)
    assert roi == (0.0, 0.0, 40.0)
    f = _finding("focus_visible", "focus")
    base = S.framing_score(cfg, roi, [0.0, 0.3, 0.6])
    out = S.annotate([f], _ctx(cfg, proxy_fn=lambda p: (0.3, 0.5)))[0]
    assert base < 1.0
    patch = out["suggestion"]
    assert patch and set(patch) == {"camera"}
    after = S.framing_score(merge_patch(cfg, patch), roi, [0.0, 0.3, 0.6])
    assert after >= base + S.MIN_GAIN
    cam = patch["camera"]
    if "vfov_deg" in cam:
        assert S.BOUNDS["vfov_deg"][0] <= cam["vfov_deg"] <= S.BOUNDS["vfov_deg"][1]
    if "pitch_deg" in cam:
        assert S.BOUNDS["pitch_deg"][0] <= cam["pitch_deg"] <= S.BOUNDS["pitch_deg"][1]


def test_focus_low_without_a_better_camera_is_null_with_the_reason(cfg):
    out = S.annotate([_finding("focus_visible", "focus")], _ctx(cfg))[0]       # already well framed
    assert out["suggestion"] is None and "layers" in out["suggestion_note"]


def test_no_landmark_height_means_no_camera_suggestion(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["camera"]["drama"].pop("pivot")
    out = S.annotate([_finding("focus_visible", "focus")], _ctx(cfg))[0]
    assert out["suggestion"] is None and "height" in out["suggestion_note"]


def test_key_iou_low_nudges_the_camera_toward_the_silhouette(cfg):
    cfg = copy.deepcopy(cfg)
    mask = np.zeros((480, 270), bool)
    mask[150:420, 150:200] = True                                      # a tall figure right of centre, low
    key = {"id": "k1", "t_s": 5.0, "mask": mask}
    roi = S.landmark_roi(cfg)
    f = _finding("key_iou", "keys", frames=(150, 150), key="k1", polarity="figure")
    before = S.key_cost(cfg, roi, 150 / 450, S._key_box(mask))
    out = S.annotate([f], _ctx(cfg, keys=[key], proxy_fn=lambda p: (0.3, 0.5)))[0]
    assert out["suggestion"] and "camera" in out["suggestion"]
    after = S.key_cost(merge_patch(cfg, out["suggestion"]), roi, 150 / 450, S._key_box(mask))
    assert after < before


def test_shift_text_clears_the_ui_with_the_smallest_move():
    h, w = 400, 200
    text = np.zeros((h, w), bool)
    text[200:240, 20:180] = True
    ui = np.zeros((h, w), bool)
    ui[220:400, :] = True                                              # the interface covers the lower part
    dy, before, after = S.shift_text(text, ui, 0.0, (50, 390))
    assert before > 0.4 and dy is not None and dy < 0 and after == 0.0
    assert abs(dy) <= 24 + S.SHIFT_STEP_PX                              # about the 20 px that overlap, in 12 px steps
    # nothing fits inside the safe zone
    assert S.shift_text(text, ui, 0.0, (195, 245))[0] is None


def test_text_overlap_with_the_interface_moves_block_top(cfg):
    cfg = copy.deepcopy(cfg)
    o = cfg["output"]
    H, W = o["height"], o["width"]
    top = cfg["text"]["block_top"]
    text = np.zeros((H, W), bool)
    text[top:top + 200, 80:W - 80] = True
    ui = np.zeros((H, W), bool)
    ui[top + 150:H, :] = True
    f = _finding("ui_overlap", "text")
    out = S.annotate([f], _ctx(cfg, ui=ui, text=[text] * 450, limits={"ui_overlap_max": 0.0}))[0]
    new = out["suggestion"]["text"]["block_top"]
    assert new < top and new >= cfg["text"].get("safe_top", 0)
    assert out["suggestion"] == {"text": {"block_top": new}}


def test_text_over_a_key_silhouette_moves_the_text(cfg):
    cfg = copy.deepcopy(cfg)
    o = cfg["output"]
    H, W = o["height"], o["width"]
    top = cfg["text"]["block_top"]
    text = np.zeros((H, W), bool)
    text[top:top + 160, 100:W - 100] = True
    km = np.zeros((96, 54), bool)
    km[int(96 * top / H) + 2:int(96 * (top + 160) / H) + 2 + 20, 10:44] = True
    key = {"id": "k2", "t_s": 5.0, "mask": km}
    f = _finding("key_text_overlap", "keys", frames=(150, 150), key="k2", polarity="figure")
    out = S.annotate([f], _ctx(cfg, keys=[key], text=[text] * 450, limits={"key_text_overlap_max": 0.05}))[0]
    assert out["suggestion"] is None or out["suggestion"]["text"]["block_top"] != top
    assert out["suggestion_note"]


def test_a_failing_suggester_never_breaks_the_evaluation():
    out = S.annotate([_finding("focus_visible", "focus")], {"cfg": None})[0]
    assert out["suggestion"] is None and out["suggestion_note"]


def test_the_runner_applies_the_suggestion_of_the_first_blocking_finding(cfg):
    from src.agent import runner
    out = S.annotate([_finding("ui_overlap", "text")], _ctx(cfg))
    out[0]["suggestion"] = {"text": {"block_top": 1100}}
    patch, src = runner._suggestion(runner._blocking(out))
    assert patch == {"text": {"block_top": 1100}} and src is out[0]


def _with_preset(cfg, preset="three_tier", kind="fountain"):
    cfg = copy.deepcopy(cfg)
    cfg["landmarks"][0].update({"type": kind, "preset": preset})
    cfg["camera"]["drama"].pop("pivot", None)
    return cfg


def test_hero_height_comes_from_the_landmark_preset_when_the_scene_has_none(cfg):
    c = _with_preset(cfg)
    assert S.preset_height(c["landmarks"][0]) == pytest.approx(7.8)           # the preset's _expected height
    roi = S.landmark_roi(c)
    assert roi is not None and roi[2] == pytest.approx(7.8)
    bare = copy.deepcopy(cfg)
    bare["camera"]["drama"].pop("pivot", None)
    assert S.preset_height(bare["landmarks"][0]) is None                       # no preset: defaults are not the landmark


def test_hero_height_falls_back_to_mesh_bounds(cfg, monkeypatch):
    import src.agent.camera_fit as CF
    box = CF.box_mesh(77.0, 10.0)
    monkeypatch.setattr(CF, "landmark_mesh", lambda lm: (box, "fake"))
    assert S.preset_height({"type": "x", "params": {"a": 1}}) == pytest.approx(77.0)
    assert S.preset_height({"type": "x"}) is None                               # no preset or params: nothing to measure


def test_key_mask_is_loaded_from_the_scene_keys_when_the_context_has_none(cfg, synth):
    out = S.key_spec({"cfg": cfg, "keys": [], "root": synth["root"]}, "k1")
    assert out is not None and out["mask"].dtype == bool and out["mask"].any() and out["t_s"] == cfg["keys"][0]["t_s"]
    assert S.key_spec({"cfg": cfg, "keys": [], "root": synth["root"]}, "nope") is None


def test_key_iou_finding_without_keys_in_context_still_gets_a_camera_suggestion(cfg, synth):
    cfg = copy.deepcopy(cfg)
    cfg["landmarks"][0]["height_m"] = 120.0
    f = _finding("key_iou", "keys", frames=(150, 150), key="k1", polarity="figure")
    out = S.annotate([f], _ctx(cfg, keys=[], root=synth["root"]))[0]
    assert "needs the key mask" not in out["suggestion_note"]
    assert out["suggestion"] is None or "camera" in out["suggestion"]


def test_unreachable_key_says_so_and_offers_alternatives(cfg, synth):
    cfg = copy.deepcopy(cfg)
    cfg["landmarks"][0]["height_m"] = 120.0
    mask = np.zeros((480, 270), bool)
    mask[:60, :60] = True                                                      # a corner blob: no tower makes it
    f = _finding("key_iou", "keys", frames=(150, 150), key="k1", polarity="figure")
    out = S.annotate([f], _ctx(cfg, keys=[{"id": "k1", "t_s": 5.0, "mask": mask}]))[0]
    note = out["suggestion_note"]
    assert "cannot reach" in note and "layers" in note and "another view" in note and "real keys" in note


def test_text_that_moving_cannot_fix_gets_a_smaller_font_candidate(cfg):
    cfg = copy.deepcopy(cfg)
    o = cfg["output"]
    H, W = o["height"], o["width"]
    cfg["text"]["line1"] = {"text": "x", "size": 84}
    cfg["text"]["line2"] = {"text": "y", "size": 60}
    top, lo, hi = cfg["text"]["block_top"], 0, H
    cfg["text"].update(safe_top=lo, safe_bottom=hi)

    def render(c, frame):                                   # text height follows line1.size: 3 px of height per px of size
        m = np.zeros((H, W), bool)
        m[top:top + 3 * c["text"]["line1"]["size"], 100:W - 100] = True
        return m

    avoid = np.zeros((H, W), bool)
    avoid[top + 160:H, :] = True                            # the whole lower frame: a shift cannot clear the tall block
    avoid[:top, :] = True                                   # ...nor the top
    f = _finding("ui_overlap", "text")
    out = S.annotate([f], _ctx(cfg, ui=avoid, text=lambda i: render(cfg, i), text_for=render, limits={"ui_overlap_max": 0.2}))[0]
    sug = out["suggestion"]
    assert sug and sug["text"]["line1"]["size"] in (76, 67, 59) and all(v["size"] >= S.MIN_FONT_PX for k, v in sug["text"].items() if k.startswith("line"))
    assert "size" in out["suggestion_note"]
    # no text_for, or a floor hit: the note says to shorten the lines
    out2 = S.annotate([f], _ctx(cfg, ui=avoid, text=lambda i: render(cfg, i), limits={"ui_overlap_max": 0.0}))[0]
    assert out2["suggestion"] is None and "shorten" in out2["suggestion_note"]


# ----------------------------------------------------------------------------- safe camera suggestions
def _camera_finding():
    return _finding("focus_visible", "focus")


def _tight(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["camera"]["vfov_deg"] = 12.0
    cfg["camera"]["pitch_deg"] = -18.0
    return cfg


def test_camera_patch_the_proxy_does_not_back_is_parked_not_suggested(cfg):
    out = S.annotate([_camera_finding()], _ctx(_tight(cfg), proxy_fn=lambda p: (0.40, 0.31)))[0]
    assert out["suggestion"] is None and out["validated"] is False
    assert out["unvalidated_suggestion"]["camera"] and "NOT validated" in out["suggestion_note"]


def test_camera_patch_without_a_proxy_is_unvalidated(cfg):
    out = S.annotate([_camera_finding()], _ctx(_tight(cfg)))[0]       # the synthetic scene has no hero mesh or key proxy
    assert out["suggestion"] is None and out["validated"] is False and out["unvalidated_suggestion"]


def test_camera_patch_below_the_margin_is_parked(cfg):
    out = S.annotate([_camera_finding()], _ctx(_tight(cfg), proxy_fn=lambda p: (0.40, 0.41)))[0]
    assert out["suggestion"] is None and out["validated"] is False
    ok = S.annotate([_camera_finding()], _ctx(_tight(cfg), proxy_fn=lambda p: (0.40, 0.45)))[0]
    assert ok["suggestion"]["camera"] and ok["validated"] is True and ok["suggestion_validation"]["method"] == "proxy"


def test_non_camera_suggestions_are_untouched(cfg):
    f = _finding("dead_stretch", "timeline")
    f["time_range_s"] = [3.0, 6.0]
    out = S.annotate([f], _ctx(cfg, proxy_fn=lambda p: (1.0, 0.0)))[0]
    assert "validated" not in out


def test_rejected_patches_are_not_offered_again_for_the_same_post_key(cfg, tmp_path):
    ctx = _ctx(_tight(cfg), proxy_fn=lambda p: (0.3, 0.6))
    first = S.annotate([_camera_finding()], ctx)[0]
    patch = first["suggestion"]
    assert patch
    S.remember_rejected(tmp_path, "post1", patch, "test")
    S.remember_rejected(tmp_path, "post1", patch, "test again")                # idempotent
    assert len(S.load_rejected(tmp_path, "post1")) == 1 and S.load_rejected(tmp_path, "other") == []
    again = S.annotate([_camera_finding()], {**ctx, "rejected": S.load_rejected(tmp_path, "post1")})[0]
    assert again["suggestion"] is None and again["validated"] is False and "rejected" in again["suggestion_note"]
    fresh = S.annotate([_camera_finding()], {**ctx, "rejected": S.load_rejected(tmp_path, "other")})[0]
    assert fresh["suggestion"] == patch


def test_verify_by_render_keeps_only_what_raises_the_mean_key_iou(cfg, tmp_path):
    ctx = _ctx(_tight(cfg), proxy_fn=lambda p: (0.3, 0.6), root=tmp_path, post_key="p9")
    fs = S.annotate([_camera_finding()], ctx)
    patch = fs[0]["suggestion"]
    calls = []

    def worse(patches):
        calls.append(patches)
        return [0.41, 0.30]                                                     # the pilot's z_m case: every key fell

    out = S.verify_by_render(fs, ctx, worse)[0]
    assert calls == [[{}, patch]] and out["suggestion"] is None and out["validated"] is False
    assert out["unvalidated_suggestion"] == patch and "REJECTED" in out["suggestion_note"]
    assert S.load_rejected(tmp_path, "p9")[0]["patch"] == patch
    better = S.verify_by_render(fs, ctx, lambda ps: [0.41, 0.44])[0]
    assert better["suggestion"] == patch and better["validated"] is True and better["suggestion_validation"]["method"] == "render"
    marginal = S.verify_by_render(fs, ctx, lambda ps: [0.41, 0.42])[0]          # +0.01 < 0.02
    assert marginal["suggestion"] is None
    busy = S.verify_by_render(fs, ctx, lambda ps: None)[0]                      # GPU busy: the proxy result stands, said
    assert busy["suggestion"] == patch and "Not render-verified" in busy["suggestion_note"]

    def boom(ps):
        raise RuntimeError("no gpu")
    assert S.verify_by_render(fs, ctx, boom)[0]["suggestion"] == patch


def test_verify_renders_at_most_two_patches(cfg):
    ctx = _ctx(cfg)
    fs = [{"suggestion": {"camera": {"vfov_deg": v}}, "suggestion_note": "n"} for v in (20, 21, 22)]
    seen = []
    S.verify_by_render(fs, ctx, lambda ps: seen.append(ps) or [0.4] * len(ps))
    assert len(seen[0]) == 1 + S.MAX_VERIFY_PATCHES


def test_every_finding_has_alternatives_and_suggestion_is_the_first(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["camera"]["vfov_deg"] = 12.0
    cfg["camera"]["pitch_deg"] = -18.0
    out = S.annotate([_finding("flicker", "post"), _finding("focus_visible", "focus")],
                     _ctx(cfg, proxy_fn=lambda p: (0.3, 0.5)))
    assert out[0]["alternatives"] == []
    f = out[1]
    assert f["suggestion"] and 1 <= len(f["alternatives"]) <= S.ALTERNATIVES + 1
    assert f["alternatives"][0]["patch"] == f["suggestion"]
    assert set(f["alternatives"][0]) == {"patch", "note", "validated"}
    gains = [S.framing_score(merge_patch(cfg, a["patch"]), S.landmark_roi(cfg), [0.0, 0.3, 0.6]) for a in f["alternatives"]]
    assert len({str(a["patch"]) for a in f["alternatives"]}) == len(gains)


def test_alternatives_are_never_validated_without_the_proxy_check(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["camera"]["vfov_deg"] = 12.0
    cfg["camera"]["pitch_deg"] = -18.0
    out = S.annotate([_finding("focus_visible", "focus")], _ctx(cfg, proxy_fn=lambda p: (0.5, 0.3)))[0]   # proxy says no
    assert out["suggestion"] is None
    assert out["alternatives"] and all(a["validated"] is False for a in out["alternatives"])


def test_distinction_alternatives_build_patches_from_the_evidence():
    f = {"evidence": {"alternative": {"recipe": "fg_x", "recipe_plane": "fg", "look": "l2", "atmosphere": "a2"}}}
    got = S.distinction_alternatives(f, {"extends": ["looks/l1", "regions/r", "deliver/d"]})
    assert got[0]["patch"] == {"planes": {"fg": {"recipe": "fg_x"}}}
    assert got[1]["patch"] == {"extends": ["looks/l2", "regions/r", "atmospheres/a2", "deliver/d"]}
    assert all(a["validated"] is False for a in got)
    assert S.distinction_alternatives({"evidence": {}}, {}) == []
