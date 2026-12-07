# barcelona-sagrada: notes (pilot, provisional keys)

Run on branch `b/b15`, 25 Oct. Keys are PROVISIONAL (simple shapes), so the IoU values below are indicative only.

## Timings

| Step | Command | Seconds |
| --- | --- | --- |
| 1 | `cli fetch` (Overpass, 2 transient 504s retried by the tool; no cache copied) | 364 wall (OSM 351.7, DEM ICGC MET2 12.1); 29,946 buildings, 1,536 roads |
| 2 | `cli layout --write` | 19 |
| 3 | `cli camera-fit --write` (proxy, 600 evals) | 56 |
| 4 | `cli validate` | 0.2 |
| 5 | `cli run --until playblast` | 47.6 (playblast render 26.9 s); stopped by the gate: k2 IoU 0.42 < 0.45 |
| 5 | `cli playblast-eval` | 0.2 |
| 5 | render 21 key frames (`evaluate --list-frames`) | 8 (0.3-0.6 s/frame, GPU free) |
| 5 | `cli post` 21 frames | 10 |
| 5 | `cli evaluate --keys-only` | 3 |

## IoU per key

| State | k1 (2.5 s) | k2 (8.6 s) | k3 (12.4 s) | high findings |
| --- | --- | --- | --- | --- |
| Before camera-fit (brief) | 0.36 | 0.32 | 0.39 | n/a |
| Clay playblast after layout + camera-fit (proxy) | 0.50 | 0.42 | 0.49 | 1 (k2) |
| Keys-only, real blocking render, start | 0.41 | 0.38 | 0.44 | 9 |
| Round 1: `text.block_top` 1194 -> 306 (evaluate suggestion; plan-change: loops,encode only) | 0.41 | 0.38 | 0.44 | 7 (text overlap k1, k2 gone; k3 still 21 %) |
| Round 2: `camera-fit --write` again (proxy 0.26/0.23/0.25 -> 0.46/0.50/0.46) | 0.39 | 0.35 | 0.39 | 7 |
| Round 3: revert camera to the round 1 values (apply) | 0.41 | 0.38 | 0.44 | 7 |

Per-key figures are the key frame; the +-0.3 s minimum is 0.01-0.02 lower.

## What worked

- fetch/layout/camera-fit/validate chain ran with no code and no manual edits; layout filled crowds, armour, press, rave, fires, drones, dieselpunk, hero_pass, weather and horizon from OSM (one skipped: `crowds.bridge`, no named bridge in frame).
- Buildings, flat-terrace roofs (the engine now builds them from the regional profile), the hero spire cluster, sea in the lower left and hills: all read. Nothing floats. Rain, the bomber in k3 and the dark foreground read.
- `cli run` gate and `playblast-eval` stopped the run early for the right reason, at 47 s.
- Keys-only evaluation is cheap: 21 frames in 8 s render + 10 s post + 3 s evaluate.
- `plan-change` correctly reported text-only change as loops,encode and a camera change as render..encode.

## What did not

- The proxy objective of `camera-fit` overfits the proxy: a second run raised the proxy IoU (0.25 -> 0.47) while the real render fell (0.41/0.38/0.44 -> 0.39/0.35/0.39). Do not re-run it blindly; `--render` was skipped because the GPU was busy (above 3000 MiB, block A rendering). Reverted in round 3.
- IoU stays far below 0.6 (0.38-0.44): the provisional keys are 33-40 % black, the spire cluster alone covers about half of that (camera-fit says UNREACHABLE: the silhouette needs layers or another view). With definitive keys the result will differ.
- `evaluate` gives no camera suggestion ("needs the key mask and the landmark height") for IoU findings; only the text finding had a suggestion. k3 text overlap (21 %) cannot be solved by moving the block: shorten the lines.
- The hero covers the text block (46-83 % of its mask) after camera-fit.
- At the key frames no fire, crowd, armour or explosion is visible: the frame looks at the tower; the layer positions are chosen by the solver over the whole loop but the layers sit behind the foreground blocks or out of frame. The explosion at 8.6 s (k2) is not seen in f258 or f267. Needs a look at layer placement vs the camera path (layout gives no in-frame check for the fire at the event time).
- Buildings are very tall boxes with a uniform window texture and the camera sees a wall of identical sand-coloured blocks (imputed heights). Measured heights (Catastro) are pending.
- `cli layout` / `camera-fit` / `apply` append the full JSON patch to `brief.md` (about 1,100 lines this run); trimmed here by hand. B-side improvement: write a summary.
- `fetch` OSM is slow (350 s): 504 from overpass-api.de twice, handled by retries.

## Engine requests

None new. The flare, crowds and event-position issues listed in BLOQUE_FINAL no longer reproduced in these runs (render with the data `flare` kept; `blast_1` still uses a fixed `xy` as data).

## 2026-10-25 (session B, branch `b/b15b`): full 450-frame pass, engine with occlusion-aware solver

Keys are still PROVISIONAL; nothing delivered. Commands run from the worktree `../pac-b-b15b` (OSM data copied from `../pac-b-b15`; no network needed).

**Manual workaround (engine bug).** The on-disk scene had an old `rave.centre: {place: ...}` request. It recurses the engine at load time (solve -> fire lights -> explosion_flash -> timeline -> load_config -> resolve -> solve; see Coordinación). I removed that single key by hand; `cli layout` then wrote `rave.centre` as a solved point ([37.1, 82.6]) instead of a request. Remove the workaround when A fixes the recursion.

### Timings

| Command | Seconds |
| --- | --- |
| `cli fetch` (cached OSM, DEM from cache) | 5.3 |
| `cli layout --refine --write` | 42.2 (refine 2 rounds, 39.5; stopped "clean") |
| `cli camera-fit --render --write` | 112.8, then CRASH (see below) |
| `cli camera-fit --write` (proxy only) | 114.0 |
| `cli validate` | 0.3 |
| `cli run --until evaluate --allow-full` round 0 (playblast 69, render 62, post 203, evaluate 145) | 480.6 |
| round 1 (z_m 129.8): playblast 151, render 58, post 191, evaluate 158 | 560.9 |
| round 2 (vfov 24.3, z_m back to 70): 191 / 57 / 182 / 156 | ~600 |
| round 3 (vfov 23.0): 202 / 66 / 179 / 130 | ~590 |

### IoU per key (frame; +-0.3 s minimum is 0.00-0.05 lower) and findings

| Round | change | k1 | k2 | k3 | alta | media |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | layout + proxy camera-fit | 0.426 | 0.364 | 0.414 | 11 | 3 |
| 1 | evaluate suggestion `look_at.z_m` 129.8 | 0.397 | 0.278 | 0.315 | 13 | 3 |
| 2 | evaluate suggestion `vfov_deg` 24.3 (z_m reverted to 70) | 0.464 | 0.428 | 0.474 | 9 | 2 |
| 3 | `vfov_deg` 23.0 (own step) | 0.463 | 0.433 | 0.477 | 10 | 2 |

Kept in scene.json: round 2 (vfov 24.3; round 3 gained nothing and added a finding). Earlier session (pre-occlusion layout): 0.41 / 0.38 / 0.44.

### What I saw (post frames 20, 75, 150, 258, 330, 372, 420; round 0 and round 3)

- Buildings: heights now read as an Eixample block mass with flat roofs and window grids; good. Still a wall of equal sand-coloured blocks in the middle distance, and large black foreground blocks cover the lower 40 %.
- Landmark: the spire cluster is the clear hero; rim-lit, readable. Bomber crosses at k3 (round 0) and reads.
- Fires: small fires on the left horizon and in the middle ground are visible at all three keys (layout reports 4/5 visible); no large fire or plume at the foreground. The explosion at 8.6 s (k2), solved to [15.2, 80.7] "column seen over the roofs", is NOT visible in frame 258/262: no flash, no column above the foreground blocks. Wave and tower_fail are rated "not perceived" (media).
- Crowds and armour: none seen at ground level. Layout skipped all of `crowds` (no park or plaza in frame between camera and landmark: Eixample grid) and the press layout is 0/6 visible at every key; armour/convoy/marches were placed on streets but are hidden behind the foreground blocks.
- Text: not in the post frames (it is composed in `loops`, after `evaluate`), so legibility was not checked visually; the evaluator measures it overlapping the k3 silhouette (20.8 %, placeholder lines).
- Mood: brown-orange sky, rain, embers and smoke, dark noir; reads as intended. Mean luma ~31-46/255.

### What worked

- The chain fetch -> layout --refine -> run ran with no code; the refine step moved fires and found a clean state in 2 rounds.
- The layout now relaxes unresolved requests and reports visibility per key (fires 4/5, press 0/6).
- `vfov_deg` (a small zoom) from the evaluate suggestion gave +0.04 to +0.06 IoU per key.

### What did not

- `camera-fit --render` crashes (B-side bug, `src/agent/camera_fit.py`): `render_check` builds the candidate with `merge_owned_free(raw)`, which drops `fires.large`, and then `FrameContext` -> `static_geometry` does `cfg["fires"]["large"]` -> `KeyError: 'large'`. The proxy result was therefore applied unvalidated (proxy mean 0.319 -> 0.528), but the real render gave 0.43/0.36/0.41 (round 0), like the earlier overfit lesson. Fix: keep the layout's `fires.large` in the render check.
- Evaluate suggestion `look_at.z_m` 129.8 made every key worse (round 1) and it still comes back as the suggestion after rounds 2 and 3: suggestions that move the camera need to be checked by render before being trusted.
- `mobile_contrast` is 0.000-0.03 in all rounds (limit 0.10), no suggestion ("no safe data-derived patch"). The metric is |hero luma - mean of the rest| / sum, and the dark spire cluster sits at the same mean luma as the dark scene; this is a look question (lift the hero or darken the rest), not fixed.
- 3 rounds could not take any key above 0.5 against 0.6 required.

### Remaining high findings (round 2 state) and why

- Mobile contrast (grading) over most of the loop: look decision, no patch; keys are provisional.
- k1/k2/k3 silhouette (IoU 0.46/0.43/0.47 < 0.6) and hold (< 0.5): the provisional shapes cover 33-40 % of the frame and the spire cluster alone about half; camera-fit says UNREACHABLE. Wait for the real keys.
- k3 text over the silhouette (20.8 %): placeholder lines; shorten or move once the text is final.

### Engine/layout requests

- (A) `rave.centre` `{place}` recursion still open (workaround above).
- (A, layout input) Explosion at k2 is occluded by the foreground blocks even after the solver ("column seen over the roofs" with see_height_m); worth checking the solver's visibility at `at_s` against the final render.
- (B, own) camera-fit `--render` KeyError above; `crowds` for a gridded city without parks (use a street-based arena).
