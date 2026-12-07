"""``cli evaluate <slug>``: localised findings over the current post frames (logic in src/agent/evaluate.py)."""
from __future__ import annotations

import argparse
import json

NAME = "evaluate"
HELP = "metrics over the post frames: curves, findings with requires, silhouette sheet, A/B sheet"
NEEDS_SCENE = True


def add_arguments(parser):
    parser.add_argument("--ui", default="instagram_reels_mask",
                        help="presets/deliver mask for the interface overlap (name or path; '' to skip)")
    parser.add_argument("--thresholds", default=None, help="JSON object overriding thresholds")
    parser.add_argument("--keys-only", action="store_true", default=None,
                        help="judge only the frames around each key time (+-0.3 s) of a partial render; automatic when the "
                             "post frames are not a contiguous f0000.. prefix. Result is marked partial")
    parser.add_argument("--list-frames", action="store_true",
                        help="print the --frames spec to render and post for a --keys-only evaluation, and exit")
    parser.add_argument("--stride", type=int, default=3, help="frame step inside each key window for --list-frames (default 3)")
    parser.add_argument("--playblast", action="store_true", help="evaluate the clay playblast instead (same as `cli playblast-eval`)")
    parser.add_argument("--no-sheets", action="store_true")
    parser.add_argument("--verify-suggestions", action="store_true",
                        help="render the 3 key frames before/after each camera suggestion (<= 3 frames each, GPU polite) and "
                             "keep it only if the mean key IoU rises by 0.02; rejected ones go to evaluations/rejected_suggestions.json")
    parser.add_argument("--distinction", action=argparse.BooleanOptionalAction, default=None,
                        help="compare with the other scenes under scenes/ (C10): a `distinction` section and at most one media "
                             "finding. Default: on only when another scene exists")
    parser.add_argument("--json", action="store_true", help="print the findings as JSON instead of the summary")


def run(args) -> int:
    from src.agent.evaluate import evaluate_scene, format_summary, keys_only_frames
    if getattr(args, "playblast", False):
        from src.agent.commands import playblast_eval
        return playblast_eval.run(args)
    if getattr(args, "list_frames", False):
        frames, spec = keys_only_frames(stride=getattr(args, "stride", 3))
        print(f"{len(frames)} frames: {spec}")
        return 0
    res = evaluate_scene(ui_preset=args.ui or None, thresholds=json.loads(args.thresholds) if args.thresholds else None,
                         sheets=not args.no_sheets, keys_only=getattr(args, "keys_only", None),
                         verify_suggestions=getattr(args, "verify_suggestions", False),
                         distinction=getattr(args, "distinction", None))
    print(json.dumps({k: res[k] for k in ("path", "summary", "findings", "sheets")}, ensure_ascii=False)
          if args.json else format_summary(res))
    return 0
