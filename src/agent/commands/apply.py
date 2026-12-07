"""``cli apply <slug> patch.json``: write a merge patch into scene.json if it validates, and note it in brief.md."""
from __future__ import annotations

import json

NAME = "apply"
HELP = "apply a JSON Merge Patch to scene.json (refused if the result does not validate)"
NEEDS_SCENE = True


def add_arguments(p):
    p.add_argument("patch", help="JSON Merge Patch file (RFC 7386) over scene.json")


def run(args) -> int:
    from src.agent.patch import apply_patch
    try:
        res = apply_patch(args.slug, json.load(open(args.patch)), cmd="apply")
    except OSError as e:
        print(f"[apply] {e}")
        return 1
    if not res["ok"]:
        for e in res["errors"]:
            print("  ERROR", e)
        print(f"[apply] {args.slug}: refused, scene.json untouched")
        return 1
    print(f"[apply] {args.slug}: applied; stages to redo: {','.join(res['stages']) or 'none'}")
    return 0
