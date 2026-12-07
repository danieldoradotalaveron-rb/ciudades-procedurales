"""Encode the rendered frame sequence into the deliverables.

    python -m src.validation.encode [--frames renders/final] [--out output] [--loops 3]

The film is delivered as `output.loops` (3) consecutive 15 s loops with an identical picture and one text language
each (EN, ES, FR; see src/typography/MULTILINGUAL_INTEGRATION.md). `--frames` is the assembled 1350-frame sequence
written by `python -m src.typography.loops` (text-free pictures from renders/final_raw + per-loop text); the 15 s
procedural soundtrack is seamless by construction and is looped `loops` times at the mux (ffmpeg -stream_loop).

With `output.instagram.enabled` (the default) the upload master is pre-emphasised for Stories and Reels
(`src/validation/ig_prep.py`): same 1080×1920 file for both, CFR 30, GOP 15, yuv420p legal range.

Produces:
    output/<basename>.mp4            1080x1920 H.264, Instagram delivery profile, 45.0 s
    output/<basename>_reel.mp4       same picture, slightly sharper / higher-bitrate twin
    output/<basename>_cover.jpg      hero frame after the same prep (Reel cover)
    output/<basename>_preview.mp4    540x960 lightweight preview
    output/<basename>.png            strongest still (config: output.hero_frame, text-free, unprepped)
    output/<basename>_contact_sheet.png   4 x 4 across the 45 s with the loop language labelled
    previews/instagram_prep.png                200% crops: source, prep, upload, ~5 Mbps recompress
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from multiprocessing import get_context
from pathlib import Path

import cv2

from src.core.common import load_config
from src.core.scene import add_scene_arg, paths, use_scene_arg
from src.validation.ig_prep import (
    InstagramPrep, audio_codec_args, comparison_sheet, describe, feature_crops, instagram_settings,
    video_codec_args,
)


def run(cmd):
    print("$", " ".join(cmd))
    subprocess.run(cmd, check=True)


def loop_count(cfg, override=None):
    if override:
        return int(override)
    o = cfg["output"]
    if "loops" in o:
        return int(o["loops"])
    order = cfg.get("text", {}).get("languages", {}).get("loop_order")
    return len(order) if order else 1


def loop_languages(cfg, loops):
    order = cfg.get("text", {}).get("languages", {}).get("loop_order", ["en"])
    return [order[k % len(order)] for k in range(loops)]


_PREP = None


def _prep_worker(job):
    i, frames_dir, raw_path, frame_bytes = job
    im = cv2.imread(str(Path(frames_dir) / f"f{i:04d}.png"), cv2.IMREAD_COLOR)
    if im is None:
        raise RuntimeError(f"missing frame {i}")
    data = _PREP.apply(im, i).tobytes()
    fd = os.open(raw_path, os.O_WRONLY)
    try:
        os.pwrite(fd, data, i * frame_bytes)
    finally:
        os.close(fd)
    return i


def _encode_raw(raw, wav, dst, ig, fps, n_total, loops, width, height, *, crf=None, maxrate=None,
                bufsize=None, extra_unsharp=0.0):
    """Pipe is not used: the prepped raw is on disk so the Reel twin can read it again."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-stats",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-video_size", f"{width}x{height}",
           "-framerate", str(fps), "-i", str(raw),
           "-stream_loop", str(loops - 1), "-i", str(wav),
           "-map", "0:v:0", "-map", "1:a:0", "-frames:v", str(n_total), "-shortest"]
    cmd += video_codec_args(ig, fps, crf=crf, maxrate=maxrate, bufsize=bufsize, extra_unsharp=extra_unsharp)
    cmd += audio_codec_args(ig)
    cmd += ["-movflags", "+faststart", str(dst)]
    print("[encode]", describe(ig, crf=crf, maxrate=maxrate, bufsize=bufsize, extra_unsharp=extra_unsharp))
    run(cmd)


def _write_prep_sheet(frames, prep, main_mp4, sheet_path, frame_index, fps):
    """200% nearest crops of tower / laser / text: source, prep, the upload file, a ~5 Mbps recompress."""
    src = cv2.imread(str(frames / f"f{frame_index:04d}.png"), cv2.IMREAD_COLOR)
    if src is None:
        print(f"[encode] prep sheet skipped, missing frame {frame_index}")
        return
    prepped = prep.apply(src, frame_index)
    panels = [("source", src), ("IG prep", prepped)]
    t = frame_index / float(fps)
    if main_mp4.exists():
        with tempfile.TemporaryDirectory(prefix="igsheet_") as td:
            td = Path(td)
            dec = td / "dec.png"
            sim = td / "sim.mp4"
            sim_png = td / "sim.png"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(main_mp4),
                            "-frames:v", "1", str(dec)], check=True)
            # Proxy for Instagram's second encode: ~5 Mbps, short GOP, yuv420p, a fast preset.
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(main_mp4),
                            "-t", "2", "-an", "-c:v", "libx264", "-preset", "veryfast",
                            "-b:v", "5000k", "-maxrate", "5000k", "-bufsize", "10000k",
                            "-pix_fmt", "yuv420p", "-profile:v", "high", "-g", "30", "-r", "30", str(sim)],
                           check=True)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(sim), "-frames:v", "1", str(sim_png)],
                           check=True)
            up = cv2.imread(str(dec), cv2.IMREAD_COLOR)
            ig = cv2.imread(str(sim_png), cv2.IMREAD_COLOR)
            if up is not None:
                panels.append(("upload mp4", up))
            if ig is not None:
                panels.append(("~5 Mbps", ig))
    sheet = comparison_sheet(panels, feature_crops(src), zoom=2)
    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(sheet_path), sheet)
    print(f"[encode] prep crops -> {sheet_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", default="renders/final", help="assembled per-loop frames (frames x loops PNGs)")
    ap.add_argument("--out", default="output")
    ap.add_argument("--config", default=None)
    ap.add_argument("--loops", default=None, type=int, help="override output.loops")
    add_scene_arg(ap)
    a = ap.parse_args()
    use_scene_arg(a)                                      # the synth subprocess inherits $SCENE
    cfg = load_config(a.config)
    fps = cfg["output"]["fps"]
    n = cfg["output"]["frames"]
    loops = loop_count(cfg, a.loops)
    n_total = n * loops
    width, height = int(cfg["output"]["width"]), int(cfg["output"]["height"])
    frames = paths().resolve(a.frames).resolve()
    out = paths().resolve(a.out).resolve()
    bn = paths().basename
    out.mkdir(parents=True, exist_ok=True)
    missing = [i for i in range(n_total) if not (frames / f"f{i:04d}.png").exists()]
    if missing:
        raise SystemExit(f"{len(missing)} of {n_total} frames missing in {frames}, e.g. {missing[:5]}")

    main_mp4 = out / f"{bn}.mp4"
    wav = out / f"{bn}_audio.wav"
    run(["python", "-m", "src.audio.synth", "--out", str(wav)])
    ig = instagram_settings(cfg)
    if ig.get("enabled", True):
        prep = InstagramPrep(cfg)
        global _PREP
        _PREP = prep
        raw_path = Path(tempfile.gettempdir()) / f"{bn}_ig.bgr"
        frame_bytes = width * height * 3
        try:
            print(f"[encode] instagram prep {n_total} frames -> {raw_path.name}")
            with open(raw_path, "wb") as raw:
                raw.truncate(frame_bytes * n_total)
            done = 0
            with get_context("fork").Pool(processes=8) as pool:
                for i in pool.imap_unordered(
                        _prep_worker,
                        ((i, str(frames), str(raw_path), frame_bytes) for i in range(n_total)),
                        chunksize=4):
                    done += 1
                    if done % 150 == 0 or done == n_total:
                        print(f"[encode] prep {done}/{n_total}", flush=True)
            _encode_raw(raw_path, wav, main_mp4, ig, fps, n_total, loops, width, height)
            reel = out / f"{bn}_reel.mp4"
            _encode_raw(raw_path, wav, reel, ig, fps, n_total, loops, width, height,
                        crf=ig["reel_crf"], maxrate=ig["reel_maxrate"], bufsize=ig["reel_bufsize"],
                        extra_unsharp=float(ig["reel_unsharp"]))
        finally:
            raw_path.unlink(missing_ok=True)
        hero_i = int(cfg["output"].get("hero_frame", n - 1))
        hero_im = cv2.imread(str(frames / f"f{hero_i:04d}.png"), cv2.IMREAD_COLOR)
        if hero_im is not None:
            q = int(ig["cover_quality"])
            cv2.imwrite(str(out / f"{bn}_cover.jpg"), prep.apply(hero_im, hero_i),
                        [cv2.IMWRITE_JPEG_QUALITY, q])
        _write_prep_sheet(frames, prep, main_mp4, paths().previews / "instagram_prep.png",
                          int(ig["preview_frame"]), fps)
    else:
        run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(frames / "f%04d.png"),
             "-stream_loop", str(loops - 1), "-i", str(wav), "-frames:v", str(n_total),
             "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt", "yuv420p",
             "-profile:v", "high", "-level", "4.2", "-colorspace", "bt709", "-color_primaries", "bt709",
             "-color_trc", "bt709", "-c:a", "aac", "-b:a", "192k", "-shortest",
             "-movflags", "+faststart", "-r", str(fps), str(main_mp4)])
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(main_mp4), "-vf", "scale=540:960:flags=area",
         "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
         "-movflags", "+faststart", str(out / f"{bn}_preview.mp4")])

    hero = int(cfg["output"].get("hero_frame", n - 1))          # index inside a loop; text-free -> identical in every loop
    shutil.copy(frames / f"f{hero:04d}.png", out / f"{bn}.png")
    # contact sheet across the whole delivery: 16 frames spread over the loops, labelled with the loop language
    langs = loop_languages(cfg, loops)
    picks = [int(round(i * (n_total - 1) / 15.0)) for i in range(16)]
    labels = [f"{langs[f // n].upper()} loop {f // n + 1}" for f in picks]
    run(["python", "-m", "src.validation.contact_sheet", "--frames-dir", str(frames),
         "--out", str(out / f"{bn}_contact_sheet.png"),
         "--frames", ",".join(map(str, picks)), "--labels", "|".join(labels), "--cols", "4"])
    print(f"[encode] done -> {out}  ({n_total} frames = {n_total / fps:.1f} s, {loops} loops: {', '.join(langs)})")


if __name__ == "__main__":
    main()
