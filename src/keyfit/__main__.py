"""``python -m src.keyfit <command>``:

    footprints [--family F] [--json]        the footprint table of the library (K0)
    decompose <key.png> [--out overlay.png] [--horizon-y N]    blobs of a key silhouette (K1)
"""
from __future__ import annotations

import argparse
import json
import sys

from .footprints import FAMILIES, catalog


def _fmt(r) -> str:
    return f"{r[0]:g}..{r[1]:g}"


def _footprints(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.keyfit footprints")
    ap.add_argument("--family", choices=FAMILIES, default=None)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    rows = catalog(args.family)
    if args.json:
        json.dump(rows, sys.stdout, indent=1)
        print()
        return 0
    print(f"{'id':<58} {'kind':<16} {'aspect':<13} {'height_m':<15} {'width_m':<15} {'anchor':<7} {'opacity':<7} blob")
    for r in rows:
        print(f"{r['id']:<58} {r['kind']:<16} {_fmt(r['aspect_range']):<13} {_fmt(r['height_m_range']):<15} "
              f"{_fmt(r['width_m_range']):<15} {r['anchor']:<7} {r['opacity']:<7} {'y' if r['blob_candidate'] else 'n'}")
    print(f"{len(rows)} elements")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "footprints":
        return _footprints(argv[1:])
    if argv and argv[0] == "decompose":
        from .decompose import main as dmain

        return dmain(argv[1:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
