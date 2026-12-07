# Agent layer

## `cli evaluate <slug>` (src/agent/evaluate.py)

Reads the post frames of the current stage keys (the longest gap-free `f0000..` prefix; a partial render is evaluated
and flagged), the AOV cache (focus mask), the timeline, the three keys and `presets/deliver/<ui>.json`; writes
`scenes/<slug>/evaluations/<post_key>.json` (curves, findings with `requires` from the stage graph, key rows, event
perception, summary), `<post_key>_silhouettes.png` and, when a version with another post key is on disk,
`<post_key>_ab_<vNNN>.png`. Measured on frames reduced to 360 px wide. About 100 s for 450 frames on CPU.
Thresholds can be overridden per scene in `scene.json::evaluate.thresholds` or with `--thresholds '{...}'`.

### Calibration (thresholds in `THRESHOLDS` and `src.metrics`)

Calibrated 25 Oct against the Paris scene's local frames (no GPU, nothing rendered): `renders/final_raw` (450
frames, no text) and the first 450 frames of `renders/final` (with text). The Paris AOV cache holds 2 of 450
frames, so the focus mask (`focus_visible`, `focus_saliency`, focus/UI overlap) and `cli evaluate` end to end could
not be run on Paris; the scene declares no `keys`, so S1 was exercised only on synthetic frames. Both are covered
by tests and unverified on real renders.

Measured on Paris (360 px frames):

| curve | p5 | median | p95 | max | default limit |
| --- | --- | --- | --- | --- | --- |
| motion_energy (flow px / diagonal) | 0.0003 | 0.0005 | 0.0034 | 0.0104 | `motion_min` 0.002 -> **0.0002** |
| flicker | 0.010 | 0.012 | 0.026 | 0.048 | 0.12 (kept) |
| dark_ratio | 0.09 | 0.22 | 0.27 | 0.28 | 0.85 (kept) |
| mobile_contrast (whole frame) | 0.74 | 0.80 | 0.82 | 0.83 | 0.10 (kept) |
| loop seam (mean abs diff) | | 0.011 | | | 0.08 (kept) |

Decisions:
- `motion_min` 0.002 flagged 4 high-severity "no motion" stretches covering 8.6 s of a film that visibly moves: the
  mean flow of a dark, slow-orbit scene is 0.3-3 px per 1000, so 0.002 sits above its median. 0.0002 is "frozen":
  roughly the p0 of Paris; a still picture gives 0.0000.
- `min_run_frames` 6: a run under 0.2 s is not a finding.
- Event perception (T8) averaged luminance over 0.5 s windows and missed a one-frame flash (+0.024 luminance) and
  slow fades; `event_perception` now also checks the peak deviation from the pre-event mean over the event's extent
  (`luma_peak_min` 0.01). On Paris all timeline events are perceived except the blackout wave (peak 0.009, a
  subtle effect on whole-frame luminance; reported as `media`, left as is).
- The core's `event_change` / `opening_motion` checks are disabled; `event_perception` and `hook` judge the same
  things. A dead stretch that overlaps a `motion` finding is reported once.
- Text mask: `src.pipeline.masks.text_mask` keeps every pixel above 0, which is the whole soft scrim (about 490k
  pixels at 9 s against about 50k for the glyphs), so 25 % of "the text" fell inside the Reels chrome and every
  contrast reading used the scrim. `evaluate.py` renders the text layer itself and keeps pixels above 8 (glyph
  and halo), every 5th frame held. With that, Paris text overlap with the Reels mask is 0.6 % (limit 5 %).

Result on Paris (first loop, with text, Reels mask): 0 high, 1 medium findings. Before calibration: 6 high.

## Suggestions and `cli layout --refine`

* `src/agent/suggest.py`: every finding of `evaluate` has `suggestion` (merge patch or `null`) and `suggestion_note`.
  focus_visible / focus UI overlap and key IoU: a bounded camera nudge (vfov, distance, height, pitch or `look_at.z_m`,
  yaw) scored by a cheap projection proxy, only if it gains at least 0.05; text or key/text overlap: `text.block_top`
  moved inside `safe_top..safe_bottom`; dead stretch, hook, event not perceived, motion: a timeline note, no patch.
* `cli layout <slug> --refine [--rounds N<=3] [--max-seconds S=600] [--render --frames F<=30]`: after the layout, up to
  3 fix rounds of detect (point elements of `press`/`fires` over the landmark or the visible statement block) ->
  re-lay-out only those layers with the spot banned -> stop when no high finding, nothing attributable, or budget
  spent. `--render` adds a clay viewport sequence per round (only if nvidia-smi shows the GPU idle).

## Key-window mode: `cli evaluate --keys-only`

For a short render (5-30 frames) the post sequence has gaps, so the whole-sequence evaluation cannot run. `cli evaluate`
switches to key-window mode by itself when the post frames are not a gap-free `f0000..` prefix (or with `--keys-only`).
It scores each key on the frames present of its +-0.3 s window (polarity by best fit at the key frame): IoU at the key,
minimum IoU over the window, `key_iou` / `key_hold_iou` / `key_text_overlap` findings with `requires` and `suggestion`.
Curves, loop seam, dead stretches, hook and event perception are skipped; the result says `"partial": true` and
`"mode": "keys_only"` and goes to `evaluations/<post_key>_keys.json`.

`cli evaluate <slug> --list-frames [--stride 3]` prints the `--frames` spec to render and post (the key frame and every
3rd frame of its window: 7 per key, 21 for three keys) and the result lists `window_measured` / `window_size` per key.

## Playblast evaluation: `cli playblast-eval <slug>` (or `cli evaluate --playblast`)

`src/agent/playblast_eval.py` decodes `scenes/<slug>/previews/playblast.mp4` (OpenCV, `ffmpeg` pipe as fallback; the
decoder is injectable) and judges the camera and the rhythm in clay, before paying for light and volumes:

* motion energy (mean optical flow / diagonal) and its dead stretches (runs of at least 1.5 s at or below `motion_min`);
* the loop seam: join step against the median step between frames (and the absolute luminance step);
* the hook (first second: motion and contrast);
* key IoU on clay with `polarity` auto at the key frame and over its +-0.3 s window.

The playblast carries an overlay (key outline in red, interface zones, label, timeline bar); `clean_frame` paints it away
with `cv2.inpaint` before measuring. Findings use the evaluate format; `requires` start with `playblast` (a fix is a
camera change, so the playblast is redone first), and `suggestion` comes from `suggest.py` (camera nudges for key IoU;
timeline notes for dead stretches and hook). Result: `evaluations/playblast_<hash>.json` (hash of the video and the keys,
so an unchanged playblast is not re-measured; `--force` re-measures). Per-scene thresholds:
`scene.json::evaluate.playblast_thresholds`, or `--thresholds '{...}'`.

`cli run` uses it as the gate after `playblast`: an `alta` finding stops the run before `render` with the explanation and
the suggested `plan-change`.

### Calibration (25 Oct, on the two playblasts on disk, 450 frames, 270 x 480, 30 fps; no GPU)

| measure | Paris | pilot scene (provisional keys) |
| --- | --- | --- |
| motion median / p5 / p95 | 0.0005 / 0.0003 / 0.0037 | 0.0004 / 0.0002 / 0.0023 |
| loop seam (join / median step) | 0.029 / 0.031 (0.9x) | 0.017 / 0.018 (1.0x) |
| hook motion, contrast | 0.0005, 0.19 | 0.0004, 0.15 |
| key IoU (3 provisional keys, void polarity) | no keys | 0.62 / 0.54 / 0.58, window minimum 0.61 / 0.53 / 0.57 |
| findings | none | 1 medium: dead stretch 5.2-6.8 s (motion about 0.0002) |

Thresholds in `playblast_eval.THRESHOLDS`: `motion_min` 0.0003 (about the p5 of both films; a frozen camera gives 0),
`dead_min_s` 1.5 (twice that is `alta`), `hook_*` 0.0003 / 0.05, `loop_seam_max` 0.08 and `loop_seam_ratio_max` 6 (both
films sit near 1x), `key_iou_min` **0.45** and `key_hold_iou_min` **0.35** against 0.6 / 0.5 on the final frames: clay
has no light or haze to carve the shape and the keys were rough. Sensitivity (pilot, key k1): the IoU peaks at the right
framing (0.62) and falls to 0.53 for a 0.1-of-height vertical shift and to 0.41 for 0.2, so 0.45 flags a framing about
0.15 of the frame height off; horizontal shifts of 0.2 cost 0.03 because the keys are mostly skyline. Caveat: with
`polarity` auto the clay's dark sky counts as "void"; a key whose black is a small figure on a sky will read better.

## Distinction metric (C10): `src/metrics/distinction.py`

`descriptor(frames, scene_cfg, key_frames=)` -> colour (joint Oklab 6x4x4 histogram, marginals, luma/chroma mean and
std), saliency layout (spectral-residual centre, spread, 3x3 grid), composition (sky/far/mid/near row bands: luminance,
edge density, edge share; declared plane recipes and densities) and categorical config sets (layers, landmark presets,
looks, atmospheres, event types and 3 s time buckets, recipes, quantised atmosphere numbers), plus a 125-number vector.
`distance` is a weighted mean (colour 0.35, saliency 0.15, composition 0.20, config 0.30; parts missing on a side are
dropped and the weights renormalised), symmetric, 0 for identical. `catalog_index(scenes_dir)` describes every scene
(newest `renders/post/*/` frames, else `previews/frames/`, else config only), cached in `~/.cache/pac/distinction/`
keyed by sha256(version, scene.json, bytes of the sampled frames). `findings(...)` yields one finding when the nearest
other scene is closer than the threshold: `component: "distinction"`, `time_range_s: null`, severity `media` below half
the threshold and `baja` otherwise (never `alta`), evidence = nearest scene + per-part distances + alternative, and a
`suggestion_note` naming a plane recipe far from the nearest one's content and the least-used look/atmosphere pair.

`cli evaluate --distinction/--no-distinction`: default on only when `scenes/` holds another scene; then the report has a
`distinction` section (threshold, nearest 3) and at most one finding. With no other scene the output is unchanged.
It never fails an evaluation and never blocks `cli run`.

Calibration (25 Oct, Paris `renders/post` frames, 6 sampled; smoke-* and the Barcelona preview clay frames/config):

| pair | distance |
| --- | --- |
| identical frames | 0.000 |
| noise sigma 0.02 / mirrored frame | 0.003 / 0.023 |
| fewer frames of the same film | 0.021 |
| re-grade: gain 0.9 / warm tint 5 % / gamma 1.1 | 0.042 / 0.037 / 0.069 |
| re-grade: brightness x1.3 | 0.112 |
| re-grade: gamma 0.7 / strong tint | 0.207 / 0.254 |
| smoke-lisbon vs smoke-tokyo (same recipe, other city, clay frame) | 0.171 |
| other smoke pairs | 0.19 - 0.56 |
| Paris vs smoke-* | 0.40 - 0.53 |

Threshold `DEFAULT_THRESHOLD = 0.12`: above every mild re-grade (<= 0.11), below the closest distinct pair (0.17). A
copy of a scene with a changed grade is still reported; a different city with the same recipe is not (it differs in
the frames). Few real renders exist, so this is a first calibration: re-run it when more finished scenes exist.

## Run time estimates (`src/agent/patch.py`)

`plan-change` and the suggested fix of `cli run` estimate a redo with the manifest's `s_per_frame` / `seconds` when the
stage has run, and with `DEFAULT_S_PER_FRAME` / `DEFAULT_SECONDS` otherwise. Calibrated on 25 Oct from the manifests of
the main checkout, `../pac-b-b15b` and the 10 `../pac-b-blind` scenes (1080x1920, 450 frames, GPU free):

| Stage | Measured | Default |
|---|---|---|
| render | 0.129-0.334 s/frame over 11 manifests (median ~0.15); 0.75 only with 4 workers on a contended GPU | 0.20 s/frame |
| post | 0.379-0.848 s/frame (median ~0.43) | 0.45 s/frame |
| loops | ~261 s for 1350 frames (post -> loops `updated` stamps of a 3-language scene) | 0.19 s/frame |
| audio, encode | not recorded in any manifest | 30 s, 60 s (unchanged) |
| playblast (clay, 450 frames) | ~190 s in the pilot, 68 s in the blind test with the GPU free | not estimated |

A full redo (render+post+loops+audio+encode) is now ~640 s; before it printed ~2450 s (about 4x the real time).
