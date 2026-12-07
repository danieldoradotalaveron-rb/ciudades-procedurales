"""``cli camera-fit <slug>``: fit the camera to the three silhouette keys (merge patch; --write applies it)."""
from __future__ import annotations

import json
import sys

NAME = "camera-fit"
HELP = "fit camera.from, look_at.z_m, vfov and rig parameters so the hero landmark matches the three keys (merge patch)"
NEEDS_SCENE = True


def add_arguments(p):
    p.add_argument("--write", action="store_true", help="apply the patch to scene.json (refused if it does not validate)")
    p.add_argument("--out", default=None, help="write the merge patch to this file instead of stdout")
    p.add_argument("--budget", type=int, default=600, help="evaluations of the objective (default 600)")
    p.add_argument("--render", action="store_true",
                   help="re-check the best candidates with real clay frames at the key times (at most 30 frames); "
                        "skipped when nvidia-smi shows the GPU busy")
    p.add_argument("--n", type=int, default=1,
                   help="return the top-N distinct solutions (multi-start, different seeds) instead of one patch")
    p.add_argument("--json", action="store_true",
                   help="print machine-readable JSON on stdout: with --n > 1 {solutions: [{rank, patch, keys: IoU per key, "
                        "mean_iou, min_iou}], ...}; with --n 1 {patch, report}")


def _json_run(args) -> int:
    from src.agent.camera_fit import fit_scene, fit_scene_n
    if args.n > 1:
        sols, rep = fit_scene_n(args.slug, n=args.n, budget=max(int(args.budget), 10))
        print(json.dumps({"ok": bool(sols), "solutions": sols, "notes": rep.get("notes", []), "hero": rep.get("hero"),
                          "evaluations": rep.get("evaluations"), "budget": rep.get("budget")}, ensure_ascii=False, indent=2))
        return 0
    patch, rep = fit_scene(args.slug, budget=max(int(args.budget), 10), render=args.render)
    print(json.dumps({"ok": bool(rep.get("ok")), "patch": patch, "report": rep}, ensure_ascii=False, indent=2, default=str))
    return 0


def run(args) -> int:
    n, as_json = getattr(args, "n", 1), getattr(args, "json", False)
    if n > 1 or as_json:
        if args.write:
            print("[camera-fit] --write cannot be combined with --n/--json; apply a chosen patch with `cli apply`", file=sys.stderr)
            return 2
        return _json_run(args)
    from src.agent.camera_fit import fit_scene
    patch, rep = fit_scene(args.slug, budget=max(int(args.budget), 10), render=args.render)
    if not rep.get("ok"):
        for n in rep["notes"]:
            print(f"[camera-fit] {n}", file=sys.stderr)
        print("[camera-fit] nothing fitted; patch is empty", file=sys.stderr)
    else:
        print(f"[camera-fit] hero: {rep['hero']}; {rep['evaluations']}/{rep['budget']} evaluations", file=sys.stderr)
        for k in rep["keys"]:
            tail = f"  UNREACHABLE: {k['unreachable']}" if "unreachable" in k else ("" if k["meets"] else "  below 0.6")
            print(f"[camera-fit] {k['id']} t={k['t_s']:g}s IoU {k['iou_before']:.3f} -> {k['iou_after']:.3f}{tail}", file=sys.stderr)
        print(f"[camera-fit] mean {rep['mean_before']:.3f} -> {rep['mean_after']:.3f}, min {rep['min_before']:.3f} -> "
              f"{rep['min_after']:.3f}; landmark in frame: {rep['landmark_in_frame']}; above terrain: {rep['above_terrain']}",
              file=sys.stderr)
        for n in rep["notes"]:
            print(f"[camera-fit] {n}", file=sys.stderr)
        px = rep.get("proxy") or {}
        print(f"[camera-fit] proxy: {px.get('context')}; "
              + ("validated by a render" if px.get("validated") else "NOT validated against a render (run with --render)"),
              file=sys.stderr)
        r = rep.get("render")
        if r:
            msg = r.get("reason") or f"start {r['start']['mean']} -> best {r['best']['mean']} ({r.get('frames')} frames)"
            print(f"[camera-fit] render: {msg}", file=sys.stderr)
    if args.write and patch:
        px = rep.get("proxy") or {}
        if px.get("score_after", 0.0) < px.get("score_before", 0.0) - 1e-9:
            print(f"[camera-fit] REFUSED: the patch lowers the proxy score ({px['score_before']:.3f} -> "
                  f"{px['score_after']:.3f}); scene.json untouched", file=sys.stderr)
            return 3
        from src.agent.patch import apply_patch
        res = apply_patch(args.slug, patch, cmd="camera-fit")
        if not res["ok"]:
            for e in res["errors"]:
                print("  ERROR", e)
            print(f"[camera-fit] {args.slug}: refused, scene.json untouched")
            return 1
        print(f"[camera-fit] {args.slug}: applied; stages to redo: {','.join(res['stages']) or 'none'}")
        return 0
    text = json.dumps(patch, indent=2, ensure_ascii=False)
    if args.out:
        open(args.out, "w").write(text + "\n")
        print(f"[camera-fit] patch written to {args.out}")
    else:
        print(text)
    return 0
