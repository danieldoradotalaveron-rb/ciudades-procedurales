"""``cli run <slug> --until <stage>``: the production loop (logic in src/agent/runner.py)."""
from __future__ import annotations

from src.agent.runner import FIT_MODES, MAX_COORD_FRAMES, STAGES

NAME = "run"
HELP = "validate -> fetch -> playblast -> render -> post -> evaluate -> deliver, cached and stopping at the first failed gate"
NEEDS_SCENE = True


def add_arguments(parser):
    parser.add_argument("--until", default="evaluate", choices=STAGES, help="last stage to run (default evaluate)")
    parser.add_argument("--frames", default=None, help="render/post only these frames, e.g. 0,10,20-24")
    parser.add_argument("--allow-full", action="store_true",
                        help=f"allow a render of more than {MAX_COORD_FRAMES} frames (the user approved it)")
    parser.add_argument("--no-version", action="store_true",
                        help="do not create an immutable version when deliver succeeds (default: create vNNN with auto notes)")
    parser.add_argument("--verify-suggestions", action="store_true",
                        help="evaluate renders the 3 key frames before/after each camera suggestion (GPU) and keeps it only "
                             "if the mean key IoU rises by 0.02; rejected ones are remembered per post key")
    parser.add_argument("--fit", default="key", choices=FIT_MODES,
                        help="fit step before the clay stages when the scene has keys: key (cli key-fit, default), "
                             "camera (cli camera-fit) or none")


    parser.add_argument("--key-gate", default=None, choices=("error", "warn", "off"),
                        help="what key-silhouette findings do: error stops the chain, warn reports them and goes on, off "
                             "ignores them (default: error, but warn when brief.md marks the keys as PROVISIONAL)")


def _key_gate(args) -> str:
    from src.agent import runner
    if getattr(args, "key_gate", None):
        return args.key_gate
    try:
        from src.core.scene import paths
        brief = paths(args.slug).root / "brief.md"
        if brief.exists() and runner.brief_marks_provisional(brief.read_text()):
            print("[run] brief.md marks the keys as provisional: key gate = warn (override with --key-gate error)")
            return "warn"
    except Exception:                                  # noqa: BLE001 - detection is a convenience
        pass
    return "error"


def run(args) -> int:
    from src.agent import runner
    from src.agent.patch import plan_change
    from src.pipeline.run import plan
    rep = runner.run_chain(args.slug, args.until, runner.default_steps(), lambda: plan(args.slug),
                           frames=runner.parse_frames(args.frames), allow_full=args.allow_full,
                           plan_change_fn=plan_change, key_gate=_key_gate(args),
                           verify_suggestions=getattr(args, "verify_suggestions", False),
                           version_fn=None if getattr(args, "no_version", False) else runner.default_version,
                           fit_fn=runner.default_fit(getattr(args, "fit", "key")))
    print(runner.format_report(rep))
    return rep["exit"]
