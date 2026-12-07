"""``cli mood <slug> <name>``: put a mood (look, atmosphere, damage, camera, planes, events) into a scene as one patch."""
from __future__ import annotations

import json

NAME = "mood"
HELP = "bind look, atmosphere, damage, camera, plane recipes and events in one merge patch (--list shows the moods)"
NEEDS_SCENE = True


def add_arguments(p):
    p.add_argument("name", nargs="?", default=None, help="mood name (see --list)")
    p.add_argument("--list", action="store_true", help="print the moods and exit")
    p.add_argument("--write", action="store_true", help="apply the patch to scene.json (refused if it does not validate)")
    p.add_argument("--out", default=None, help="write the merge patch to this file instead of stdout")
    p.add_argument("--seed", type=int, default=None, help="seed for plane and event draws (default: the scene seed)")
    p.add_argument("--density", type=float, default=None, help="0..1 density for every plane (default: each recipe's own)")


def run(args) -> int:
    from src.agent import mood as M
    if args.list:
        for n in M.names():
            print(M.summary(n))
        return 0
    if not args.name:
        print(f"[mood] give a mood name; available: {', '.join(M.names())}")
        return 2
    from src.agent.patch import apply_patch, merge_patch
    from src.core.scene import paths
    p = paths(args.slug)
    raw = json.loads(p.scene_json.read_text())
    try:
        patch = M.build_patch(args.name, raw, seed=args.seed, density=args.density)
    except M.MoodError as e:
        print(f"[mood] {e}")
        return 2
    if args.write:
        if merge_patch(raw, patch) == raw:
            print(f"[mood] {args.slug}: mood {args.name} is already applied; nothing to do")
            return 0
        res = apply_patch(args.slug, patch, cmd=f"mood {args.name}")
        if not res["ok"]:
            for e in res["errors"]:
                print("  ERROR", e)
            print(f"[mood] {args.slug}: refused, scene.json untouched")
            return 1
        print(f"[mood] {args.slug}: mood {args.name} applied; stages to redo: {','.join(res['stages']) or 'none'}")
        return 0
    text = json.dumps(patch, indent=2, ensure_ascii=False)
    if args.out:
        open(args.out, "w").write(text + "\n")
        print(f"[mood] patch written to {args.out}")
    else:
        print(text)
    return 0
