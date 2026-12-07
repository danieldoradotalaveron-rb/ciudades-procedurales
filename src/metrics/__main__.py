"""Command line entry point for ``python -m src.metrics``."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

from .core import evaluate


def _json_file(path: str | None) -> Any:
    if path is None:
        return None
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _keys_main(argv: list[str]) -> int:
    from .silhouette import evaluate_keys, parse_keys_arg

    parser = argparse.ArgumentParser(prog="python -m src.metrics keys", description="Score the three key silhouettes.")
    parser.add_argument("frames_dir", help="directory containing the PNG sequence")
    parser.add_argument("--keys", required=True, help="k1.png@2.5,k2.png@8.6[:void],... (image@seconds)")
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--text-mask", help=".npy text-block mask (H x W)")
    parser.add_argument("--out", help="write the report JSON here (default: stdout)")
    args = parser.parse_args(argv)
    text = None if args.text_mask is None else np.load(args.text_mask)
    report = evaluate_keys(args.frames_dir, parse_keys_arg(args.keys), args.fps, text)
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.out:
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    import sys

    raw = sys.argv[1:] if argv is None else list(argv)
    if raw and raw[0] == "keys":
        return _keys_main(raw[1:])
    if raw and raw[0] == "temporal":
        from .temporal import main as temporal_main

        return temporal_main(raw[1:])
    parser = argparse.ArgumentParser(description="Evaluate temporal perceptual metrics on PNG frames.")
    parser.add_argument("frames_dir", help="directory containing the PNG sequence")
    parser.add_argument("--masks", help="directory with focus/text/ui .npy masks")
    parser.add_argument("--timeline", help="timeline JSON (optional; default fps is 30)")
    parser.add_argument("--thresholds", help="JSON object overriding metric thresholds")
    parser.add_argument("--out", required=True, help="output report JSON")
    args = parser.parse_args(raw)

    timeline = _json_file(args.timeline)
    thresholds = _json_file(args.thresholds)
    if thresholds is not None and not isinstance(thresholds, dict):
        parser.error("--thresholds must contain a JSON object")
    report = evaluate(args.frames_dir, args.masks, timeline, thresholds)
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
