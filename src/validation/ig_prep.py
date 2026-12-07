"""Instagram delivery prep for the 1080×1920 master.

Runs at encode time on the finished PNGs (art grid already nearest-neighbour ×2, text already
composited). The archived frames and the hero PNG stay on the flat art grid; only the H.264
upload is pre-emphasised so Stories / Reels recompression has edges and chroma left to keep.

Picture stays 1080×1920. The same file is the Reel and the Story (45 s, cut on the 15 s seams).

Steps, in order:
  1. Art-grid dilate. Bright 1-art-px greens (lasers) and neutral whites outside the text block
     (beacons, thin rims) grow by one art pixel into a darker neighbour, then that pixel is stamped
     as a flat ×2 block. Only flat art-grid blocks qualify, so full-resolution type is not redrawn
     and letter counters stay open. Text stems are already ≥2 art px.
  2. Toe lift. A grey pedestal on pixels whose brightest channel is still near black, so the
     sky sits around RGB 8–12 instead of legal-black. Highlights, lasers and type are untouched.
  3. Chroma pre-emphasis. Darks, laser greens and vest yellows get a small chroma gain, then
     bright green/yellow accents bleed 1 px into their neighbours so 4:2:0 has a sample to keep.
  4. 1 LSB blue noise on flat pixels in the darkest 20% of the range (banding insurance).
  5. Luma unsharp after the ×2 (radius 1, threshold 2). The added halo is clamped so a hard
     art-pixel step cannot ring down into a black hole.
"""
from __future__ import annotations

import cv2
import numpy as np

from src.smoke.textures import blue_noise

LUM = np.array([0.2126, 0.7152, 0.0722], np.float32)

DEFAULTS = {
    "enabled": True,
    "crf": 13,
    "preset": "slow",
    "tune": "film",
    "deblock": "-1,-1",
    "maxrate": "16M",
    "bufsize": "24M",
    "gop": 15,
    "profile": "high",
    "level": "4.2",
    "audio_bitrate": "256k",
    "chroma_qp_offset": -2,
    "black_floor": 10,
    "black_toe": 36,
    "chroma_gain_dark": 0.12,
    "chroma_dark_luma": 40,
    "chroma_gain_accent": 0.10,
    "chroma_bleed_mix": 0.45,
    "green_min": 170,
    "white_min": 205,
    "white_spread": 36,
    "dilate_margin": 16,
    "dilate_dest_max": 90,
    "dilate_flat_tol": 8,
    "unsharp_amount": 0.50,
    "unsharp_radius": 1,
    "unsharp_threshold": 2.0,
    "unsharp_clamp": 14.0,
    "luma_floor": 8.0,
    "grain_lsb": 1.0,
    "grain_dark": 0.20,
    "grain_flat": 1.5,
    "reel_crf": 12,
    "reel_maxrate": "20M",
    "reel_bufsize": "30M",
    "reel_unsharp": 0.15,
    "cover_quality": 95,
    "preview_frame": 300,
}

# Display-referred RGB → limited-range bt709 yuv420p. `scale` does the full→tv
# range remap; colorspace's gamma path on this FFmpeg build does not round-trip.
# neighbor keeps the art-pixel grid from being bilinear-blurred during the no-size scale.
RANGE_FILTER = "scale=in_range=full:out_range=tv:flags=neighbor+accurate_rnd,format=yuv420p"


def instagram_settings(cfg) -> dict:
    ig = dict(DEFAULTS)
    user = (cfg.get("output") or {}).get("instagram") or {}
    ig.update(user)
    ig.pop("comment", None)
    return ig


def video_filter(ig, extra_unsharp: float = 0.0) -> str:
    """FFmpeg -vf. Spatial prep is already in the pixels; this is the 4:2:0 legal-range step."""
    parts = ["setsar=1"]
    if extra_unsharp and float(extra_unsharp) > 0:
        a = float(extra_unsharp)
        parts.insert(0, f"unsharp=luma_msize_x=3:luma_msize_y=3:luma_amount={a:.2f}"
                        f":chroma_msize_x=3:chroma_msize_y=3:chroma_amount=0")
    parts.append(RANGE_FILTER)
    return ",".join(parts)


def x264_params(ig) -> str:
    """Colon-separated x264 overrides. deblock is alpha,beta so it cannot be read as a CLI flag."""
    parts = [
        f"chroma-qp-offset={int(ig['chroma_qp_offset'])}",
        "open-gop=0",
        "scenecut=0",
        "force-cfr=1",
    ]
    db = ig.get("deblock")
    if db:
        parts.append("deblock=" + str(db).replace(":", ","))
    return ":".join(parts)


def video_codec_args(ig, fps, *, crf=None, maxrate=None, bufsize=None, extra_unsharp=0.0) -> list[str]:
    return [
        "-c:v", "libx264",
        "-preset", str(ig["preset"]),
        "-tune", str(ig["tune"]),
        "-crf", str(ig["crf"] if crf is None else crf),
        "-maxrate", str(ig["maxrate"] if maxrate is None else maxrate),
        "-bufsize", str(ig["bufsize"] if bufsize is None else bufsize),
        "-profile:v", str(ig["profile"]),
        "-level", str(ig["level"]),
        "-pix_fmt", "yuv420p",
        "-g", str(int(ig["gop"])),
        "-keyint_min", str(int(ig["gop"])),
        "-sc_threshold", "0",
        "-forced-idr", "1",
        "-color_range", "tv",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-vf", video_filter(ig, extra_unsharp),
        "-fps_mode", "cfr",
        "-r", str(fps),
        "-x264-params", x264_params(ig),
    ]


def audio_codec_args(ig) -> list[str]:
    return ["-c:a", "aac", "-b:a", str(ig["audio_bitrate"]), "-ac", "2", "-ar", "48000"]


def describe(ig, *, crf=None, maxrate=None, bufsize=None, extra_unsharp=0.0) -> str:
    return (
        f"libx264 {ig['preset']} tune {ig['tune']} crf {ig['crf'] if crf is None else crf} "
        f"maxrate {ig['maxrate'] if maxrate is None else maxrate} "
        f"bufsize {ig['bufsize'] if bufsize is None else bufsize} "
        f"gop {ig['gop']} deblock {ig.get('deblock')} chroma-qp-offset {ig['chroma_qp_offset']} "
        f"yuv420p tv bt709 aac {ig['audio_bitrate']} extra-unsharp {extra_unsharp}"
    )


def _axis1(mask: np.ndarray):
    """Pixels whose run is a single art pixel horizontally, and the same vertically."""
    left = np.zeros_like(mask)
    right = np.zeros_like(mask)
    left[:, 1:] = mask[:, :-1]
    right[:, :-1] = mask[:, 1:]
    up = np.zeros_like(mask)
    down = np.zeros_like(mask)
    up[1:, :] = mask[:-1, :]
    down[:-1, :] = mask[1:, :]
    return mask & ~left & ~right, mask & ~up & ~down


def _splat_grow(full: np.ndarray, art: np.ndarray, mask: np.ndarray, ps: int, margin: float,
                dest_max: float, block_max: np.ndarray):
    """Stamp a 1-art-px growth of `mask` into `full` as flat pixel_scale blocks. Only into darker blocks."""
    if not mask.any():
        return full
    w1, h1 = _axis1(mask)
    grow = np.zeros_like(mask)
    grow[:, 1:] |= w1[:, :-1]
    grow[1:, :] |= h1[:-1, :]
    grow &= ~mask
    if not grow.any():
        return full
    borrowed = art.copy()
    borrowed[~mask] = 0
    borrowed = cv2.dilate(borrowed, np.ones((3, 3), np.uint8))
    src_y = borrowed @ LUM
    take = grow & (block_max + margin < src_y) & (block_max < dest_max)
    if not take.any():
        return full
    paint = np.repeat(np.repeat(borrowed, ps, axis=0), ps, axis=1)
    take_f = np.repeat(np.repeat(take, ps, axis=0), ps, axis=1)
    out = full.copy()
    out[take_f] = paint[take_f]
    return out


def _flat_art(rgb: np.ndarray, ps: int, tol: float) -> np.ndarray:
    """True where a pixel_scale block is one flat colour. Text is drawn after the ×2 and is not flat."""
    if ps == 2:
        a, b = rgb[0::2, 0::2], rgb[0::2, 1::2]
        c, d = rgb[1::2, 0::2], rgb[1::2, 1::2]
        mx = np.maximum(np.maximum(a, b), np.maximum(c, d))
        mn = np.minimum(np.minimum(a, b), np.minimum(c, d))
        return (mx - mn).max(axis=-1) <= tol
    h, w, _ = rgb.shape
    blocks = rgb.reshape(h // ps, ps, w // ps, ps, 3)
    return (blocks.max(axis=(1, 3)) - blocks.min(axis=(1, 3))).max(axis=-1) <= tol


def _block_max_luma(rgb: np.ndarray, ps: int) -> np.ndarray:
    y = rgb @ LUM
    if ps == 2:
        a, b = y[0::2, 0::2], y[0::2, 1::2]
        c, d = y[1::2, 0::2], y[1::2, 1::2]
        return np.maximum(np.maximum(a, b), np.maximum(c, d))
    h, w = y.shape
    return y.reshape(h // ps, ps, w // ps, ps).max(axis=(1, 3))


def _dilate_accents(rgb: np.ndarray, ps: int, ig: dict, text_band=None) -> np.ndarray:
    art = rgb[::ps, ::ps]
    flat = _flat_art(rgb, ps, float(ig.get("dilate_flat_tol", 8)))
    r, g, b = art[..., 0], art[..., 1], art[..., 2]
    green = flat & (g >= ig["green_min"]) & (g >= r + 28) & (g >= b + 18)
    mn = art.min(axis=-1)
    mx = art.max(axis=-1)
    white = flat & (mn >= ig["white_min"]) & ((mx - mn) <= ig["white_spread"])
    # Letter counters are flat 1-art-px whites. The type is already thick; do not fill it.
    if text_band is not None:
        y0, y1 = text_band
        white[max(y0, 0) // ps: max(y1, 0) // ps] = False
    margin = float(ig["dilate_margin"])
    dest_max = float(ig["dilate_dest_max"])
    block_max = _block_max_luma(rgb, ps)
    rgb = _splat_grow(rgb, art, white, ps, margin, dest_max, block_max)
    rgb = _splat_grow(rgb, art, green, ps, margin, dest_max, block_max)
    return rgb


def _lift_blacks(rgb: np.ndarray, floor: float, toe: float) -> np.ndarray:
    """Grey pedestal that fades out by `toe`. Keyed on the brightest channel so a laser's dark
    channels are not lifted into grey."""
    if floor <= 0 or toe <= 1:
        return rgb
    mx = rgb.max(axis=-1, keepdims=True)
    t = np.clip(mx / float(toe), 0.0, 1.0)
    add = float(floor) * (1.0 - t) ** 2
    return rgb + add


def _chroma_preemphasis(rgb: np.ndarray, ig: dict) -> np.ndarray:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = rgb @ LUM
    green = (g >= 140) & (g >= r + 25) & (g >= b + 15)
    yellow = (r >= 160) & (g >= 140) & (b <= 120) & (g >= r * 0.75) & ((r - b) > 80)
    dark = np.clip((float(ig["chroma_dark_luma"]) - y) / float(ig["chroma_dark_luma"]), 0.0, 1.0)
    gain = 1.0 + float(ig["chroma_gain_dark"]) * dark
    accent = np.maximum(green, yellow).astype(np.float32)
    gain = np.maximum(gain, 1.0 + float(ig["chroma_gain_accent"]) * accent)
    chroma = rgb - y[..., None]
    chroma *= gain[..., None]
    # 1 px bleed of the boosted chroma onto the ring around bright green / yellow accents.
    kernel = np.ones((3, 3), np.uint8)
    ring = cv2.dilate(accent.astype(np.uint8), kernel).astype(bool) & ~accent.astype(bool)
    blurred = cv2.blur(chroma, (3, 3))
    mix = float(ig["chroma_bleed_mix"])
    w = np.zeros(y.shape, np.float32)
    w[ring] = mix
    chroma = chroma * (1.0 - w[..., None]) + blurred * w[..., None]
    out = y[..., None] + chroma
    return np.clip(out, 0.0, 255.0)


def _blue_field(bn: np.ndarray, h: int, w: int, frame: int) -> np.ndarray:
    oy = (int(frame) * 3) % bn.shape[0]
    ox = (int(frame) * 5) % bn.shape[1]
    reps_y = h // bn.shape[0] + 2
    reps_x = w // bn.shape[1] + 2
    field = np.tile(bn, (reps_y, reps_x))
    return field[oy:oy + h, ox:ox + w].astype(np.float32)


def _add_blue_noise(rgb: np.ndarray, field: np.ndarray, ig: dict) -> np.ndarray:
    lsb = float(ig["grain_lsb"])
    if lsb <= 0:
        return rgb
    y = rgb @ LUM
    local = cv2.blur(y, (3, 3))
    flat = np.abs(y - local) <= float(ig["grain_flat"])
    dark = y < (float(ig["grain_dark"]) * 255.0)
    delta = (field - 0.5) * 2.0 * lsb
    delta *= flat & dark
    return rgb + delta[..., None]


def _unsharp(rgb: np.ndarray, ig: dict, amount: float | None = None) -> np.ndarray:
    amount = float(ig["unsharp_amount"] if amount is None else amount)
    if amount == 0:
        return rgb
    radius = max(int(ig["unsharp_radius"]), 1)
    y = rgb @ LUM
    blur = cv2.blur(y, (radius * 2 + 1, radius * 2 + 1))
    diff = y - blur
    diff[np.abs(diff) < float(ig["unsharp_threshold"])] = 0.0
    diff = np.clip(diff * amount, -float(ig["unsharp_clamp"]), float(ig["unsharp_clamp"]))
    y2 = y + diff
    floor = float(ig["luma_floor"])
    # Keep the toe we just lifted: a dark rim may sharpen, but it may not open a hole under the floor.
    y2 = np.maximum(y2, np.minimum(y, floor))
    np.clip(y2, 0.0, 255.0, out=y2)
    scale = np.ones_like(y)
    np.divide(y2, y, out=scale, where=y > 1.0)
    return np.clip(rgb * scale[..., None], 0.0, 255.0)


class InstagramPrep:
    def __init__(self, cfg):
        self.ig = instagram_settings(cfg)
        self.ps = max(int(cfg["output"].get("pixel_scale", 2)), 1)
        self.bn = np.ascontiguousarray(blue_noise(), np.float32)
        text = cfg.get("text") or {}
        top = int(text.get("block_top", 1194)) - 30
        bot = int(text.get("safe_bottom", 1600)) + 40
        self.text_band = (top, bot)

    def apply(self, bgr: np.ndarray, frame: int, unsharp_amount: float | None = None) -> np.ndarray:
        ig = self.ig
        ps = self.ps
        rgb = bgr[..., ::-1].astype(np.float32)
        if ps > 1 and rgb.shape[0] % ps == 0 and rgb.shape[1] % ps == 0:
            rgb = _dilate_accents(rgb, ps, ig, self.text_band)
        rgb = _lift_blacks(rgb, float(ig["black_floor"]), float(ig["black_toe"]))
        rgb = _chroma_preemphasis(rgb, ig)
        h, w = rgb.shape[:2]
        rgb = _add_blue_noise(rgb, _blue_field(self.bn, h, w, frame), ig)
        rgb = _unsharp(rgb, ig, unsharp_amount)
        out = np.clip(np.rint(rgb), 0, 255).astype(np.uint8)
        return np.ascontiguousarray(out[..., ::-1])


def _clamp_box(box, w, h):
    x, y, bw, bh = box
    bw, bh = int(bw), int(bh)
    x = int(np.clip(x, 0, max(w - bw, 0)))
    y = int(np.clip(y, 0, max(h - bh, 0)))
    return x, y, bw, bh


def feature_crops(bgr: np.ndarray) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Tower lattice (fixed, upper ironwork), laser (median bright green), headline type."""
    h, w = bgr.shape[:2]
    g = bgr[..., 1].astype(np.int16)
    r = bgr[..., 2].astype(np.int16)
    b = bgr[..., 0].astype(np.int16)
    m = (g >= 180) & (g >= r + 30) & (g >= b + 20)
    m[:180, :] = False
    m[int(h * 0.62):, :] = False
    ys, xs = np.where(m)
    if len(ys):
        laser = (int(np.median(xs)) - 90, int(np.median(ys)) - 70, 180, 140)
    else:
        laser = (w // 2 - 90, h // 3, 180, 140)
    tower = (430, 420, 180, 150)
    text = (120, 1168, 240, 130)
    return [("tower lattice", _clamp_box(tower, w, h)),
            ("laser", _clamp_box(laser, w, h)),
            ("text", _clamp_box(text, w, h))]


def comparison_sheet(panels: list[tuple[str, np.ndarray]], crops, zoom: int = 2) -> np.ndarray:
    """200% nearest crops. panels: (column title, BGR frame), all the same scene."""
    titles = [p[0] for p in panels]
    frames = [p[1] for p in panels]
    row_names = [c[0] for c in crops]
    boxes = [c[1] for c in crops]
    tiles = []
    for box in boxes:
        x, y, bw, bh = box
        row = []
        for fr in frames:
            crop = fr[y:y + bh, x:x + bw]
            row.append(cv2.resize(crop, (bw * zoom, bh * zoom), interpolation=cv2.INTER_NEAREST))
        tiles.append(row)
    cols, rows = len(frames), len(boxes)
    tws = [max(tiles[r][c].shape[1] for r in range(rows)) for c in range(cols)]
    ths = [max(tiles[r][c].shape[0] for c in range(cols)) for r in range(rows)]
    gutter, head, gap = 168, 36, 6
    H = head + sum(ths) + (rows - 1) * gap
    W = gutter + sum(tws) + (cols - 1) * gap
    sheet = np.full((H, W, 3), 18, np.uint8)
    for c, title in enumerate(titles):
        x = gutter + sum(tws[:c]) + c * gap
        cv2.putText(sheet, title, (x, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (230, 226, 214), 1, cv2.LINE_AA)
    for r, name in enumerate(row_names):
        y0 = head + sum(ths[:r]) + r * gap
        cv2.putText(sheet, name, (8, y0 + ths[r] // 2),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 226, 214), 1, cv2.LINE_AA)
        for c in range(cols):
            x0 = gutter + sum(tws[:c]) + c * gap
            tile = tiles[r][c]
            sheet[y0:y0 + tile.shape[0], x0:x0 + tile.shape[1]] = tile
    return sheet
