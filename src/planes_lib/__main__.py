"""python -m src.planes_lib list [--plane xfg] | show NAME | expand NAME [--seed N] [--density D] [--duration-s S]"""
from __future__ import annotations

import argparse
import json
import sys

from . import PLANES, expand_recipe, list_recipes, load_recipe, validate_recipe


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.planes_lib", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("--plane", choices=sorted(PLANES))
    p = sub.add_parser("show")
    p.add_argument("name")
    p = sub.add_parser("expand")
    p.add_argument("name")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--density", type=float, default=1.0)
    p.add_argument("--duration-s", type=float, default=None)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            for r in list_recipes(a.plane):
                print(f"{r['plane']:<4} {r['name']:<28} {r['description']}")
        elif a.cmd == "show":
            bad = validate_recipe(a.name)
            print(json.dumps(load_recipe(a.name), indent=2, ensure_ascii=False))
            if bad:
                print("\n".join(f"INVALID: {b}" for b in bad), file=sys.stderr)
                return 1
        else:
            print(json.dumps(expand_recipe(a.name, a.seed, a.density, duration_s=a.duration_s), indent=2,
                             ensure_ascii=False))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
