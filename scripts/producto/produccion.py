"""Production recipes (PRODUCTOR, P5): presets/productions/<name>.json -> one merge patch over a scene.

    python scripts/producto/produccion.py list
    python scripts/producto/produccion.py apply <slug> <recipe> [--write] [--seed N] [--out patch.json]
    python scripts/producto/produccion.py test plan.json --out DIR [--only recipe,...] [--frames k2|keys]

A recipe binds a mood (look, atmosphere, damage, camera, planes, events), the layer list, effects, a render style and
notes. ``apply`` builds the patch with src.agent.mood.build_patch plus the recipe's own blocks ("$hero" -> the hero
landmark id, "$k1".."$k3" -> the key times) and, with --write, applies it through src.agent.patch.apply_patch (noted
in brief.md). ``test`` applies every (recipe, city) pair of the plan on a copy of the scene's scene.json, renders the
key frames at the final stage (GPU, a few seconds each), restores scene.json, and writes one contact sheet per recipe
plus a JSON with what happened. Data only: no engine code is touched.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRESETS = ROOT / "presets" / "productions"
PY = sys.executable
FPS = 30


def names() -> list[str]:
    return sorted(p.stem for p in PRESETS.glob("*.json"))


def load(name: str) -> dict:
    p = PRESETS / f"{name}.json"
    if not p.exists():
        raise SystemExit(f"unknown production {name!r}; have: {', '.join(names())}")
    return json.loads(p.read_text())


def _subst(obj, hero: str, keys: dict):
    if isinstance(obj, str):
        if obj == "$hero":
            return hero
        if obj in keys:
            return keys[obj]
        return obj
    if isinstance(obj, list):
        return [_subst(x, hero, keys) for x in obj]
    if isinstance(obj, dict):
        return {k: _subst(v, hero, keys) for k, v in obj.items()}
    return obj


def build_patch(name: str, raw: dict, seed: int | None = None) -> dict:
    """The merge patch of recipe ``name`` over the raw scene dict (pure)."""
    sys.path.insert(0, str(ROOT))
    from src.agent.mood import build_patch as mood_patch
    rec = load(name)
    patch = mood_patch(rec["mood"], raw, seed=seed, density=rec.get("planes_density"))
    lms = raw.get("landmarks") or []
    hero = next((m["id"] for m in lms if m.get("role") == "hero"), lms[0]["id"] if lms else "")
    kt = {f"$k{i + 1}": k["t_s"] for i, k in enumerate(raw.get("keys", []))}
    if "layers" in rec:
        patch["layers"] = rec["layers"]
    if rec.get("effects") is not None:
        keep = [e for e in raw.get("effects") or [] if not str(e.get("id", "")).startswith("prod_")]
        patch["effects"] = keep + _subst(rec["effects"], hero, kt)
    if rec.get("pixel_art"):
        patch.setdefault("pixel_art", {}).update(rec["pixel_art"])
    return patch


def cmd_apply(a) -> int:
    scene = ROOT / "scenes" / a.slug / "scene.json"
    raw = json.loads(scene.read_text())
    patch = build_patch(a.recipe, raw, a.seed)
    if a.out:
        Path(a.out).write_text(json.dumps(patch, indent=1) + "\n")
        print(f"patch -> {a.out}")
    if a.write:
        sys.path.insert(0, str(ROOT))
        from src.agent.patch import apply_patch
        from src.core.scene import set_scene
        set_scene(a.slug)                              # resolve must read this scene's data, not the active one's
        res = apply_patch(a.slug, patch, cmd=f"production {a.recipe}")
        if not res["ok"]:
            print("refused: " + "; ".join(res["errors"]))
            return 1
        print(f"[production] {a.slug}: {a.recipe} applied; stages to redo: {','.join(res.get('stages', []))}")
        return 0
    if not a.out:
        print(json.dumps(patch, indent=1, ensure_ascii=False))
    return 0


def _run(cmd, log, timeout=900):
    env = {**os.environ, "PYTHONPATH": ""}
    t0 = time.monotonic()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=ROOT, env=env)
    log.write(f"\n$ {' '.join(cmd)}\n{p.stdout}\n{p.stderr}\n[exit {p.returncode}, {time.monotonic() - t0:.1f} s]\n")
    log.flush()
    return p.returncode, time.monotonic() - t0, (p.stdout + p.stderr)


def cmd_test(a) -> int:
    from PIL import Image, ImageDraw
    plan = json.loads(Path(a.plan).read_text())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    only = set(a.only.split(",")) if a.only else None
    report = []
    log = (out / "test.log").open("a")
    for recipe, cities in plan["recipes"].items():
        if only and recipe not in only:
            continue
        tiles = []
        for slug in cities:
            scene = ROOT / "scenes" / slug / "scene.json"
            backup = scene.read_bytes()
            raw = json.loads(backup)
            kf = [round(k["t_s"] * FPS) for k in raw.get("keys", [])]
            frames = [kf[1]] if a.frames == "k2" else kf
            rec = {"recipe": recipe, "scene": slug, "frames": frames}
            try:
                sys.path.insert(0, str(ROOT))
                from src.agent.patch import apply_patch
                from src.core.scene import set_scene
                set_scene(slug)
                res = apply_patch(slug, build_patch(recipe, raw), cmd=f"production {recipe} (test)")
                rec["applied"] = res["ok"]
                rec["errors"] = res.get("errors", [])
                if res["ok"]:
                    t_start = time.time()
                    code, dt, txt = _run([PY, "-m", "src.cli", "frame", slug, "--stage", "final", "--frames",
                                          ",".join(map(str, frames)), "--no-text"], log)
                    rec.update(exit=code, seconds=round(dt, 1), traceback="Traceback" in txt)
                    for f in frames:
                        png = ROOT / "scenes" / slug / "previews" / "frames" / f"final_f{f:04d}.png"
                        if code == 0 and png.exists() and png.stat().st_mtime >= t_start:   # never a stale frame
                            dst = out / f"{recipe}__{slug}__f{f:04d}.png"
                            shutil.copy(png, dst)
                            tiles.append((f"{slug} f{f}", dst))
            finally:
                scene.write_bytes(backup)                     # the scene keeps its state; brief.md keeps the note
            report.append(rec)
            print(f"[{recipe}] {slug}: applied={rec.get('applied')} exit={rec.get('exit')} {rec.get('seconds')}s",
                  flush=True)
        tiles = sorted({(f"{q.stem.split('__')[1]} {q.stem.split('__')[2]}", q) for q in out.glob(f"{recipe}__*.png")})
        if tiles:
            w, h = 270, 480
            sheet = Image.new("RGB", (w * len(tiles), h + 18), (20, 20, 20))
            d = ImageDraw.Draw(sheet)
            for i, (label, path) in enumerate(tiles):
                sheet.paste(Image.open(path).convert("RGB").resize((w, h)), (i * w, 18))
                d.text((i * w + 4, 3), label, fill=(230, 230, 230))
            sheet.save(out / f"contact_{recipe}.png")
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("apply")
    p.add_argument("slug")
    p.add_argument("recipe")
    p.add_argument("--write", action="store_true")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--out", default=None)
    p = sub.add_parser("test")
    p.add_argument("plan")
    p.add_argument("--out", required=True)
    p.add_argument("--only", default=None)
    p.add_argument("--frames", default="keys", choices=("k2", "keys"))
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for n in names():
            print(f"{n:20s} {load(n)['_description']}")
        return 0
    return cmd_apply(a) if a.cmd == "apply" else cmd_test(a)


if __name__ == "__main__":
    raise SystemExit(main())
