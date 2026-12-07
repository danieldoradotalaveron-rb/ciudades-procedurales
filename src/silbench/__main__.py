"""python -m src.silbench run [--split test] [--fitter auto|camera-fit|key-fit] [--budget N] [--limit N] [--name X]

Builds a bench scene per sequence, fits the camera to its three silhouettes and writes docs/SILUETAS_BENCH.md.
CPU only (the fitter's proxy); it needs a base scene with OSM data on disk (presets/silbench/bases.json)."""
from __future__ import annotations

import argparse

from .pack import validate_pack
from .report import write_report
from .run import run_bench


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.silbench", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the bench and write the report")
    r.add_argument("--split", default="test", choices=("train", "val", "test", "all"))
    r.add_argument("--fitter", default="auto", choices=("auto", "camera-fit", "key-fit"))
    r.add_argument("--budget", type=int, default=300, help="fitter evaluations per sequence")
    r.add_argument("--limit", type=int, default=None)
    r.add_argument("--only", default=None, help="comma-separated scene ids")
    r.add_argument("--name", default=None, help="label of the run in the history (default: <split>-<fitter>)")
    r.add_argument("--no-sheets", action="store_true")
    sub.add_parser("validate-pack", help="check the 108 images of pack_v1 against the key contract")
    a = ap.parse_args(argv)
    if a.cmd == "validate-pack":
        errs = validate_pack()
        print("\n".join(errs) or "pack_v1: valid")
        return 1 if errs else 0
    out = run_bench(None if a.split == "all" else a.split, a.fitter, a.budget, a.limit,
                    a.only.split(",") if a.only else None)
    path = write_report(out, a.name or f"{a.split}-{out['meta']['fitter']}", sheets=not a.no_sheets)
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
