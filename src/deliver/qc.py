"""Deterministic media probing and delivery-profile checks."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess
from typing import Any, Mapping, Sequence


class ProbeError(RuntimeError):
    """Raised when ffprobe cannot inspect a media file."""


@dataclass(frozen=True)
class Issue:
    """One profile mismatch suitable for JSON reports."""

    code: str
    message: str
    expected: Any = None
    actual: Any = None
    severity: str = "error"
    stream: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def probe(path: str | Path, *, ffprobe_bin: str = "ffprobe") -> dict[str, Any]:
    """Return ffprobe's JSON document for *path*.

    The call is deliberately small and synchronous so callers can cache its
    result alongside an encoded deliverable.
    """

    media = Path(path)
    if not media.is_file():
        raise FileNotFoundError(media)
    command = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(media),
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        raise ProbeError(f"cannot execute {ffprobe_bin!r}: {exc}") from exc
    if completed.returncode:
        detail = completed.stderr.strip() or "ffprobe failed without diagnostics"
        raise ProbeError(f"ffprobe failed for {media}: {detail}")
    try:
        document = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ProbeError("ffprobe returned invalid JSON") from exc
    if not isinstance(document, dict) or not isinstance(document.get("streams"), list):
        raise ProbeError("ffprobe JSON has no streams array")
    document["probe_command"] = command
    return document


def load_profile(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        profile = json.load(handle)
    return _validate_profile(profile)


def _positive_number(value: Any, label: str) -> None:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a positive number")
    try:
        number = float(value)
        valid = math.isfinite(number) and number > 0
    except (TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError(f"{label} must be a positive number")


def _validate_profile(profile: Any) -> dict[str, Any]:
    if (
        not isinstance(profile, dict)
        or not isinstance(profile.get("name"), str)
        or not profile["name"]
    ):
        raise ValueError("a delivery profile must be a JSON object with a non-empty name")
    for section in ("format", "video"):
        value = profile.get(section)
        if value is not None and not isinstance(value, Mapping):
            raise ValueError(f"delivery profile {section} must be an object")
    audio = profile.get("audio")
    if audio is not None and not isinstance(audio, Mapping):
        raise ValueError("delivery profile audio must be an object or null")
    video = profile.get("video") or {}
    for key in ("width", "height"):
        if key in video:
            _positive_number(video[key], f"video.{key}")
            if not isinstance(video[key], int):
                raise ValueError(f"video.{key} must be an integer")
    if "fps" in video:
        _positive_number(video["fps"], "video.fps")
    if "fps_tolerance" in video:
        if isinstance(video["fps_tolerance"], bool):
            raise ValueError("video.fps_tolerance must be non-negative")
        try:
            tolerance = float(video["fps_tolerance"])
        except (TypeError, ValueError) as exc:
            raise ValueError("video.fps_tolerance must be non-negative") from exc
        if not math.isfinite(tolerance) or tolerance < 0:
            raise ValueError("video.fps_tolerance must be non-negative")
    allowed_fps = video.get("allowed_fps", [])
    if not isinstance(allowed_fps, list):
        raise ValueError("video.allowed_fps must be an array")
    for rate in allowed_fps:
        _positive_number(rate, "video.allowed_fps item")
    colour = video.get("colour", {})
    if not isinstance(colour, Mapping):
        raise ValueError("video.colour must be an object")
    if audio is not None:
        if "required" in audio and not isinstance(audio["required"], bool):
            raise ValueError("audio.required must be boolean")
        for key in ("sample_rate", "channels"):
            if key in audio:
                _positive_number(audio[key], f"audio.{key}")
                if not isinstance(audio[key], int):
                    raise ValueError(f"audio.{key} must be an integer")
    format_spec = profile.get("format") or {}
    allowed_names = format_spec.get("allowed_names", [])
    if not isinstance(allowed_names, list) or not all(
        isinstance(name, str) and name for name in allowed_names
    ):
        raise ValueError("format.allowed_names must be an array of non-empty strings")
    return profile


def _stream(document: Mapping[str, Any], codec_type: str) -> Mapping[str, Any] | None:
    for candidate in document.get("streams", []):
        if isinstance(candidate, Mapping) and candidate.get("codec_type") == codec_type:
            return candidate
    return None


def _frame_rate(stream: Mapping[str, Any]) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = stream.get(key)
        if raw in (None, "", "0/0"):
            continue
        try:
            return float(Fraction(str(raw)))
        except (ValueError, ZeroDivisionError):
            continue
    return None


def _issue(
    issues: list[Issue],
    code: str,
    message: str,
    expected: Any,
    actual: Any,
    *,
    stream: str | None = None,
    severity: str = "error",
) -> None:
    issues.append(Issue(code, message, expected, actual, severity, stream))


def _check_value(
    issues: list[Issue],
    data: Mapping[str, Any],
    key: str,
    expected: Any,
    code: str,
    *,
    stream: str,
) -> None:
    if expected is not None and data.get(key) != expected:
        _issue(
            issues,
            code,
            f"{stream} {key} does not match the delivery profile",
            expected,
            data.get(key),
            stream=stream,
        )


def check_profile(
    probe_result: Mapping[str, Any], profile: Mapping[str, Any] | str | Path
) -> list[Issue]:
    """Compare raw ffprobe JSON with a declarative profile."""

    if not isinstance(probe_result, Mapping):
        raise ValueError("probe result must be an object")
    if isinstance(profile, (str, Path)):
        profile = load_profile(profile)
    else:
        profile = _validate_profile(profile)
    streams = probe_result.get("streams")
    if not isinstance(streams, list):
        raise ValueError("probe result must contain a streams array")
    if not isinstance(probe_result.get("format", {}), Mapping):
        raise ValueError("probe result format must be an object")
    issues: list[Issue] = []
    video_spec = profile.get("video")
    video = _stream(probe_result, "video")
    if video_spec:
        if video is None:
            _issue(issues, "video.missing", "required video stream is missing", True, False)
        else:
            for key in ("width", "height", "codec_name", "pix_fmt"):
                _check_value(
                    issues,
                    video,
                    key,
                    video_spec.get(key),
                    f"video.{key}",
                    stream="video",
                )
            rate = _frame_rate(video)
            allowed_rates: Sequence[float] = video_spec.get("allowed_fps", [])
            target_rate = video_spec.get("fps")
            tolerance = float(video_spec.get("fps_tolerance", 0.02))
            if target_rate is not None and (rate is None or abs(rate - float(target_rate)) > tolerance):
                _issue(issues, "video.fps", "video frame rate does not match", target_rate, rate, stream="video")
            elif allowed_rates and (
                rate is None or not any(abs(rate - float(item)) <= tolerance for item in allowed_rates)
            ):
                _issue(issues, "video.fps", "video frame rate is not allowed", list(allowed_rates), rate, stream="video")
            colour = video_spec.get("colour", {})
            for key, expected in colour.items():
                _check_value(issues, video, key, expected, f"video.{key}", stream="video")

    audio_spec = profile.get("audio")
    audio = _stream(probe_result, "audio")
    if audio_spec is None:
        if audio is not None:
            _issue(issues, "audio.unexpected", "profile does not permit audio", False, True, stream="audio")
    elif audio_spec.get("required", True) and audio is None:
        _issue(issues, "audio.missing", "required audio stream is missing", True, False)
    elif audio is not None:
        for key in ("codec_name", "sample_rate", "channels"):
            expected = audio_spec.get(key)
            actual = audio.get(key)
            if key in {"sample_rate", "channels"} and actual is not None:
                try:
                    actual = int(actual)
                except (TypeError, ValueError):
                    pass
            if expected is not None and actual != expected:
                _issue(issues, f"audio.{key}", f"audio {key} does not match", expected, actual, stream="audio")

    format_spec = profile.get("format", {})
    if format_spec:
        actual_names = set(str(probe_result.get("format", {}).get("format_name", "")).split(","))
        allowed_names = set(format_spec.get("allowed_names", []))
        if allowed_names and actual_names.isdisjoint(allowed_names):
            _issue(
                issues,
                "format.name",
                "container is not allowed",
                sorted(allowed_names),
                sorted(actual_names),
            )
    return issues
