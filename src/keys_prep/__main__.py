"""python -m src.keys_prep k1.jpg k2.png k3.png --out <dir>"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import prepare_key


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="src.keys_prep", description="Convert drawings into valid key silhouettes.")
    ap.add_argument("images", nargs=3, metavar="IMG", help="three images, in order: k1 k2 k3")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--width", type=int, default=1080)
    ap.add_argument("--height", type=int, default=1920)
    ap.add_argument("--fit", choices=("pad", "crop"), default="pad")
    ap.add_argument("--invert", action="store_true", help="force inversion (default: automatic)")
    a = ap.parse_args(argv)
    bad = 0
    for i, img in enumerate(a.images, 1):
        dst = Path(a.out) / f"k{i}.png"
        r = prepare_key(img, dst, a.width, a.height, invert=a.invert, fit=a.fit)
        print(f"{img} -> {dst}: black {100 * r['black_ratio']:.1f}%, inverted={r['inverted']}, fit={r['fit']}")
        for w in r["warnings"]:
            print(f"  warning: {w}")
        for e in r["errors"]:
            print(f"  ERROR: {e}")
        bad += bool(r["errors"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
