"""python -m src.events_lib list | show <recipe> | expand <recipe> [--seed N] [--t S]"""
from __future__ import annotations

import json
import sys

from . import expand, load, names


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a[0] if a else "list"
    if cmd == "list":
        print(f"{'recipe':<20} {'type':<14} pending  description")
        for n in names():
            r = load(n)
            print(f"{n:<20} {r['type']:<14} {len(r['pending']):<8} {r['_description']}")
        return 0
    if cmd in ("show", "expand") and len(a) >= 2:
        if cmd == "show":
            print(json.dumps(load(a[1]), indent=2))
            return 0
        opt = dict(zip(a[2::2], a[3::2]))
        print(json.dumps(expand(a[1], int(opt.get("--seed", 0)), float(opt.get("--t", 5.0)), {}), indent=2))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
