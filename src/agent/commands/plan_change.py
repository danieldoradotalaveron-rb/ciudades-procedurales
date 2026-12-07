"""``cli plan-change <slug> patch.json``: what a JSON Merge Patch would redo, without touching the scene."""
from __future__ import annotations

import json

NAME = "plan-change"
HELP = "report the stages, frames and time a merge patch would redo (writes nothing)"
NEEDS_SCENE = True


def add_arguments(p):
    p.add_argument("patch", help="JSON Merge Patch file (RFC 7386) over scene.json")


def run(args) -> int:
    from src.agent.patch import plan_change
    try:
        rep = plan_change(args.slug, json.load(open(args.patch)))
    except (ValueError, KeyError, TypeError, OSError) as e:
        print(f"[plan-change] cannot plan: {e}")
        return 1
    if not rep["stages"]:
        print("[plan-change] no stage changes: nothing to redo")
        return 0
    for s, e in rep["estimate"].items():
        print(f"  {s:7s} {e['frames']:5d} frames  ~{e['seconds']:8.1f} s  ({e['source']})")
    print(f"[plan-change] redo {','.join(rep['stages'])}: {rep['frames']} frames, ~{rep['seconds']:.0f} s")
    return 0
