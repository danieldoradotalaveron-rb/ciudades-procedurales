"""Temporal metrics: event perception, opening hook and dead stretches."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from .core import (
    _events_from_timeline,
    _finding,
    _fps_from_timeline,
    _luminance,
    _runs,
    load_frames,
    motion_energy,
)

_EPS = 1e-4


def _motion_curve(frames: Sequence[np.ndarray]) -> np.ndarray:
    """Per-frame motion energy; entry 0 repeats entry 1 (no predecessor)."""

    if len(frames) < 2:
        return np.zeros(len(frames), dtype=np.float64)
    curve = np.zeros(len(frames), dtype=np.float64)
    for index in range(1, len(frames)):
        curve[index] = motion_energy(frames[index - 1], frames[index])
    curve[0] = curve[1]
    return curve


def _luma_curve(frames: Sequence[np.ndarray]) -> np.ndarray:
    return np.array([float(np.mean(_luminance(frame))) for frame in frames], dtype=np.float64)


def event_perception(
    frames: Sequence[np.ndarray],
    fps: float,
    events: Sequence[Mapping[str, Any]],
    window_s: float = 0.5,
    luma_min: float = 0.03,
    motion_ratio_min: float = 1.5,
    luma_peak_min: float = 0.01,
    max_extent_s: float = 3.0,
    motion: np.ndarray | None = None,
    luma: np.ndarray | None = None,
) -> list[dict[str, Any]]:
    """Compare the window after each event with the window before it.

    An event also counts as perceived when the luminance deviates from the pre-event mean by at least
    ``luma_peak_min`` at any frame of its extent (``end_s`` / ``dur_s`` / ``stutter_end_s`` / ``dark_end_s``, at
    most ``max_extent_s`` long): a one-frame flash or a slow fade is invisible to a 0.5 s mean.

    ``motion`` / ``luma`` are the per-frame curves when the caller already has them (they cost an optical flow
    per frame); otherwise they are computed from ``frames``.
    """

    luma = _luma_curve(frames) if luma is None else np.asarray(luma, dtype=np.float64)
    motion = _motion_curve(frames) if motion is None else np.asarray(motion, dtype=np.float64)
    count = len(frames)
    span = max(1, int(round(window_s * fps)))
    results: list[dict[str, Any]] = []
    for event in events:
        t_s = float(event["t_s"])
        centre = int(round(t_s * fps))
        before = np.arange(max(0, centre - span), min(count, centre))
        after = np.arange(max(0, centre), min(count, centre + span + 1))
        stops = [float(event[k]) for k in ("end_s", "stutter_end_s", "dark_end_s") if isinstance(event.get(k), (int, float))]
        if isinstance(event.get("dur_s"), (int, float)):
            stops.append(t_s + float(event["dur_s"]))
        stop = min(max([t_s + window_s, *stops]), t_s + max_extent_s)
        extent = np.arange(max(0, centre), min(count, int(round(stop * fps)) + 1))
        peak = float(np.max(np.abs(luma[extent] - np.mean(luma[before])))) if len(before) and len(extent) else 0.0
        if len(before) == 0 or len(after) == 0:
            delta, ratio = 0.0, 1.0
        else:
            delta = float(np.mean(luma[after]) - np.mean(luma[before]))
            ratio = float(
                (np.mean(motion[after]) + _EPS) / (np.mean(motion[before]) + _EPS)
            )
        results.append(
            {
                "id": event.get("id"),
                "t_s": t_s,
                "luma_delta": delta,
                "motion_ratio": ratio,
                "luma_peak": peak,
                "perceived": bool(abs(delta) >= luma_min or ratio >= motion_ratio_min or peak >= luma_peak_min),
            }
        )
    return results


def hook(
    frames: Sequence[np.ndarray],
    fps: float,
    first_s: float = 1.0,
    motion_min: float = 0.002,
    contrast_min: float = 0.05,
    motion_curve: np.ndarray | None = None,
) -> dict[str, Any]:
    """Mean motion and contrast of the first seconds; finding if both are low."""

    count = min(len(frames), max(1, int(round(first_s * fps))))
    curve = _motion_curve(frames[: count + 1]) if motion_curve is None else np.asarray(motion_curve)
    motion = float(np.mean(curve[:count]))
    contrast = float(np.mean([np.std(_luminance(frames[i])) for i in range(count)]))
    findings: list[dict[str, Any]] = []
    if motion < motion_min and contrast < contrast_min:
        findings.append(
            _finding(
                0,
                count - 1,
                fps,
                "timeline",
                "El arranque es estatico y de bajo contraste: no engancha.",
                "alta",
                "hook",
                ["opening_motion", "contrast"],
                {"motion": motion, "contrast": contrast},
            )
        )
    return {"motion": motion, "contrast": contrast, "findings": findings}


def dead_stretches(
    frames: Sequence[np.ndarray],
    fps: float,
    min_s: float = 1.5,
    threshold: float | None = None,
    motion: np.ndarray | None = None,
) -> list[list[float]]:
    """Time ranges of at least ``min_s`` with motion at or below ``threshold``."""

    motion = _motion_curve(frames) if motion is None else np.asarray(motion, dtype=np.float64)
    if len(motion) == 0:
        return []
    if threshold is None:
        threshold = float(np.percentile(motion, 20)) * 0.5
    low = [int(i) for i in np.flatnonzero(motion <= threshold)]
    minimum = max(1, int(np.ceil(min_s * fps - 1e-9)))
    return [[start / fps, (end + 1) / fps] for start, end in _runs(low, minimum)]


def temporal_report(
    frames: Sequence[np.ndarray],
    fps: float,
    events: Sequence[Mapping[str, Any]] = (),
    motion: np.ndarray | None = None,
    luma: np.ndarray | None = None,
) -> dict[str, Any]:
    """Run the three metrics and gather findings in the core format.

    ``motion`` / ``luma`` are optional precomputed per-frame curves (entry 0 of ``motion`` repeats entry 1); passing
    them avoids three optical-flow passes over the sequence.
    """

    motion = _motion_curve(frames) if motion is None else np.asarray(motion, dtype=np.float64)
    luma = _luma_curve(frames) if luma is None else np.asarray(luma, dtype=np.float64)
    perception = event_perception(frames, fps, events, motion=motion, luma=luma)
    opening = hook(frames, fps, motion_curve=motion)
    dead = dead_stretches(frames, fps, motion=motion)
    findings = list(opening["findings"])
    for item in perception:
        if not item["perceived"]:
            frame = min(len(frames) - 1, max(0, int(round(item["t_s"] * fps))))
            findings.append(
                _finding(
                    frame,
                    frame,
                    fps,
                    "timeline",
                    f"El evento {item['id']} no se percibe (sin cambio de luz ni de movimiento).",
                    "media",
                    "event_perception",
                    ["event_change"],
                    {"luma_delta": item["luma_delta"], "motion_ratio": item["motion_ratio"]},
                )
            )
    for t0, t1 in dead:
        start = int(round(t0 * fps))
        end = int(round(t1 * fps)) - 1
        findings.append(
            _finding(
                start,
                end,
                fps,
                "timeline",
                "Tramo muerto: casi sin movimiento.",
                "media",
                "dead_stretch",
                ["motion"],
            )
        )
    return {
        "fps": fps,
        "events": perception,
        "hook": {"motion": opening["motion"], "contrast": opening["contrast"]},
        "dead_stretches": dead,
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.metrics temporal")
    parser.add_argument("frames_dir")
    parser.add_argument("--fps", type=float, default=None)
    parser.add_argument("--events", help="JSON list of {id, t_s} (or a timeline object)")
    parser.add_argument("--out", help="write the report here instead of stdout")
    args = parser.parse_args(argv)

    events: list[Mapping[str, Any]] = []
    fps = args.fps
    if args.events:
        data = json.loads(Path(args.events).read_text(encoding="utf-8"))
        events = [e for e in _events_from_timeline(data) if "t_s" in e]
        if fps is None and isinstance(data, Mapping):
            fps = _fps_from_timeline(data)
    if fps is None:
        fps = 30.0
    _, frames = load_frames(args.frames_dir)
    text = json.dumps(temporal_report(frames, fps, events), ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
