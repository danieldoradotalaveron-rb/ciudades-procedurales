"""``cli playblast-eval <slug>``: camera and rhythm findings on the clay playblast (logic in src/agent/playblast_eval.py)."""
from __future__ import annotations

import json

NAME = "playblast-eval"
HELP = "metrics over the clay playblast (motion, dead stretches, loop seam, hook, key IoU) before rendering light and volumes"
NEEDS_SCENE = True


def add_arguments(parser):
    parser.add_argument("--thresholds", default=None, help="JSON object overriding the playblast thresholds")
    parser.add_argument("--force", action="store_true", help="re-evaluate even if playblast_<hash>.json exists")
    parser.add_argument("--json", action="store_true", help="print the findings as JSON instead of the summary")


def run(args) -> int:
    from src.agent.playblast_eval import evaluate_scene_playblast, format_summary
    res = evaluate_scene_playblast(thresholds=json.loads(args.thresholds) if getattr(args, "thresholds", None) else None,
                                   force=getattr(args, "force", False))
    print(json.dumps({k: res[k] for k in ("path", "summary", "findings", "keys")}, ensure_ascii=False)
          if getattr(args, "json", False) else format_summary(res))
    return 0
