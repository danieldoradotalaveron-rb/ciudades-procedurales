"""Deterministic, CPU-only perceptual metrics for image sequences."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

try:  # OpenCV is preferred, but every public metric has a NumPy fallback.
    import cv2  # type: ignore
except ImportError:  # pragma: no cover - exercised by tests through monkeypatching
    cv2 = None


EPS = np.float32(1e-7)

DEFAULT_THRESHOLDS: dict[str, float | int] = {
    "motion_min": 0.002,
    "opening_motion_min": 0.002,
    "flicker_max": 0.12,
    "focus_visible_min": 0.25,
    "focus_saliency_min": 1.0,
    "ui_overlap_max": 0.05,
    "mobile_contrast_min": 0.10,
    "dark_ratio_max": 0.85,
    "loop_seam_max": 0.08,
    "event_change_min": 0.025,
    "dark_luma": 0.08,
    "mobile_width": 270,
    "histogram_bins": 16,
    "min_run_frames": 1,
}


def _as_rgb_float(image: np.ndarray) -> np.ndarray:
    arr = np.asarray(image)
    if arr.ndim == 2:
        arr = np.repeat(arr[..., None], 3, axis=-1)
    if arr.ndim != 3 or arr.shape[-1] < 3:
        raise ValueError("an image must have shape (H, W, 3) or (H, W)")
    arr = arr[..., :3].astype(np.float32, copy=False)
    if np.issubdtype(np.asarray(image).dtype, np.integer) or float(arr.max(initial=0.0)) > 1.0:
        arr = arr / np.float32(255.0)
    return np.clip(arr, 0.0, 1.0)


def _luminance(image: np.ndarray) -> np.ndarray:
    rgb = _as_rgb_float(image)
    return (
        rgb[..., 0] * np.float32(0.2126)
        + rgb[..., 1] * np.float32(0.7152)
        + rgb[..., 2] * np.float32(0.0722)
    )


def _flow(prev_gray: np.ndarray, curr_gray: np.ndarray) -> np.ndarray | None:
    if cv2 is None:
        return None
    return cv2.calcOpticalFlowFarneback(
        np.asarray(prev_gray * 255.0, dtype=np.uint8),
        np.asarray(curr_gray * 255.0, dtype=np.uint8),
        None,
        0.5,
        3,
        15,
        3,
        5,
        1.2,
        0,
    )


def motion_energy(previous: np.ndarray, current: np.ndarray) -> float:
    """Return mean optical-flow displacement, normalised by frame diagonal.

    When OpenCV is unavailable the mean absolute luminance delta is returned.
    Both paths are dimensionless and in the useful range 0..1.
    """

    prev = _luminance(previous)
    curr = _luminance(current)
    if prev.shape != curr.shape:
        raise ValueError("consecutive frames must have equal dimensions")
    flow = _flow(prev, curr)
    if flow is None:
        return float(np.mean(np.abs(curr - prev)))
    magnitude = np.sqrt(np.sum(flow.astype(np.float32) ** 2, axis=-1))
    diagonal = np.hypot(*prev.shape)
    return float(np.mean(magnitude) / max(diagonal, 1.0))


def flicker(previous: np.ndarray, current: np.ndarray) -> float:
    """Measure temporal luminance residual after dense-flow compensation."""

    prev = _luminance(previous)
    curr = _luminance(current)
    if prev.shape != curr.shape:
        raise ValueError("consecutive frames must have equal dimensions")
    flow = _flow(prev, curr)
    if flow is None:
        return float(np.mean(np.abs(curr - prev)))
    height, width = prev.shape
    xx, yy = np.meshgrid(
        np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32)
    )
    # Farneback maps pixels in previous -> current. Sample current at that
    # destination and compare it to the previous luminance.
    aligned_current = cv2.remap(
        curr,
        xx + flow[..., 0],
        yy + flow[..., 1],
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT,
    )
    return float(np.mean(np.abs(aligned_current - prev)))


def _box_blur(array: np.ndarray, size: int = 3) -> np.ndarray:
    if cv2 is not None:
        return cv2.blur(array.astype(np.float32), (size, size))
    radius = size // 2
    padded = np.pad(array, radius, mode="reflect")
    result = np.zeros_like(array, dtype=np.float32)
    for y in range(size):
        for x in range(size):
            result += padded[y : y + array.shape[0], x : x + array.shape[1]]
    return result / np.float32(size * size)


def spectral_residual_saliency(image: np.ndarray) -> np.ndarray:
    """Return a normalised spectral-residual saliency map (Hou & Zhang)."""

    gray = _luminance(image).astype(np.float32)
    if float(np.ptp(gray)) <= float(EPS):
        return np.zeros_like(gray, dtype=np.float32)
    spectrum = np.fft.fft2(gray)
    amplitude = np.abs(spectrum)
    log_amplitude = np.log(amplitude + EPS)
    residual = log_amplitude - _box_blur(log_amplitude, 3)
    reconstructed = np.fft.ifft2(np.exp(residual + 1j * np.angle(spectrum)))
    saliency = _box_blur(np.abs(reconstructed).astype(np.float32) ** 2, 5)
    saliency -= np.min(saliency)
    maximum = float(saliency.max(initial=0.0))
    if maximum > 0.0:
        saliency /= np.float32(maximum)
    return saliency.astype(np.float32, copy=False)


def _srgb_to_oklab(image: np.ndarray) -> np.ndarray:
    rgb = _as_rgb_float(image)
    linear = np.where(
        rgb <= 0.04045,
        rgb / 12.92,
        ((rgb + 0.055) / 1.055) ** 2.4,
    )
    lms = linear @ np.asarray(
        [
            [0.4122214708, 0.2119034982, 0.0883024619],
            [0.5363325363, 0.6806995451, 0.2817188376],
            [0.0514459929, 0.1073969566, 0.6299787005],
        ],
        dtype=np.float32,
    )
    lms = np.cbrt(lms)
    return lms @ np.asarray(
        [
            [0.2104542553, 1.9779984951, 0.0259040371],
            [0.7936177850, -2.4285922050, 0.7827717662],
            [-0.0040720468, 0.4505937099, -0.8086757660],
        ],
        dtype=np.float32,
    )


def oklab_histogram(image: np.ndarray, bins: int = 16) -> dict[str, list[float]]:
    """Return per-channel, unit-sum Oklab histograms."""

    if bins < 2:
        raise ValueError("bins must be at least 2")
    lab = _srgb_to_oklab(image)
    ranges = ((0.0, 1.0), (-0.5, 0.5), (-0.5, 0.5))
    result: dict[str, list[float]] = {}
    for channel, name, value_range in zip(range(3), ("L", "a", "b"), ranges):
        counts, _ = np.histogram(lab[..., channel], bins=bins, range=value_range)
        total = max(int(counts.sum()), 1)
        result[name] = (counts.astype(np.float64) / total).tolist()
    return result


def dark_ratio(image: np.ndarray, threshold: float = 0.08) -> float:
    """Return the fraction of pixels darker than a display-luminance threshold."""

    return float(np.mean(_luminance(image) < threshold))


def focus_visible(mask: np.ndarray, reference_area: float | None = None) -> float:
    """Estimate visible focus area relative to a supplied/reference maximum area."""

    values = np.clip(np.asarray(mask, dtype=np.float32), 0.0, 1.0)
    area = float(values.sum())
    if reference_area is None:
        reference_area = float(np.count_nonzero(values > 0.0))
    return float(np.clip(area / max(float(reference_area), float(EPS)), 0.0, 1.0))


def ui_overlap(subject_mask: np.ndarray, interface_mask: np.ndarray) -> float:
    """Return the fraction of visible subject pixels covered by interface zones."""

    subject = np.clip(np.asarray(subject_mask, dtype=np.float32), 0.0, 1.0)
    interface = np.asarray(interface_mask, dtype=np.float32) > 0.0
    if subject.shape != interface.shape:
        raise ValueError("subject and interface masks must have equal dimensions")
    return float(np.sum(subject * interface) / max(float(subject.sum()), float(EPS)))


def _resize_gray(gray: np.ndarray, width: int) -> np.ndarray:
    if width <= 0:
        raise ValueError("mobile width must be positive")
    if gray.shape[1] <= width:
        return gray.astype(np.float32, copy=False)
    height = max(1, round(gray.shape[0] * width / gray.shape[1]))
    if cv2 is not None:
        return cv2.resize(gray, (width, height), interpolation=cv2.INTER_AREA)
    image = Image.fromarray(np.asarray(np.clip(gray, 0.0, 1.0) * 255, dtype=np.uint8))
    return np.asarray(image.resize((width, height), Image.Resampling.BOX), dtype=np.float32) / 255.0


def mobile_contrast(
    image: np.ndarray, mask: np.ndarray | None = None, width: int = 270
) -> float:
    """Return robust Michelson contrast after reduction to mobile display size."""

    gray = _resize_gray(_luminance(image), width)
    samples = gray.reshape(-1)
    if mask is not None:
        mask_values = np.asarray(mask, dtype=np.float32)
        if mask_values.shape != _luminance(image).shape:
            raise ValueError("contrast mask must match the frame dimensions")
        resized_mask = _resize_gray(mask_values, gray.shape[1])
        selected = resized_mask > 0.25
        background = resized_mask < 0.05
        if np.any(selected) and np.any(background):
            foreground_luma = float(np.average(gray[selected], weights=resized_mask[selected]))
            background_luma = float(np.mean(gray[background]))
            return float(
                abs(foreground_luma - background_luma)
                / max(foreground_luma + background_luma, float(EPS))
            )
    low, high = np.percentile(samples, (5.0, 95.0))
    return float((high - low) / max(high + low, float(EPS)))


def loop_seam(last_frame: np.ndarray, first_frame: np.ndarray) -> float:
    """Return mean display-luminance discontinuity at the loop join."""

    last = _luminance(last_frame)
    first = _luminance(first_frame)
    if last.shape != first.shape:
        raise ValueError("loop endpoint frames must have equal dimensions")
    return float(np.mean(np.abs(last - first)))


def _natural_key(path: Path) -> tuple[Any, ...]:
    import re

    return tuple(int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name))


def load_frames(frames_dir: str | Path) -> tuple[list[Path], list[np.ndarray]]:
    """Load naturally sorted PNG frames as display-referred float RGB arrays."""

    directory = Path(frames_dir)
    paths = sorted(
        (path for path in directory.iterdir() if path.is_file() and path.suffix.lower() == ".png"),
        key=_natural_key,
    ) if directory.is_dir() else []
    if not paths:
        raise ValueError(f"no PNG frames found in {directory}")
    frames = [np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0 for path in paths]
    shape = frames[0].shape
    if any(frame.shape != shape for frame in frames[1:]):
        raise ValueError("all frames must have equal dimensions")
    return paths, frames


def _load_mask_value(value: Any, frame_count: int, shape: tuple[int, int]) -> list[np.ndarray]:
    if isinstance(value, (str, Path)):
        path = Path(value)
        if path.is_dir():
            candidates = sorted(path.glob("*.npy"), key=_natural_key)
            value = [np.load(item, allow_pickle=False) for item in candidates]
        else:
            value = np.load(path, allow_pickle=False)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, np.ndarray)):
        loaded = [
            np.load(Path(item), allow_pickle=False) if isinstance(item, (str, Path)) else np.asarray(item)
            for item in value
        ]
        value = np.stack(loaded) if loaded else np.empty((0, *shape), dtype=np.float32)
    array = np.asarray(value, dtype=np.float32)
    if array.ndim == 2:
        array = np.repeat(array[None, ...], frame_count, axis=0)
    if array.shape != (frame_count, *shape):
        raise ValueError(
            f"mask must have shape {shape} or {(frame_count, *shape)}, got {array.shape}"
        )
    return [np.clip(array[index], 0.0, 1.0) for index in range(frame_count)]


def load_masks(
    masks: Mapping[str, Any] | str | Path | None,
    frame_count: int,
    shape: tuple[int, int],
) -> dict[str, list[np.ndarray]]:
    """Load focus/text/ui masks from a mapping or a conventional directory.

    A directory can contain ``focus_*.npy``, ``text_*.npy`` and ``ui_*.npy``;
    one static ``<role>.npy`` is broadcast across the sequence.
    """

    if masks is None:
        return {}
    values: dict[str, Any]
    if isinstance(masks, Mapping):
        values = dict(masks)
    else:
        directory = Path(masks)
        if not directory.is_dir():
            raise ValueError("masks must be a role mapping or a directory")
        values = {}
        for role in ("focus", "text", "ui"):
            static = directory / f"{role}.npy"
            per_frame = sorted(directory.glob(f"{role}_*.npy"), key=_natural_key)
            if static.exists():
                values[role] = static
            elif per_frame:
                values[role] = per_frame
    unknown = set(values) - {"focus", "text", "ui"}
    if unknown:
        raise ValueError(f"unknown mask roles: {', '.join(sorted(unknown))}")
    return {
        role: _load_mask_value(value, frame_count, shape)
        for role, value in values.items()
    }


def _fps_from_timeline(timeline: Any) -> float:
    if isinstance(timeline, Mapping):
        if "fps" in timeline:
            return float(timeline["fps"])
        output = timeline.get("output")
        if isinstance(output, Mapping) and "fps" in output:
            return float(output["fps"])
    return 30.0


def _events_from_timeline(timeline: Any) -> list[Mapping[str, Any]]:
    if isinstance(timeline, Sequence) and not isinstance(timeline, (str, bytes)):
        return [item for item in timeline if isinstance(item, Mapping)]
    if isinstance(timeline, Mapping):
        events = timeline.get("events", timeline.get("timeline", []))
        if isinstance(events, Sequence) and not isinstance(events, (str, bytes)):
            return [item for item in events if isinstance(item, Mapping)]
    return []


def _runs(indices: list[int], minimum: int) -> list[tuple[int, int]]:
    if not indices:
        return []
    runs: list[tuple[int, int]] = []
    start = previous = indices[0]
    for index in indices[1:]:
        if index != previous + 1:
            if previous - start + 1 >= minimum:
                runs.append((start, previous))
            start = index
        previous = index
    if previous - start + 1 >= minimum:
        runs.append((start, previous))
    return runs


def _severity(value: float, limit: float, mode: str) -> str:
    severe = value < limit * 0.5 if mode == "min" else value > limit * 2.0
    return "alta" if severe else "media"


def _finding(
    start: int,
    end: int,
    fps: float,
    component: str,
    finding: str,
    severity: str,
    metric: str,
    requires: list[str],
    evidence_extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {"metric": metric, "frames": [start, end]}
    if evidence_extra:
        evidence.update(evidence_extra)
    return {
        "time_range_s": [round(start / fps, 6), round((end + 1) / fps, 6)],
        "component": component,
        "finding": finding,
        "severity": severity,
        "evidence": evidence,
        "requires": requires,
        "source": "metric",
    }


def evaluate(
    frames_dir: str | Path,
    masks: Mapping[str, Any] | str | Path | None = None,
    timeline: Any = None,
    thresholds: Mapping[str, float | int | None] | None = None,
) -> dict[str, Any]:
    """Evaluate a PNG sequence and return JSON-serialisable curves/findings.

    ``thresholds`` overrides :data:`DEFAULT_THRESHOLDS`. Setting a threshold
    value to ``None`` disables that family of findings while preserving its
    curve (useful to let the integrating pipeline own policy).
    """

    paths, frames = load_frames(frames_dir)
    count = len(frames)
    height, width = frames[0].shape[:2]
    loaded_masks = load_masks(masks, count, (height, width))
    fps = _fps_from_timeline(timeline)
    if fps <= 0:
        raise ValueError("timeline fps must be positive")
    limits: dict[str, float | int | None] = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        limits.update(thresholds)
    bins = int(limits["histogram_bins"] or 16)
    mobile_width = int(limits["mobile_width"] or 270)
    dark_luma = float(limits["dark_luma"] or 0.08)

    motion = [0.0]
    flicker_curve = [0.0]
    for index in range(1, count):
        motion.append(motion_energy(frames[index - 1], frames[index]))
        flicker_curve.append(flicker(frames[index - 1], frames[index]))

    saliency_maps = [spectral_residual_saliency(frame) for frame in frames]
    saliency_peak = [
        float(np.max(saliency) / max(float(np.mean(saliency)), float(EPS)))
        for saliency in saliency_maps
    ]
    focus_masks = loaded_masks.get("focus")
    text_masks = loaded_masks.get("text")
    ui_masks = loaded_masks.get("ui")
    if focus_masks:
        reference_area = max(float(mask.sum()) for mask in focus_masks)
        focus_curve: list[float | None] = [
            focus_visible(mask, reference_area) for mask in focus_masks
        ]
        focus_saliency: list[float | None] = []
        for saliency, mask in zip(saliency_maps, focus_masks):
            selected = mask > 0.0
            ratio = (
                float(np.average(saliency[selected], weights=mask[selected]))
                / max(float(np.mean(saliency)), float(EPS))
                if np.any(selected)
                else 0.0
            )
            focus_saliency.append(ratio)
    else:
        focus_curve = [None] * count
        focus_saliency = [None] * count

    def overlaps(subject: list[np.ndarray] | None) -> list[float | None]:
        if subject is None or ui_masks is None:
            return [None] * count
        return [ui_overlap(item, ui) for item, ui in zip(subject, ui_masks)]

    focus_overlap = overlaps(focus_masks)
    text_overlap = overlaps(text_masks)
    contrast_masks = focus_masks if focus_masks else text_masks
    contrast = [
        mobile_contrast(frame, contrast_masks[index] if contrast_masks else None, mobile_width)
        for index, frame in enumerate(frames)
    ]
    luminance = [float(np.mean(_luminance(frame))) for frame in frames]
    seam = loop_seam(frames[-1], frames[0])

    curves: dict[str, Any] = {
        "frame_indices": list(range(count)),
        "time_s": [round(index / fps, 6) for index in range(count)],
        "motion_energy": motion,
        "flicker": flicker_curve,
        "saliency_peak": saliency_peak,
        "focus_saliency": focus_saliency,
        "oklab_histogram": [oklab_histogram(frame, bins) for frame in frames],
        "dark_ratio": [dark_ratio(frame, dark_luma) for frame in frames],
        "focus_visible": focus_curve,
        "focus_ui_overlap": focus_overlap,
        "text_ui_overlap": text_overlap,
        "mobile_contrast": contrast,
        "luminance": luminance,
        "loop_seam": seam,
    }

    findings: list[dict[str, Any]] = []
    minimum_run = max(1, int(limits["min_run_frames"] or 1))

    checks: list[tuple[str, list[float | None], str, str, str, list[str]]] = [
        ("motion_min", [None, *motion[1:]], "min", "camera", "tramo sin energía de movimiento", ["render", "post", "encode"]),
        ("flicker_max", flicker_curve, "max", "post", "parpadeo temporal", ["post", "encode"]),
        ("dark_ratio_max", curves["dark_ratio"], "max", "grading", "exceso de píxeles oscuros", ["post", "encode"]),
        ("mobile_contrast_min", contrast, "min", "grading", "contraste insuficiente a tamaño móvil", ["post", "encode"]),
        ("focus_visible_min", focus_curve, "min", "focus", "oclusión del foco", ["render", "post", "encode"]),
        ("focus_saliency_min", focus_saliency, "min", "composition", "el foco pierde la saliencia", ["render", "post", "encode"]),
        ("ui_overlap_max", focus_overlap, "max", "focus", "foco solapado por la interfaz", ["render", "post", "encode"]),
        ("ui_overlap_max", text_overlap, "max", "text", "texto solapado por la interfaz", ["text", "encode"]),
    ]
    for threshold_name, values, mode, component, label, requires in checks:
        configured = limits.get(threshold_name)
        if configured is None:
            continue
        limit = float(configured)
        failures = [
            index
            for index, value in enumerate(values)
            if value is not None and ((value < limit) if mode == "min" else (value > limit))
        ]
        for start, end in _runs(failures, minimum_run):
            numeric = [float(value) for value in values[start : end + 1] if value is not None]
            worst = min(numeric) if mode == "min" else max(numeric)
            evidence_value = round(worst, 6)
            localized_requires = [
                f"render:{start}-{end}" if requirement == "render" else requirement
                for requirement in requires
            ]
            findings.append(
                _finding(
                    start,
                    end,
                    fps,
                    component,
                    f"{label} ({evidence_value:.3f}; límite {limit:.3f})",
                    _severity(worst, limit, mode),
                    threshold_name.removesuffix("_min").removesuffix("_max"),
                    localized_requires,
                    {"value": evidence_value, "threshold": limit},
                )
            )

    seam_limit = limits.get("loop_seam_max")
    if seam_limit is not None and seam > float(seam_limit):
        findings.append(
            _finding(
                count - 1,
                count - 1,
                fps,
                "loop",
                f"salto visible en la costura ({seam:.3f}; límite {float(seam_limit):.3f})",
                _severity(seam, float(seam_limit), "max"),
                "loop_seam",
                [f"render:{count - 1},0", "post", "encode"],
                {"value": round(seam, 6), "threshold": float(seam_limit), "frames": [count - 1, 0]},
            )
        )

    opening_limit = limits.get("opening_motion_min")
    opening_end = min(count, max(1, int(round(fps))))
    if opening_limit is not None and max(motion[:opening_end]) < float(opening_limit):
        value = max(motion[:opening_end])
        findings.append(
            _finding(
                0,
                opening_end - 1,
                fps,
                "timeline",
                f"primer segundo sin energía de movimiento ({value:.3f})",
                _severity(value, float(opening_limit), "min"),
                "motion_energy",
                [f"render:0-{opening_end - 1}", "post", "encode"],
                {"value": round(value, 6), "threshold": float(opening_limit)},
            )
        )

    event_limit = limits.get("event_change_min")
    if event_limit is not None:
        for event in _events_from_timeline(timeline):
            if "t_s" not in event:
                continue
            start = int(np.clip(round(float(event["t_s"]) * fps), 0, count - 1))
            end_s = float(event.get("end_s", float(event["t_s"]) + float(event.get("dur_s", 1.0 / fps))))
            end = int(np.clip(np.ceil(end_s * fps) - 1, start, count - 1))
            before = max(0, start - 1)
            luminance_delta = max(abs(luminance[index] - luminance[before]) for index in range(start, end + 1))
            response = max(luminance_delta, max(motion[start : end + 1]))
            if response < float(event_limit):
                event_name = str(event.get("id", event.get("type", "event")))
                findings.append(
                    _finding(
                        start,
                        end,
                        fps,
                        str(event.get("type", "timeline")),
                        f"el evento {event_name} no produce un cambio perceptible ({response:.3f})",
                        _severity(response, float(event_limit), "min"),
                        "event_change",
                        [f"render:{start}-{end}", "post", "encode"],
                        {"event": event_name, "value": round(response, 6), "threshold": float(event_limit)},
                    )
                )

    return {
        "curves": curves,
        "findings": sorted(
            findings,
            key=lambda item: (item["evidence"]["frames"][0], item["component"]),
        ),
    }
