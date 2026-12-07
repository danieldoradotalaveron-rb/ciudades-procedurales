"""``cli layout <slug>``: fill the layer blocks of a scene from its place data, camera and landmark."""
from __future__ import annotations

import json
import sys

NAME = "layout"
HELP = "fill every layer block from the place data, camera and landmark (merge patch; --write applies it)"
NEEDS_SCENE = True


def add_arguments(p):
    p.add_argument("--write", action="store_true", help="apply the patch to scene.json (refused if it does not validate)")
    p.add_argument("--out", default=None, help="write the merge patch to this file instead of stdout")
    p.add_argument("--refine", action="store_true",
                   help="after laying out, up to --rounds rounds of: detect point elements (press, fires) that cover the "
                        "focus or the text, re-lay-out only those layers with the spot banned; stops when clean or on budget")
    p.add_argument("--rounds", type=int, default=None, help="refine: max fix rounds (default 3, at most 3)")
    p.add_argument("--max-seconds", type=float, default=None, help="refine: wall-clock budget in seconds (default 600)")
    p.add_argument("--render", action="store_true",
                   help="refine: also render a short blocking sequence (clay viewport, --frames frames) each round and "
                        "report its findings; skipped when nvidia-smi shows the GPU busy")
    p.add_argument("--frames", type=int, default=24, help="refine --render: frames per round (at most 30)")
    p.add_argument("--proportions", default=None, help="proportions file (default presets/layout/proportions.json)")


def run(args) -> int:
    from src.core.scene import paths
    if not (paths(args.slug).root / "data" / "features_local.json").exists():
        print(f"[layout] no place data for {args.slug} (data/features_local.json is missing): "
              f"run `cli fetch {args.slug}` first", file=sys.stderr)
        return 2
    from src.agent.layout import layout_scene, load_proportions
    props = load_proportions(args.proportions) if args.proportions else None
    if args.refine:
        from src.agent import layout as L
        import json as _json
        from src.core.scene import paths
        evaluate_fn = None
        if args.render:
            raw = _json.loads(paths(args.slug).scene_json.read_text())
            evaluate_fn = L.blocking_evaluator(raw, args.frames)
        patch, report = L.refine_scene(
            args.slug, props, evaluate_fn=evaluate_fn,
            max_rounds=min(max(args.rounds if args.rounds is not None else L.REFINE_ROUNDS, 0), L.REFINE_ROUNDS),
            max_seconds=args.max_seconds if args.max_seconds is not None else L.REFINE_SECONDS)
        rf = report["refine"]
        for r in rf["rounds"]:
            moved = f"; moved {','.join(r['moved'])}" if r.get("moved") else ""
            print(f"[layout] refine round {r['round']}: {len(r['findings'])} covering finding(s){moved}", file=sys.stderr)
        print(f"[layout] refine: {'clean' if rf['clean'] else 'NOT clean'} (stop: {rf['stop']}, {rf['seconds']} s; "
              f"budget {rf['budget']['max_rounds']} rounds / {rf['budget']['max_seconds']:g} s)", file=sys.stderr)
    else:
        patch, report = layout_scene(args.slug, props)
    for s in report["skipped"]:
        print(f"[layout] skipped {s['layer']}: {s['reason']}", file=sys.stderr)
    bad = [c["name"] for c in report["checks"] if not c["in_frame"]]
    for n in report["notes"]:
        print(f"[layout] {n}", file=sys.stderr)
    vis = report.get("visibility") or {}
    for layer, slot in (vis.get("layers") or {}).items():
        seen = ", ".join(f"{t}: {n}/{slot['elements']}" for t, n in slot["visible_at"].items())
        print(f"[layout] visible at key times, {layer}: {seen}", file=sys.stderr)
    if bad:
        print(f"[layout] WARNING out of frame: {', '.join(bad)}", file=sys.stderr)
    if args.write:
        from src.agent.patch import apply_patch
        res = apply_patch(args.slug, patch, cmd="layout", skipped=report["skipped"])
        if not res["ok"]:
            for e in res["errors"]:
                print("  ERROR", e)
            print(f"[layout] {args.slug}: refused, scene.json untouched")
            return 1
        print(f"[layout] {args.slug}: applied ({len(report['skipped'])} skipped); stages to redo: "
              f"{','.join(res['stages']) or 'none'}")
        return 0
    text = json.dumps(patch, indent=2, ensure_ascii=False)
    if args.out:
        open(args.out, "w").write(text + "\n")
        print(f"[layout] patch written to {args.out} ({len(report['skipped'])} skipped)")
    else:
        print(text)
    return 0
