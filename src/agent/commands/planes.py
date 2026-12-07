"""``cli planes <slug>``: expand the scene's ``planes`` block into concrete detail groups (B-side route)."""
from __future__ import annotations

import argparse
import json

NAME = "planes"
HELP = "expand scene.planes into concrete details.groups (+ atmosphere now, optional look/events); --write applies"
NEEDS_SCENE = True


def add_arguments(p):
    p.add_argument("--write", action="store_true", help="apply the patch to scene.json (validated, noted in brief.md)")
    p.add_argument("--out", default=None, help="write the merge patch to this file instead of printing it")
    p.add_argument("--apply-atmosphere", action=argparse.BooleanOptionalAction, default=True,
                   help="merge the paired atmosphere's `now` patch (default on)")
    p.add_argument("--apply-look", action=argparse.BooleanOptionalAction, default=False,
                   help="add the paired look to `extends` (default off)")
    p.add_argument("--apply-events", action=argparse.BooleanOptionalAction, default=False,
                   help="expand plane events into `timeline` as engine types (default off)")
    p.add_argument("--park-planes", action="store_true",
                   help="move the planes block to `planes_src` so the engine does not expand it (render works today)")
    p.add_argument("--force", action="store_true", help="write even if the engine already expands planes itself")


def run(args) -> int:
    from src.agent import planes_cmd as pc
    from src.core.scene import paths
    raw = json.loads(paths(args.slug).scene_json.read_text())
    if not pc.planes_block(raw):
        print(f"[planes] {args.slug}: no `planes` block in scene.json")
        return 1
    try:
        exp = pc.expand(raw)
    except ValueError as e:
        print(f"[planes] {e}")
        return 1
    engine = pc.engine_expands(raw, exp)
    patch = pc.build_patch(raw, exp, apply_atmosphere=args.apply_atmosphere, apply_look=args.apply_look,
                           apply_events=args.apply_events, park=args.park_planes)
    print(f"[planes] {args.slug}: {len(exp['groups'])} concrete groups")
    for line in pc.summary_lines(exp):
        print(line)
    if args.write:
        if args.out:
            _save(args.out, patch)
        if engine and not args.force:
            print("[planes] engine expands planes itself; nothing written (use --force to write anyway)")
            return 0
        res = pc.write(args.slug, patch)
        if not res["ok"]:
            for e in res["errors"]:
                print("  ERROR", e)
            print(f"[planes] {args.slug}: refused, scene.json untouched")
            return 1
        print(f"[planes] {args.slug}: written; stages to redo: {','.join(res['stages']) or 'none'}")
        return 0
    if engine:
        print("[planes] note: the engine already expands these planes; --write would do nothing")
    if args.out:
        _save(args.out, patch)
        print(f"[planes] patch written to {args.out}")
    else:
        print(json.dumps(patch, indent=2, ensure_ascii=False))
    return 0


def _save(path, patch) -> None:
    with open(path, "w") as f:
        json.dump(patch, f, indent=2, ensure_ascii=False)
        f.write("\n")
