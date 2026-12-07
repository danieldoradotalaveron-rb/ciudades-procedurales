"""Golden references: the "Paris stays bit-identical" gate of the generator refactor.

    python -m src.validation.golden capture      # render the reference set, write tests/golden/paris.json
    python -m src.validation.golden check        # render again and compare against the manifest
    python -m src.validation.golden check --skip-audio --stages final
    python -m src.validation.golden check --fresh        # every scene cache rebuilt from scratch

The reference set covers every render path the deliverables use: `final` text-free frames (what
renders/final_raw holds; frame 3 sits inside the loop cross-dissolve), the per-loop text composite on top of
them (EN / ES / FR), the `blocking` and `viewport` stages, and the procedural soundtrack.

Each image is hashed as its raw RGB uint8 bytes (not the PNG file, so the encoder cannot cause a mismatch). The
PNGs are kept in golden/paris/ (git-ignored) so a failing check can say how far apart the frames are: the
fallback gate is "max difference <= 1 level on the 540x960 art grid" if the GPU turns out not to be
bit-stable between runs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from src.core.common import ROOT, load_config

MANIFEST = ROOT / "tests" / "golden" / "paris.json"
IMAGES = ROOT / "golden" / "paris"

# 0 / 3: loop seam and cross-dissolve, 75: early rave, 120: text in, 168: blackout wave, 204: tower glitch,
# 258: the 8.6 s explosion, 300: hero frame region, 360: hero bomber pass, 449: last frame before the seam
FINAL_FRAMES = (0, 3, 75, 120, 168, 204, 258, 300, 360, 449)
TEXT_FRAMES = (120, 300)                 # composited for every loop language
BLOCKING_FRAMES = (0, 258)
VIEWPORT_FRAMES = (0, 225)
STAGES = ("final", "aov", "text", "blocking", "viewport", "audio")


def _sha(a: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def _save(path: Path, rgb: np.ndarray):
    import cv2
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.ascontiguousarray(rgb[:, :, ::-1]))


def _load(path: Path):
    import cv2
    im = cv2.imread(str(path), cv2.IMREAD_COLOR)
    return None if im is None else np.ascontiguousarray(im[:, :, ::-1])


def _text_layer(cfg, loops):
    from src.typography.multilingual import MultilingualTextLayer
    cfg = dict(cfg)
    cfg["text"] = dict(cfg["text"])
    lang = dict(cfg["text"].get("languages") or {})
    lang.update({"mode": "per_loop", "loop_order": list(loops)})
    cfg["text"]["languages"] = lang
    return MultilingualTextLayer(cfg)


def render_set(stages, log=print):
    """{key: rgb uint8 array or wav bytes} for the requested stages."""
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    cfg = load_config()
    out = {}
    if "final" in stages or "text" in stages:
        from src.render_frame import FrameContext
        ctx = FrameContext(cfg, stage="final")
        raw = {}
        for f in sorted(set(FINAL_FRAMES) | (set(TEXT_FRAMES) if "text" in stages else set())):
            t0 = time.time()
            img, _, _ = ctx.render_final(f, with_text=False)
            raw[f] = img
            if f in FINAL_FRAMES and "final" in stages:
                out[f"final/f{f:04d}"] = img
            log(f"[golden] final f{f:04d} {time.time() - t0:.2f}s")
        if "text" in stages:
            loops = cfg.get("text", {}).get("languages", {}).get("loop_order", ["en", "es", "fr"])
            layer = _text_layer(cfg, loops)
            fps = float(cfg["output"]["fps"])
            for f in TEXT_FRAMES:
                for k, lang in enumerate(loops):
                    out[f"text/{lang}/f{f:04d}"] = layer.render(raw[f].copy(), f / fps, loop_index=k)
        del ctx
    if "aov" in stages:
        # the AOV cache round trip: render_aov -> save -> load -> CPU post must equal the straight render
        from src.compositor.post import PostPipeline
        from src.rendering import aov as aovs
        from src.render_frame import FrameContext
        ctx = FrameContext(cfg, stage="final")
        post = PostPipeline(cfg)
        with tempfile.TemporaryDirectory() as d:
            for f in FINAL_FRAMES:
                path = Path(d) / f"f{f:04d}.npz"
                t0 = time.time()
                aovs.save(path, ctx.render_aov(f))
                t1 = time.time()
                img, _ = post.process(aovs.load(path), with_text=False)
                out[f"aov/f{f:04d}"] = img
                log(f"[golden] aov f{f:04d} render+save {t1 - t0:.2f}s, load+post {time.time() - t1:.2f}s, "
                    f"{path.stat().st_size / 1e6:.0f} MB")
        del ctx
    for stage, frames in (("blocking", BLOCKING_FRAMES), ("viewport", VIEWPORT_FRAMES)):
        if stage not in stages:
            continue
        # a fresh process per stage: FrameContext owns a GL context and the stage decides what it initialises
        out.update(_render_stage_subprocess(stage, frames, log))
    if "audio" in stages:
        from src.audio.synth import build, write_wav
        t0 = time.time()
        data, rep = build(cfg, cfg["seed"], verbose=False)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.wav"
            write_wav(p, data)
            out["audio/wav"] = p.read_bytes()
        log(f"[golden] audio {time.time() - t0:.1f}s  {rep['lufs']:.2f} LUFS")
    return out


def _render_stage_subprocess(stage, frames, log):
    import subprocess
    with tempfile.TemporaryDirectory() as d:
        code = ("import sys, numpy as np; from src.validation.golden import _stage_worker; "
                f"_stage_worker({stage!r}, {list(frames)!r}, {d!r})")
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
        res = {}
        for f in frames:
            res[f"{stage}/f{f:04d}"] = np.load(Path(d) / f"f{f:04d}.npy")
            log(f"[golden] {stage} f{f:04d}")
        return res


def _stage_worker(stage, frames, outdir):
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    from src.render_frame import FrameContext, tonemap_preview
    ctx = FrameContext(load_config(), stage=stage)
    for f in frames:
        if stage == "viewport":
            img = ctx.render_viewport(f)
        else:
            hdr, _, _ = ctx.render(f)
            img = tonemap_preview(hdr)
        np.save(Path(outdir) / f"f{f:04d}.npy", img)


def _digest(v):
    if isinstance(v, bytes):
        return hashlib.sha256(v).hexdigest()
    return _sha(v)


def _git_head():
    import subprocess
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return None


def capture(stages):
    res = render_set(stages)
    man = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {"entries": {}}
    for k, v in res.items():
        man["entries"][k] = _digest(v)
        if isinstance(v, bytes):
            (IMAGES / k).parent.mkdir(parents=True, exist_ok=True)
            (IMAGES / (k + ".wav")).write_bytes(v)
        else:
            _save(IMAGES / (k + ".png"), v)
    man["git_head"] = _git_head()
    man["captured"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    man["entries"] = dict(sorted(man["entries"].items()))
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(man, indent=1) + "\n")
    print(f"[golden] {len(res)} references -> {MANIFEST.relative_to(ROOT)}, images in {IMAGES.relative_to(ROOT)}")


def _art_grid_diff(a, b, px):
    """Max abs difference per channel on the art grid (the film is a nearest x`px` upscale of it)."""
    if a.shape != b.shape:
        return None
    if px > 1:
        a, b = a[::px, ::px], b[::px, ::px]
    d = np.abs(a.astype(np.int16) - b.astype(np.int16))
    return int(d.max()), float((d.max(axis=-1) > 0).mean())


def check(stages, tolerance=0):
    """Returns (ok, report). tolerance = allowed max level difference on the art grid (0 = bit-identical)."""
    man = json.loads(MANIFEST.read_text())["entries"]
    px = int(load_config()["output"].get("pixel_scale", 1))
    res = render_set(stages)
    report, ok = [], True
    for k, v in sorted(res.items()):
        want = man.get(k) if not k.startswith("aov/") else man.get("final/" + k[4:])
        got = _digest(v)
        if want is None:
            report.append(f"  NEW  {k}")
            continue
        if got == want:
            report.append(f"  OK   {k}")
            continue
        line = f"  DIFF {k}"
        passed = False
        if not isinstance(v, bytes):
            ref = _load(IMAGES / (k + ".png"))
            dd = _art_grid_diff(v, ref, px if not k.startswith(("blocking", "viewport")) else 1) if ref is not None else None
            if dd is not None:
                line += f"  max {dd[0]} levels on {100 * dd[1]:.3f}% of pixels"
                passed = dd[0] <= tolerance
        report.append(line + ("  (within tolerance)" if passed else ""))
        ok = ok and passed
    return ok, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("capture", "check"))
    ap.add_argument("--stages", default=",".join(STAGES), help=f"comma list of {STAGES}")
    ap.add_argument("--skip-audio", action="store_true")
    ap.add_argument("--tolerance", type=int, default=0, help="max level difference on the art grid")
    ap.add_argument("--fresh", action="store_true", help="rebuild every scene cache (static geometry, ground map, "
                                                         "river distance) in a temporary directory")
    a = ap.parse_args()
    stages = [s for s in a.stages.split(",") if s and not (a.skip_audio and s == "audio")]
    if a.cmd == "capture":
        capture(stages)
        return
    if a.fresh:
        import shutil
        os.environ["PAC_CACHE_DIR"] = tmp = tempfile.mkdtemp(prefix="pac_golden_cache_")
        try:
            ok, report = check(stages, a.tolerance)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        ok, report = check(stages, a.tolerance)
    print("\n".join(report))
    print("[golden] PASS" if ok else "[golden] FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
