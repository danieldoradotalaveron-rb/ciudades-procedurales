"""``cli key-fit <slug>``: decompose the three keys, assign their blobs to library elements, propose a blocking and
optimise the camera and the blocking against the clay class maps (K1). Logic in ``src/keyfit/``."""
from __future__ import annotations

import json
import sys

NAME = "key-fit"
HELP = "fit camera + blocking to the three silhouette keys (CMA-ES on clay class maps); merge patch + report"
NEEDS_SCENE = True


def add_arguments(p):
    p.add_argument("--n", type=int, default=1, help="return the n best DISTINCT solutions (multi-start; default 1)")
    p.add_argument("--json", action="store_true", help="print the full report (and each solution's patch) as JSON on stdout")
    p.add_argument("--dry", action="store_true", help="decompose + assign + propose only: no optimisation, no GPU")
    p.add_argument("--write", action="store_true",
                   help="apply the best solution's patch to scene.json (exit 3 if it lowers the current score)")
    p.add_argument("--out", default=None, help="write the best solution's merge patch to this file")
    p.add_argument("--evals", type=int, default=400, help="objective evaluations in total (default 400; one = one render per key)")
    p.add_argument("--max-renders", type=int, default=600,
                   help="cap on clay renders per run (default 600, so 200 evaluations with three keys; raise it when the GPU is yours)")
    p.add_argument("--seed", type=int, default=None, help="default: the scene seed")


def fit_scene(slug: str, *, evals: int = 400, max_renders: int = 600, n: int = 1, seed: int | None = None, dry: bool = False,
              free_fn=None, world_loader=None, optimizer=None) -> dict:
    """Run key-fit on a scene and return the report (``rep["gpu_busy"]`` when the GPU was busy and nothing ran)."""
    from src.keyfit.fit import key_fit
    from src.keyfit.report import build_report
    if not dry:
        from src.agent.layout import gpu_is_free
        if not (free_fn or gpu_is_free)():
            return {"scene": slug, "gpu_busy": True, "solutions": [], "keys": [], "dry": False,
                    "note": "GPU busy (nvidia-smi above 30 % util or 3000 MiB): key-fit did not run; try again or use --dry"}
    if world_loader is None:
        from src.keyfit.engine import load_world as world_loader
    import time
    t0 = time.time()
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):          # the engine prints its build log: stdout stays the patch / JSON
        world, cfg, raw, keys, brief = world_loader(slug)
        res = key_fit(world, cfg, keys, brief=brief, evals=evals, max_renders=max_renders, n=n, seed=seed, dry=dry,
                      optimizer=optimizer)
        rep = build_report(res, cfg, raw, keys, slug)
    rep["seconds"] = round(time.time() - t0, 1)
    return rep


def apply_best(slug: str, rep: dict, cmd: str = "key-fit") -> tuple[int, str]:
    """Apply the best solution's patch unless it lowers the current score. Returns (exit code, message)."""
    if not rep.get("solutions"):
        return 0, "nothing to apply"
    sol = rep["solutions"][0]
    if not sol["patch"]:
        return 0, "the best solution changes nothing"
    before = rep["start"]["score"]
    if sol["score_real"] < before - 1e-9:
        return 3, (f"REFUSED: the patch lowers the current score (real score {before:.3f} -> {sol['score_real']:.3f}); "
                   f"scene.json untouched")
    from src.agent.patch import apply_patch
    res = apply_patch(slug, sol["patch"], cmd=cmd)
    if not res["ok"]:
        return 1, "refused, scene.json untouched: " + "; ".join(res["errors"])
    return 0, f"applied; stages to redo: {','.join(res['stages']) or 'none'}"


def run(args) -> int:
    from src.keyfit.report import format_text
    rep = fit_scene(args.slug, evals=max(int(args.evals), 10), max_renders=int(args.max_renders), n=max(int(args.n), 1),
                    seed=args.seed, dry=args.dry)
    if rep.get("gpu_busy"):
        print(f"[key-fit] {rep['note']}", file=sys.stderr)
        if args.json:
            print(json.dumps(rep, indent=1, ensure_ascii=False))
        return 2
    for line in format_text(rep):
        print(line, file=sys.stderr)
    code = 0
    if args.write and not args.dry:
        code, msg = apply_best(args.slug, rep)
        print(f"[key-fit] {args.slug}: {msg}", file=sys.stderr)
    best = rep["solutions"][0]["patch"] if rep.get("solutions") else {}
    if args.out:
        open(args.out, "w").write(json.dumps(best, indent=2, ensure_ascii=False) + "\n")
        print(f"[key-fit] patch written to {args.out}", file=sys.stderr)
    if args.json:
        print(json.dumps(rep, indent=1, ensure_ascii=False, default=float))
    elif not args.write and not args.out:
        print(json.dumps(best, indent=2, ensure_ascii=False))
    return code
