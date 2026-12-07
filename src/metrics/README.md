# Temporal perceptual metrics

CPU-only evaluation for a naturally sorted directory of equal-sized PNG frames.

```python
from src.metrics import evaluate

report = evaluate(
    "frames/",
    masks={"focus": focus_nhw, "text": text_nhw, "ui": ui_hw},
    timeline={"fps": 30, "events": [{"id": "flash", "t_s": 0.5, "dur_s": 0.2}]},
    thresholds={"loop_seam_max": 0.05},
)
```

Masks are float/bool `.npy` arrays shaped `H×W` (static) or `N×H×W` (per frame).
Instead of a mapping, pass a directory containing `focus.npy`, `text.npy`, `ui.npy`,
or numbered `<role>_*.npy` files. Values are clipped to 0–1. Focus visibility is
normalised to the largest focus-mask area in the sequence; UI overlap is the
covered fraction of the corresponding focus/text mask.

`report["curves"]` contains movement (Farneback optical flow, with a NumPy frame-
difference fallback), flow-compensated flicker, spectral-residual saliency,
per-frame Oklab histograms, dark ratio, focus visibility/saliency, UI overlaps,
mobile-size contrast, luminance, and the endpoint loop seam. Findings use the
`Hallazgos localizados` contract from `PLAN.md`, without `suggested_patch`.

```bash
python -m src.metrics frames/ --masks masks/ --timeline timeline.json \
  --thresholds thresholds.json --out report.json
```

PNG decoding is local and no data is downloaded. Input images retain their own
copyright/licence; the algorithms do not bundle datasets.

## Key silhouettes

`evaluate_keys(frames_dir, keys, fps, text_mask=None)` scores the three key silhouettes of a scene (IoU at the key
frame ≥ 0.6, ≥ 0.5 across ±0.3 s, text overlap ≤ 5 %; thresholds in `KEY_THRESHOLDS`). The frame is reduced to
360 px wide, blurred 2 px and cut with Otsu on luminance; the key is read as in `src.scene.keys.load_key`
(black < 128). `polarity` is `figure` (key black = dark part), `void` (= light part) or absent (best fit, reported
in `polarity_used`). Findings use the same format as `evaluate`, with `component: "keys"`.

```bash
python -m src.metrics keys frames/ --keys k1.png@2.5,k2.png@8.6,k3.png@12.4 --fps 30 [--text-mask text.npy] [--out keys.json]
```

## Temporal events, hook and dead stretches

`src.metrics.temporal` offers `event_perception`, `hook` and `dead_stretches`
(plus `temporal_report`, which gathers `component: "timeline"` findings).

```bash
python -m src.metrics temporal frames/ --fps 30 --events events.json [--out report.json]
```

`events.json` is a list of `{"id", "t_s"}` (or a timeline object with `events`).
An event is `perceived` when the mean luminance change across it is at least
0.03 or the motion ratio (after/before, 0.5 s windows) is at least 1.5. Dead
stretches default to a threshold of half the 20th percentile of motion energy.

`src/metrics/ab_sheet.py`: `ab_sheet(dir_a, dir_b, frames, out_png, labels, keys)` writes a 1080 px A/B contact sheet (A, B and a false-colour luminance diff with its mean per row; key frames outlined; missing frames shown as "missing").
