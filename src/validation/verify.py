"""Verify the deliverables: existence, resolution, duration, fps, decodability,
text safe-areas and palette discipline.

    python -m src.validation.verify [--out output]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from src.core.common import load_config
from src.core.scene import add_scene_arg, paths, use_scene_arg
from src.validation.encode import loop_count


def ffprobe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def decode_all(path: Path) -> int:
    """Decode every frame with ffmpeg; returns the decoded frame count (raises on corruption)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True, text=True)
    if r.returncode != 0 or r.stderr.strip():
        raise RuntimeError(f"decode errors for {path}: {r.stderr[:400]}")
    cap = cv2.VideoCapture(str(path))
    n = 0
    while True:
        ok, _ = cap.read()
        if not ok:
            break
        n += 1
    return n


def check(cond, msg, results):
    results.append((bool(cond), msg))
    print(("  ok   " if cond else "  FAIL ") + msg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="output")
    ap.add_argument("--config", default=None)
    add_scene_arg(ap)
    a = ap.parse_args()
    use_scene_arg(a)
    cfg = load_config(a.config)
    o = cfg["output"]
    out = paths().resolve(a.out)
    bn = paths().basename
    R = []

    ig = o.get("instagram") or {}
    ig_on = bool(ig.get("enabled", True))
    files = [f"{bn}.mp4", f"{bn}_preview.mp4", f"{bn}.png",
             f"{bn}_contact_sheet.png"]
    if ig_on:
        files += [f"{bn}_reel.mp4", f"{bn}_cover.jpg"]
    for f in files:
        check((out / f).exists() and (out / f).stat().st_size > 0, f"exists: {f}", R)
    # credits: CREDITS.md (written by `cli run` / deliver from the scene's sources) or the older <basename>_credits.md
    cred = [f for f in ("CREDITS.md", f"{bn}_credits.md") if (out / f).exists() and (out / f).stat().st_size > 0]
    check(bool(cred), f"exists: credits ({cred[0] if cred else 'CREDITS.md or ' + bn + '_credits.md'})", R)

    loops = loop_count(cfg)
    n_exp = int(o["frames"]) * loops
    dur_exp = n_exp / o["fps"]
    mp4 = out / f"{bn}.mp4"
    if mp4.exists():
        info = ffprobe(mp4)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        num, den = v["r_frame_rate"].split("/")
        fps = float(num) / float(den)
        dur = float(info["format"]["duration"])
        check(v["codec_name"] == "h264", f"codec h264 ({v['codec_name']})", R)
        check(int(v["width"]) == o["width"] and int(v["height"]) == o["height"],
              f"resolution {v['width']}x{v['height']} (expected {o['width']}x{o['height']})", R)
        check(abs(fps - o["fps"]) < 0.01, f"fps {fps:.3f} (CFR {v['r_frame_rate']})", R)
        check(v.get("avg_frame_rate") == v.get("r_frame_rate"), "constant frame rate (avg == r)", R)
        check(abs(dur - dur_exp) < 0.12, f"duration {dur:.3f}s (expected {dur_exp:.2f}s, {loops} loops)", R)
        check(v.get("pix_fmt") == "yuv420p", f"pix_fmt {v.get('pix_fmt')}", R)
        if ig_on:
            check(v.get("color_range") in (None, "tv", "mpeg"), f"color_range {v.get('color_range')} (tv / legal)", R)
        n = decode_all(mp4)
        check(n == n_exp, f"decoded {n} frames (expected {n_exp})", R)
        au = [s for s in info["streams"] if s["codec_type"] == "audio"]
        check(len(au) == 1 and au[0]["codec_name"] == "aac", "procedural soundtrack muxed (aac)", R)
        if ig_on and au:
            ch = au[0].get("channels")
            layout = str(au[0].get("channel_layout", ""))
            check(ch == 2 or layout == "stereo", f"audio stereo (channels={ch}, layout={layout})", R)
            abr = int(au[0].get("bit_rate") or 0)
            check(abr >= 180_000, f"aac bitrate {abr}", R)

    prev = out / f"{bn}_preview.mp4"
    if prev.exists():
        v = next(s for s in ffprobe(prev)["streams"] if s["codec_type"] == "video")
        check(int(v["width"]) == 540 and int(v["height"]) == 960, f"preview {v['width']}x{v['height']}", R)

    cover = out / f"{bn}_cover.jpg"
    if ig_on and cover.exists():
        cim = cv2.imread(str(cover))
        check(cim is not None and cim.shape[1] == o["width"] and cim.shape[0] == o["height"],
              "reel cover jpg 1080x1920", R)

    png = out / f"{bn}.png"
    if png.exists():
        im = cv2.imread(str(png))
        check(im is not None and im.shape[1] == o["width"] and im.shape[0] == o["height"], "hero still 1080x1920", R)
        if im is not None:
            # palette discipline: dark values dominate; count distinct colours
            lum = (0.299 * im[..., 2] + 0.587 * im[..., 1] + 0.114 * im[..., 0]) / 255.0
            dark = float((lum < 0.35).mean())
            check(dark > 0.6, f"dark values share {dark*100:.0f}% (target >= 60%)", R)
            # (measured above the text block: anti-aliased type and its soft shade are not palette-quantised)
            top = im[: cfg["text"]["block_top"] - 230]
            colours = len(np.unique(top.reshape(-1, 3), axis=0))
            # 540x960 art grid, ~157-entry Oklab palette (RAMP_STEPS 1.9), plus the matrix grain (~1 LSB in the darks)
            # and the chromatic offset, which is why a Paris hero frame lands around 2000 colours. The same frame
            # without quantisation (pixel_art.style "smooth") has ~15600: the ceiling rejects that.
            check(40 <= colours < 4000, f"distinct colours in hero still (image area): {colours} (target 40..3999)", R)
            # art grid: the still is a nearest-neighbour upscale of the pixel_scale grid (every block flat)
            ps = int(o.get("pixel_scale", 4))
            blk = top[: (top.shape[0] // ps) * ps, : (top.shape[1] // ps) * ps].reshape(top.shape[0] // ps, ps, top.shape[1] // ps, ps, 3)
            flat = float((blk.max(axis=(1, 3)) == blk.min(axis=(1, 3))).all(-1).mean())
            check(flat > 0.98, f"art grid {o['width']//ps}x{o['height']//ps} (pixel_scale {ps}): {flat*100:.1f}% of blocks flat", R)
    # text safe areas: the type must not touch the top 250 / bottom 320 px. Measured from the typography layer
    # itself (rendered on black at several times, every language): the palette contains an off-white equal to
    # the text colour, so colour-matching the still would flag crowd pixels in a text-free hero frame.
    from src.typography.multilingual import MultilingualTextLayer
    layer = MultilingualTextLayer(cfg)
    blank = np.zeros((o["height"], o["width"], 3), np.uint8)
    hero_t = int(cfg["output"].get("hero_frame", o["frames"] - 1)) / o["fps"]
    lo, hi = o["height"], 0
    for t in (4.0, 7.0, 8.9, 10.0, 11.0, 12.0, 13.5):
        ink = layer.render(blank.copy(), t).max(-1) > 128
        ys = np.where(ink.any(axis=1))[0]
        if len(ys):
            lo, hi = min(lo, int(ys.min())), max(hi, int(ys.max()))
    check(lo >= cfg["text"]["safe_top"] and hi <= cfg["text"]["safe_bottom"],
          f"text rows {lo}..{hi} inside safe area {cfg['text']['safe_top']}..{cfg['text']['safe_bottom']} (all languages)", R)
    check(layer.render(blank.copy(), 0.0).max() == 0 and layer.render(blank.copy(), (o["frames"] - 1) / o["fps"]).max() == 0,
          "first and last frame are text-free (seamless loop)", R)
    check(hero_t < 1.0 or hero_t > cfg["text"]["out_s"] + cfg["text"].get("out_fade_s", 0.5) or layer.render(blank.copy(), hero_t).max() > 0,
          f"hero frame text state consistent at {hero_t:.2f}s", R)

    ok = all(r[0] for r in R)
    print("\n[verify]", "ALL CHECKS PASSED" if ok else f"{sum(not r[0] for r in R)} check(s) failed")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
