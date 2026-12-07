"""Assemble the delivered film as N consecutive 15 s loops, one language per loop.

Reads TEXT-FREE frames ``f0000..f0449`` (render them with ``text.bake: false`` in
scenes/<slug>/scene.json, see MULTILINGUAL_INTEGRATION.md) and writes ``N * 450`` frames with
the editorial block composited per loop: loop k reuses the same 450 pictures and draws
``loop_order[k]`` (default en, es, fr). Deterministic; multiprocess.

    python -m src.typography.loops --frames renders/final_raw --out renders/final --loops en,es,fr
    python -m src.typography.loops --out renders/final --loops en,es,fr --check
    python -m src.typography.loops --preview previews/loops_languages.png [--bg renders/final/f0300.png]
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time as _time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from src.core.common import ROOT, load_config
from src.core.scene import add_scene_arg, paths, use_scene_arg

_LAYER = None
_ARGS = None


def _init_worker(cfg, loops, frames_dir, out_dir, n_per_loop, fps, png_level):
    """One MultilingualTextLayer per process (fonts + rasters are built once)."""
    global _LAYER, _ARGS
    from src.typography.multilingual import MultilingualTextLayer
    _LAYER = MultilingualTextLayer(cfg)
    _ARGS = (loops, Path(frames_dir), Path(out_dir), int(n_per_loop), float(fps), int(png_level))


def _do_frame(j):
    """Write output frame j (= loop k, local frame i). Returns (j, mode)."""
    import cv2
    loops, frames_dir, out_dir, n, fps, png_level = _ARGS
    k, i = divmod(j, n)
    lang = loops[k % len(loops)]
    src = frames_dir / f"f{i:04d}.png"
    dst = out_dir / f"f{j:04d}.png"
    t = i / fps
    if not _LAYER.is_visible(t):
        shutil.copyfile(src, dst)              # text-free frame: byte-identical copy
        return j, "copy"
    bgr = cv2.imread(str(src), cv2.IMREAD_COLOR)
    if bgr is None:
        raise FileNotFoundError(src)
    rgb = np.ascontiguousarray(bgr[:, :, ::-1])
    out = _LAYER.render(rgb, t, loop_index=k)      # per_loop mode -> loops[k % len(loops)]
    cv2.imwrite(str(dst), np.ascontiguousarray(out[:, :, ::-1]), [cv2.IMWRITE_PNG_COMPRESSION, png_level])
    return j, lang


def assemble(frames_dir: Path, out_dir: Path, loops, cfg, workers=None, png_level=3, quiet=False):
    n = int(cfg["output"]["frames"])
    fps = float(cfg["output"]["fps"])
    frames_dir, out_dir = Path(frames_dir), Path(out_dir)
    missing = [i for i in range(n) if not (frames_dir / f"f{i:04d}.png").exists()]
    if missing:
        raise SystemExit(f"{len(missing)} input frames missing in {frames_dir}, e.g. {missing[:5]}")
    out_dir.mkdir(parents=True, exist_ok=True)
    # per_loop mode with the requested loop order (CLI wins over config)
    cfg = dict(cfg)
    cfg["text"] = dict(cfg["text"])
    lang_cfg = dict(cfg["text"].get("languages") or {})
    lang_cfg.update({"mode": "per_loop", "loop_order": list(loops)})
    cfg["text"]["languages"] = lang_cfg
    total = n * len(loops)
    workers = workers or max(1, min(12, (os.cpu_count() or 2) - 1))
    t0 = _time.time()
    done = 0
    with Pool(workers, initializer=_init_worker,
              initargs=(cfg, list(loops), str(frames_dir), str(out_dir), n, fps, png_level)) as pool:
        for j, mode in pool.imap_unordered(_do_frame, range(total), chunksize=4):
            done += 1
            if not quiet and (done % 150 == 0 or done == total):
                print(f"  {done}/{total} frames  {_time.time() - t0:5.1f} s", flush=True)
    dt = _time.time() - t0
    if not quiet:
        print(f"wrote {total} frames -> {out_dir}  ({dt:.1f} s, {1000 * dt / total:.0f} ms/frame, {workers} workers)")
    return total, dt


# ----------------------------------------------------------------------------- checks
def check(out_dir: Path, loops, cfg, seam_thresh=8.0, verbose=True):
    """Verify the assembled sequence: count, text-free + identical loop starts, seams."""
    import cv2
    n = int(cfg["output"]["frames"])
    out_dir = Path(out_dir)
    total = n * len(loops)
    results = []

    def ok(cond, msg):
        results.append((bool(cond), msg))
        if verbose:
            print(("  PASS " if cond else "  FAIL ") + msg)

    def load(j):
        im = cv2.imread(str(out_dir / f"f{j:04d}.png"), cv2.IMREAD_COLOR)
        if im is None:
            raise FileNotFoundError(out_dir / f"f{j:04d}.png")
        return im

    missing = [j for j in range(total) if not (out_dir / f"f{j:04d}.png").exists()]
    ok(not missing, f"{total} frames present" + (f" ({len(missing)} missing, e.g. {missing[:4]})" if missing else ""))
    if missing:
        return results
    starts = [load(k * n) for k in range(len(loops))]
    for k in range(1, len(loops)):
        ok(np.array_equal(starts[0], starts[k]), f"frame 0 == frame {k * n} (loop starts identical)")
    # text-free: no pixel close to the text colour inside the text safe band
    tcol = np.array(cfg["text"]["color"][::-1]) * 255
    st, sb = cfg["text"].get("safe_top", 0), cfg["text"].get("safe_bottom", starts[0].shape[0])
    for k, im in enumerate(starts):
        band = im[st:sb]
        hits = int((np.abs(band.astype(int) - tcol[None, None, :]).sum(-1) < 18).sum())
        ok(hits < 200, f"frame {k * n} text-free (near-text-colour pixels in safe band: {hits})")
    # seams: last frame of loop k vs first of loop k+1, compared with a typical adjacent pair
    ref = float(np.abs(load(100).astype(int) - load(101).astype(int)).mean())
    for k in range(1, len(loops)):
        a, b = load(k * n - 1), load(k * n)
        d = float(np.abs(a.astype(int) - b.astype(int)).mean())
        ok(d < seam_thresh, f"seam {k * n - 1}/{k * n}: mean abs diff {d:.2f} (adjacent-frame reference {ref:.2f})")
    # languages: the mid-hold frame of each loop differs from the others (different text)
    mids = [load(k * n + n // 2) for k in range(len(loops))]
    for k in range(1, len(loops)):
        same_lang = loops[k] == loops[0]
        d = float(np.abs(mids[0].astype(int) - mids[k].astype(int)).mean())
        ok((d < 1e-6) if same_lang else (d > 0.05), f"mid-loop {k} ({loops[k]}) vs loop 0 ({loops[0]}): mean abs diff {d:.3f}")
    passed = all(r[0] for r in results)
    if verbose:
        print("[loops --check]", "ALL CHECKS PASSED" if passed else f"{sum(not r[0] for r in results)} check(s) failed")
    return results


# ----------------------------------------------------------------------------- preview
def preview(out_path: Path, loops, cfg, bg_path=None, t=8.0):
    from PIL import Image, ImageDraw, ImageFont
    from src.typography.multilingual import MultilingualTextLayer
    cfg = dict(cfg)
    cfg["text"] = dict(cfg["text"])
    cfg["text"]["languages"] = {**(cfg["text"].get("languages") or {}), "mode": "per_loop", "loop_order": list(loops)}
    layer = MultilingualTextLayer(cfg)
    W, H = layer.W, layer.H
    if bg_path and Path(bg_path).exists():
        bg = np.asarray(Image.open(bg_path).convert("RGB").resize((W, H), Image.NEAREST))
    else:
        bg = np.zeros((H, W, 3), np.uint8)
    font = ImageFont.truetype(str(ROOT / "assets/fonts/ArchivoNarrow[wght].ttf"), 40)
    y_top = max(0, cfg["text"]["block_top"] - layer.block_shift - 100)
    y_bot = min(H, cfg["text"].get("safe_bottom", H) + 30)
    ch = y_bot - y_top
    sheet = Image.new("RGB", (len(loops) * W, H + ch), (0, 0, 0))
    for k, lang in enumerate(loops):
        im = Image.fromarray(layer.render(bg, t, loop_index=k))
        d = ImageDraw.Draw(im)
        tag = f"loop {k + 1}: {lang.upper()}   t={t:.1f}s  (frames {k * 450}-{k * 450 + 449})"
        bb = d.textbbox((24, 24), tag, font=font)
        d.rectangle((bb[0] - 8, bb[1] - 6, bb[2] + 8, bb[3] + 6), fill=(0, 0, 0))
        d.text((24, 24), tag, font=font, fill=(255, 200, 80))
        sheet.paste(im, (k * W, 0))
        sheet.paste(im.crop((0, y_top, W, y_bot)), (k * W, H))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    small = sheet.resize((sheet.width // 2, sheet.height // 2), Image.LANCZOS)
    small.save(out_path.with_name(out_path.stem + "_540.png"))
    print("wrote", out_path, out_path.with_name(out_path.stem + "_540.png"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="One language per 15 s loop: assemble / check / preview")
    ap.add_argument("--frames", default="renders/final_raw", help="text-free input frames f0000..f0449")
    ap.add_argument("--out", default="renders/final", help="output frames f0000..f(N*450-1)")
    ap.add_argument("--loops", default=None, help="comma-separated languages, default text.languages.loop_order")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--png-level", type=int, default=3, help="PNG compression 0-9 (3: fast, ~same size as default)")
    ap.add_argument("--check", action="store_true", help="only verify an assembled --out directory")
    ap.add_argument("--seam-thresh", type=float, default=8.0)
    ap.add_argument("--preview", default=None, help="write a 3-language preview sheet to this path")
    ap.add_argument("--bg", default="renders/final/f0300.png", help="background for --preview")
    ap.add_argument("--config", default=None)
    add_scene_arg(ap)
    a = ap.parse_args(argv)
    use_scene_arg(a)
    cfg = load_config(a.config)
    lang_cfg = cfg["text"].get("languages") or {}
    loops = [s.strip() for s in a.loops.split(",")] if a.loops else list(lang_cfg.get("loop_order") or ["en", "es", "fr"])
    if a.preview:
        preview(paths().resolve(a.preview), loops, cfg, bg_path=paths().resolve(a.bg))
        return 0
    out_dir = paths().resolve(a.out)
    if a.check:
        res = check(out_dir, loops, cfg, seam_thresh=a.seam_thresh)
        return 0 if all(r[0] for r in res) else 1
    frames_dir = paths().resolve(a.frames)
    assemble(frames_dir, out_dir, loops, cfg, workers=a.workers, png_level=a.png_level)
    return 0


if __name__ == "__main__":
    sys.exit(main())
