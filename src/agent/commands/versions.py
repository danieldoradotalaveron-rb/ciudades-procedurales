"""``cli versions <slug>``: list the immutable versions, or compare two (logic in src/agent/versions.py)."""
from __future__ import annotations

import json

NAME = "versions"
HELP = "list versions (date, notes, post key, findings) or --compare vA vB (summary + A/B sheet)"
NEEDS_SCENE = True


def add_arguments(parser):
    parser.add_argument("--compare", nargs=2, metavar=("vA", "vB"), help="compare two versions: counts, key IoU, motion, A/B sheet")
    parser.add_argument("--no-sheets", action="store_true", help="with --compare: skip the A/B sheet")
    parser.add_argument("--json", action="store_true", help="print JSON instead of the text summary")


def run(args) -> int:
    from src.agent import versions
    from src.core.scene import paths
    p = paths(args.slug)
    if getattr(args, "compare", None):
        a, b = args.compare
        try:
            res = versions.compare_versions(p, a, b, sheets=not args.no_sheets)
        except KeyError as e:
            print(f"[versions] {e.args[0]}")
            return 1
        print(json.dumps(res, ensure_ascii=False) if args.json else versions.summary_of(res))
        return 0
    rows = versions.list_versions(p)
    print(json.dumps(rows, ensure_ascii=False) if args.json else versions.format_list(args.slug, rows))
    return 0
