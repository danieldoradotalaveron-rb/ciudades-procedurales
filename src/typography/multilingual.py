"""Multilingual editorial typography layer with a period "dieselpunk static" transition.

Drop-in replacement for ``src.typography.text.TextLayer`` (same public API:
``render(frame_rgb_uint8, time) -> frame_rgb_uint8`` and ``alpha(i, time)``).

The statement starts in English (all four lines revealed quickly, complete by ~2.1 s) and
cycles the WHOLE block ES -> FR -> DE -> RU -> JA -> ZH -> HI -> AR -> EN, each language holding
``hold_s`` (1.2 s) from ``first_switch_s`` (3.6 s); every language change is a short (~0.28 s) burst of 1930s-style interference
confined to the text block: a few horizontal band displacements of the text raster
(cathode / teletype roll), a brief luminance flicker, one thin scan band passing over
the block, one to three teletype drop-outs (a character replaced by a filled block or
an em-dash) and a coarse 2x2 ordered-dither dissolve between the old and the new
language. No colour fringing, no RGB split, no camera shake; the image behind the
text is never touched (except for the same soft shade TextLayer already draws).

Layout rules, per-line fade schedule, colour, margins, shade and safe areas are read
from ``cfg["text"]`` exactly like TextLayer. Language schedule and script tuning are
read from ``cfg["text"]["languages"]`` (optional) merged over ``DEFAULT_LANGUAGES``.

Standalone preview (does not touch the renderer):

    python -m src.typography.multilingual --out previews/multilingual_sheet.png
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from src.core.common import ROOT, rng
from src.core.scene import add_scene_arg, paths, use_scene_arg

try:  # Arabic shaping (presentation forms) + visual reordering
    import arabic_reshaper
    from bidi.algorithm import get_display as _bidi_display
    _HAVE_ARABIC = True
except Exception:  # pragma: no cover - optional dependency
    _HAVE_ARABIC = False

try:
    from fontTools.ttLib import TTFont as _TTFont
except Exception:  # pragma: no cover - optional dependency
    _TTFont = None

try:
    from PIL import features as _pil_features
    _HAVE_RAQM = bool(_pil_features.check("raqm"))
except Exception:  # pragma: no cover
    _HAVE_RAQM = False


# ----------------------------------------------------------------------------- defaults
DEFAULT_LANGUAGES = {
    # "per_loop": one language per 15 s loop, no switching inside a loop (loop k of the
    #             delivered film uses loop_order[k % len]); "switch": cycle inside the loop.
    "mode": "per_loop",
    "loop_order": ["en", "es", "fr"],
    # per_loop only: a very short, subtle static burst as the block appears (the signature)
    "reveal_burst": {"enabled": True, "s": 0.24, "strength": 0.6},
    # switch mode: cycle order; the first entry is shown from the first fade-in and again
    # after "return_s"
    "order": ["en", "es", "fr", "de", "ru", "ja", "zh", "hi", "ar"],
    # Reveal of the (English) block: line i fades in at start_s + stagger_s * i over fade_s.
    # Set to null to use the per-line in_s / fade_s of cfg["text"]["lineN"] instead.
    "reveal": {"start_s": 1.2, "stagger_s": 0.18, "fade_s": 0.35},
    # Language schedule: the k-th language of "order" (k >= 1) comes in at
    # first_switch_s + (k - 1) * hold_s; the first language returns after the last hold.
    # Entries in "switch_s" (centre time of the burst, per language) and "return_s"
    # override the derived values.
    "first_switch_s": 3.6,
    "hold_s": 1.2,
    "switch_s": {},
    "return_s": None,
    "transition_s": 0.28,       # length of one static burst (clean hold = hold_s - transition_s)
    # weight role per line. The four lines are the display line plus three body lines, all bold.
    "line_weights": [700, 700, 700, 700],
    # thin dark halo around the glyphs (legibility over bright crowds); px = dilation radius
    "shadow": {"enabled": True, "px": 2, "blur_px": 1.2, "opacity": 0.55},
    # font size multiplier per script so the visual cap / x-height matches the Latin block.
    # A number is used as is; "auto" matches the probe glyph height (H / Н / 国) to the
    # Latin cap height; ["auto", bias] multiplies that match (CJK ideographs need a little
    # more than cap height to stay legible -> ~0.80x of the Latin size).
    "script_scale": {"latin": 1.0, "cyrillic": "auto", "jp": ["auto", 1.12], "sc": ["auto", 1.12],
                     "devanagari": 0.95, "arabic": 0.92},
    "probe_glyph": {"latin": "H", "cyrillic": "\u041d", "jp": "\u56fd", "sc": "\u56fd",
                    "devanagari": "\u0915", "arabic": "\u0627"},
    # extra line advance per script (fraction of the line advance), e.g. Devanagari needs air
    "line_height_extra": {"devanagari": 0.10, "arabic": 0.04},
    "clamp_safe": True,         # shift the block up if its lowest descender crosses safe_bottom
    # static burst tuning (all inside the text block only)
    "static": {
        "bands": [2, 4],        # number of displaced horizontal bands per frame
        "band_shift_px": [2, 6],
        "band_height_px": [6, 36],
        "flicker": [0.70, 1.0],
        "scan_band_px": 10,
        "scan_gain": 0.30,
        "dropouts": [1, 3],
        "dither_cell_px": None, # None -> cfg.output.pixel_scale (2x2 Bayer of that cell size)
    },
    # fonts per script and weight role (700 / 600 / 500). "latin" uses the variable font
    # with its wght axis; the others are static cuts.
    "fonts": {
        "latin": {"file": "assets/fonts/ArchivoNarrow[wght].ttf", "variable": True},
        "cyrillic": {"700": "assets/fonts/NotoSansCondensed-Bold.ttf",
                     "600": "assets/fonts/NotoSansCondensed-SemiBold.ttf",
                     "500": "assets/fonts/NotoSansCondensed-Medium.ttf"},
        "jp": {"700": "assets/fonts/NotoSansJP-Bold.subset.ttf",
               "600": "assets/fonts/NotoSansJP-SemiBold.subset.ttf",
               "500": "assets/fonts/NotoSansJP-Medium.subset.ttf"},
        "sc": {"700": "assets/fonts/NotoSansSC-Bold.subset.ttf",
               "600": "assets/fonts/NotoSansSC-SemiBold.subset.ttf",
               "500": "assets/fonts/NotoSansSC-Medium.subset.ttf"},
        "devanagari": {"700": "assets/fonts/NotoSansDevanagariCondensed-Bold.ttf",
                       "600": "assets/fonts/NotoSansDevanagariCondensed-SemiBold.ttf",
                       "500": "assets/fonts/NotoSansDevanagariCondensed-Medium.ttf"},
        "arabic": {"700": "assets/fonts/NotoSansArabicCondensed-Bold.ttf",
                   "600": "assets/fonts/NotoSansArabicCondensed-SemiBold.ttf",
                   "500": "assets/fonts/NotoSansArabicCondensed-Medium.ttf"},
    },
    # glyph fallback search order (after the language's own script font)
    "fallback_order": ["latin", "cyrillic", "devanagari", "arabic", "jp", "sc"],
}

# cfg["text"]["scrim"]: true/false or a dict overriding these (very soft dark scrim behind
# the block only, fading with the text). 0.30 is the phone default: 0.22 washed out over fire
# on a 6" screen, and the feather / pad / radius are unchanged so the block does not move.
DEFAULT_SCRIM = {"opacity": 0.30, "feather_px": 60, "pad_px": [44, 30], "radius_px": 40}

LANG_SCRIPT = {"en": "latin", "es": "latin", "fr": "latin", "de": "latin", "ru": "cyrillic",
               "ja": "jp", "zh": "sc", "hi": "devanagari", "ar": "arabic"}
RTL = {"ar"}
LINE_WEIGHTS = [700, 700, 700, 700]            # display + three body lines; same roles as TextLayer
DASH_LINE = -1                                  # no parenthetical line
DASH_INSET = 10
DASH_ALPHA = 0.92
BAYER2 = np.array([[0.125, 0.625], [0.875, 0.375]], np.float32)


def _deep_update(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_update(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _smooth(a):
    a = min(max(a, 0.0), 1.0)
    return a * a * (3 - 2 * a)


class _FontBank:
    """Loads fonts lazily, caches by (script, weight, size); exposes cmap coverage."""

    def __init__(self, spec):
        self.spec = spec
        self.cache = {}
        self.cmaps = {}
        for script, s in spec.items():
            path = s["file"] if s.get("variable") else s["700"]
            self.cmaps[script] = self._cmap(ROOT / path)

    @staticmethod
    def _cmap(path):
        if _TTFont is None:
            return None
        try:
            return set(_TTFont(str(path), lazy=True).getBestCmap().keys())
        except Exception:
            return None

    def covers(self, script, ch):
        cm = self.cmaps.get(script)
        if cm is None:
            return True
        return ord(ch) in cm

    def get(self, script, weight, size, basic=False):
        size = max(6, int(round(size)))
        key = (script, weight, size, basic)
        f = self.cache.get(key)
        if f is None:
            s = self.spec[script]
            engine = ImageFont.Layout.BASIC if basic else None
            if s.get("variable"):
                f = ImageFont.truetype(str(ROOT / s["file"]), size, layout_engine=engine)
                try:
                    f.set_variation_by_axes([weight])
                except Exception:
                    pass
            else:
                path = s.get(str(weight)) or s.get("700")
                f = ImageFont.truetype(str(ROOT / path), size, layout_engine=engine)
            self.cache[key] = f
        return f


class MultilingualTextLayer:
    """Same public API as TextLayer: ``render(frame, time)`` and ``alpha(i, time)``."""

    def __init__(self, cfg, translations_path: str | Path | None = None, language: str | None = None):
        self.cfg = cfg
        t = cfg["text"]
        self.t = t
        self.W, self.H = cfg["output"]["width"], cfg["output"]["height"]
        self.fps = cfg["output"].get("fps", 30)
        self.px = int(cfg["output"].get("pixel_scale", 1))
        self.seed = int(cfg.get("seed", 1830))
        self.lines = [t[k] for k in ("line1", "line2", "line3", "line4", "line5") if k in t]
        self.n = len(self.lines)
        self.L = _deep_update(DEFAULT_LANGUAGES, t.get("languages"))
        if self.L["static"].get("dither_cell_px") is None:
            self.L["static"]["dither_cell_px"] = max(1, self.px)

        if translations_path is None:
            from src.core.scene import paths
            translations_path = paths().translations           # scenes/<slug>/translations.json
        tp = Path(translations_path)
        self.tr = json.loads(Path(tp).read_text(encoding="utf-8"))
        self.mode = str(self.L.get("mode", "per_loop"))
        self.language = language                      # forced single language (any mode)
        self.loop_order = list(self.L.get("loop_order") or ["en"])
        if self.mode == "per_loop":
            # only the languages that can actually be drawn are rasterised
            self.order = [language] if language else list(dict.fromkeys(self.loop_order))
        else:
            self.order = list(self.L["order"] or self.tr.get("order"))
            if language and language not in self.order:
                self.order.append(language)
        for lang in self.order:
            if lang not in self.tr or len(self.tr[lang]) != self.n:
                raise ValueError(f"translations.json: language {lang!r} missing or not {self.n} lines")

        weights = list(self.L.get("line_weights") or LINE_WEIGHTS)
        # a leftover 5-slot list still has the old parenthetical weight in the middle
        if len(weights) == self.n + 1 and self.n >= 3:
            weights = weights[:2] + weights[3:]
        if len(weights) < self.n:
            weights = weights + [weights[-1]] * (self.n - len(weights))
        self.weights = weights[:self.n]
        # per-line fade-in schedule: fast staggered reveal (default) or cfg lineN in_s/fade_s
        rv = self.L.get("reveal")
        if rv:
            self.in_s = [float(rv["start_s"]) + float(rv["stagger_s"]) * i for i in range(self.n)]
            self.fade_s = [max(1e-3, float(rv["fade_s"]))] * self.n
        else:
            self.in_s = [float(ln["in_s"]) for ln in self.lines]
            self.fade_s = [max(1e-3, float(ln["fade_s"])) for ln in self.lines]
        sc = t.get("scrim", True)
        self.scrim = _deep_update(DEFAULT_SCRIM, sc if isinstance(sc, dict) else {}) if sc else None

        self.fonts = _FontBank(self.L["fonts"])
        self.scale = self._script_scales()
        # switch mode: [(centre_time, lang), ...] ascending; per_loop: no switches
        self.schedule = self._schedule() if self.mode != "per_loop" else [(-1e9, self.order[0])]
        self.col = np.array([c * 255.0 for c in t["color"]], np.float32)

        # baseline grid (same arithmetic as TextLayer) + per-language line rasters
        self.baselines, self.block_shift = self._baseline_grid()
        self.rasters = {lang: [self._render_line(lang, i) for i in range(self.n)] for lang in self.order}
        self.block_shift = self._clamp_to_safe()

    # ------------------------------------------------------------------ setup helpers
    def _script_scales(self):
        sc = dict(self.L["script_scale"])
        lat = self.fonts.get("latin", 700, 100)
        cap_lat = lat.getbbox("H")[3] - lat.getbbox("H")[1]
        probes = self.L.get("probe_glyph", {})
        for script, v in list(sc.items()):
            bias = 1.0
            if isinstance(v, (list, tuple)):
                v, bias = v[0], float(v[1])
            if v == "auto":
                try:
                    f = self.fonts.get(script, 700, 100)
                    bb = f.getbbox(probes.get(script, "H"))
                    h = bb[3] - bb[1]
                    sc[script] = float(cap_lat) / float(h) * bias if h else 1.0
                except Exception:
                    sc[script] = 1.0
            else:
                sc[script] = float(v) * bias
        return sc

    def _schedule(self):
        """[(burst centre time, language), ...]: derived from first_switch_s / hold_s,
        with per-language overrides from switch_s and an optional explicit return_s."""
        first = self.order[0]
        sw = self.L.get("switch_s") or {}
        t0 = float(self.L.get("first_switch_s", 3.6))
        hold = float(self.L.get("hold_s", 1.2))
        seq = [(-1e9, first)]
        for k, lang in enumerate(self.order[1:]):
            tc = float(sw[lang]) if lang in sw else t0 + k * hold
            seq.append((tc, lang))
        ret = self.L.get("return_s")
        if ret is None:
            ret = t0 + len(self.order[1:]) * hold
        if ret is not False:
            seq.append((float(ret), first))
        seq.sort(key=lambda p: p[0])
        return seq

    def _latin_ascent(self, i):
        return self.fonts.get("latin", self.weights[i], self.lines[i]["size"]).getmetrics()[0]

    def _baseline_grid(self):
        """TextLayer draws with anchor 'la' at (x, y); we keep the resulting baselines and
        draw every language with anchor 'ls' on them, so all languages share the grid."""
        y = self.t["block_top"]
        base = []
        for i, ln in enumerate(self.lines):
            base.append(y + self._latin_ascent(i))
            lh = ln["size"]
            if i == 0:
                y += int(lh * 1.55)       # breathing space after the display line
            else:
                y += int(lh * 1.22)
        # Devanagari / Arabic get slightly more air between the body lines
        self._extra = {}
        for script, frac in self.L.get("line_height_extra", {}).items():
            self._extra[script] = [0] + [int(round(self.lines[i]["size"] * 1.22 * frac * i))
                                         for i in range(1, self.n)]
        return base, 0

    def _clamp_to_safe(self):
        """Measure the rendered rasters of every language; if the lowest ink crosses
        safe_bottom, move the whole block up (all languages together, so the block never
        jumps between languages). Returns the shift in px."""
        if not self.L.get("clamp_safe", True):
            return 0
        low, high = 0, self.H
        for lang in self.order:
            for r in self.rasters[lang]:
                if r is not None:
                    low = max(low, r["y"] + r["h"] + 6)   # + 6 px fade-in rise
                    high = min(high, r["y"])
        sb = self.t.get("safe_bottom", self.H)
        st = self.t.get("safe_top", 0)
        shift = max(0, low - sb)
        if high - shift < st:                       # cannot satisfy both: do not cross the top
            shift = max(0, high - st)
        if shift:
            for lang in self.order:
                for r in self.rasters[lang]:
                    if r is not None:
                        r["y"] -= shift
                        r["cap_top"] -= shift
                        r["baseline"] -= shift
        return shift

    # ------------------------------------------------------------------ text shaping
    def _runs(self, text, script):
        """Split a line into (script, substring) runs so every glyph has a font."""
        chain = [script] + [s for s in self.L["fallback_order"] if s != script]
        runs = []
        for ch in text:
            if ch.isspace() or unicodedata.category(ch).startswith("M"):
                key = runs[-1][0] if runs else script       # attach to the previous run
            else:
                key = next((s for s in chain if self.fonts.covers(s, ch)), script)
            if runs and runs[-1][0] == key:
                runs[-1][1] += ch
            else:
                runs.append([key, ch])
        return [(k, s) for k, s in runs]

    def _shape_rtl(self, text):
        if _HAVE_ARABIC:
            try:
                # keep the harakat (tanween in "يميناً ويساراً"); presentation forms exist in the font
                reshaper = arabic_reshaper.ArabicReshaper({"delete_harakat": False})
                reshaped = reshaper.reshape(text)
                return _bidi_display(reshaped), True        # visual order, draw LTR with BASIC layout
            except Exception:
                pass
        return text, False                                  # raqm will shape/reorder with direction=rtl

    def _measure(self, runs, lang, weight, size, basic):
        tot = 0.0
        for script, s in runs:
            f = self.fonts.get(script, weight, size * self.scale[script] / self.scale[LANG_SCRIPT[lang]], basic)
            if lang in RTL and not basic and _HAVE_RAQM:
                tot += f.getlength(s, direction="rtl")
            else:
                tot += f.getlength(s)
        return tot

    def _render_line(self, lang, i):
        """Raster one line of one language at full opacity into a padded 'L' array.
        Returns dict(mask, x, y, w, cap_top, baseline, nchars, size) in frame coordinates."""
        text = self.tr[lang][i]
        script = LANG_SCRIPT[lang]
        weight = self.weights[i]
        rtl = lang in RTL
        W, mx = self.W, self.t["margin_x"]
        inset = DASH_INSET if i == DASH_LINE else 0
        avail = W - 2 * mx - inset
        basic = False
        if rtl:
            shaped, basic = self._shape_rtl(text)
            runs = [(script, shaped)]
        else:
            runs = self._runs(text, script)
        size = self.lines[i]["size"] * self.scale[script]
        width = self._measure(runs, lang, weight, size, basic)
        for _ in range(4):                          # shrink to fit margin_x..W-margin_x
            if width <= avail or size <= 8:
                break
            size = math.floor(size * avail / width * 10) / 10.0
            width = self._measure(runs, lang, weight, size, basic)
        baseline = self.baselines[i] + self._extra.get(script, [0] * self.n)[i] - self.block_shift
        if rtl:
            x0 = W - mx - inset - width
        else:
            x0 = mx + inset
        pad = int(size * 1.6) + 8
        img = Image.new("L", (int(math.ceil(width)) + 2 * pad, int(size * 3) + 2 * pad), 0)
        d = ImageDraw.Draw(img)
        cx, by = float(pad), pad + int(size * 1.6)
        alpha = int(255 * (DASH_ALPHA if i == DASH_LINE else 1.0))
        for rs, s in runs:
            f = self.fonts.get(rs, weight, size * self.scale[rs] / self.scale[script], basic)
            kw = {}
            if rtl and not basic and _HAVE_RAQM:
                kw = {"direction": "rtl"}
            d.text((cx, by), s, font=f, fill=alpha, anchor="ls", **kw)
            cx += f.getlength(s, **kw)
        arr = np.asarray(img, np.uint8)
        ys, xs = np.nonzero(arr)
        if len(ys) == 0:
            return None
        y0, y1, xl, xr = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        crop = arr[y0:y1, xl:xr].copy()
        fx = int(round(x0)) + (xl - pad)
        fy = baseline + (y0 - by)
        # cap / headline top for the drop-out blocks: use the tallest common letter height
        f0 = self.fonts.get(script, weight, size, basic)
        probe = {"latin": "H", "cyrillic": "Н", "jp": "国", "sc": "国", "devanagari": "क", "arabic": "ا"}[script]
        bb = f0.getbbox(probe, anchor="ls")
        cap_top = baseline + bb[1]
        nchars = max(1, sum(1 for c in text if not c.isspace()))
        return {"mask": crop, "x": fx, "y": int(fy), "w": crop.shape[1], "h": crop.shape[0],
                "x_line": int(round(x0)), "width": float(width), "cap_top": int(cap_top),
                "baseline": int(baseline), "nchars": nchars, "size": size}

    # ------------------------------------------------------------------ time functions
    def alpha(self, i, time):
        a = (time - self.in_s[i]) / self.fade_s[i]
        a = _smooth(a)
        o0 = self.t.get("out_s", 1e9)
        od = self.t.get("out_fade_s", 0.5)
        if time > o0:
            b = min(max((time - o0) / od, 0.0), 1.0)
            a *= 1.0 - b * b * (3 - 2 * b)
        return a

    def loop_language(self, loop_index=0):
        """per_loop mode: the language of loop k (forced ``language`` wins)."""
        if self.language:
            return self.language
        return self.loop_order[int(loop_index) % len(self.loop_order)]

    def reveal_burst_p(self, time):
        """per_loop mode: progress 0..1 of the short static burst as the block appears,
        None outside it."""
        rb = self.L.get("reveal_burst") or {}
        if self.mode != "per_loop" or not rb.get("enabled", False):
            return None
        t0, dur = min(self.in_s), float(rb.get("s", 0.24))
        if t0 <= time < t0 + dur - 1e-6:
            return (time - t0) / dur
        return None

    def language_state(self, time, loop_index=0):
        """-> (lang_old, lang_new, p, k): p in [0,1] during a burst (None outside),
        k = index of the switch in the schedule (for deterministic drop-outs).
        per_loop mode: the loop's language, p = reveal-burst progress (old == new)."""
        if self.mode == "per_loop":
            lang = self.loop_language(loop_index)
            return lang, lang, self.reveal_burst_p(time), 0
        tr = float(self.L["transition_s"])
        cur = self.schedule[0][1]
        k_cur = 0
        for k, (tc, lang) in enumerate(self.schedule):
            if k == 0:
                continue
            if abs(time - tc) < tr / 2 - 1e-6:
                prev = self.schedule[k - 1][1]
                return prev, lang, (time - (tc - tr / 2)) / tr, k
            if time >= tc:
                cur, k_cur = lang, k
        return cur, cur, None, k_cur

    def language_at(self, time, loop_index=0):
        old, new, p, _ = self.language_state(time, loop_index)
        return new if (p is None or p >= 0.5) else old

    # ------------------------------------------------------------------ rasterisation
    def _block(self, lang, alphas, time):
        """Paste the visible lines of one language into a full-frame float mask (0..1).
        Returns (mask, bbox or None)."""
        m = np.zeros((self.H, self.W), np.float32)
        bb = None
        for i, a in enumerate(alphas):
            if a <= 0:
                continue
            r = self.rasters[lang][i]
            if r is None:
                continue
            rise = int((1 - a) * 6)
            y, x = r["y"] + rise, r["x"]
            h, w = r["h"], r["w"]
            y0, x0 = max(0, y), max(0, x)
            y1, x1 = min(self.H, y + h), min(self.W, x + w)
            if y1 <= y0 or x1 <= x0:
                continue
            sub = r["mask"][y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32) * (a / 255.0)
            np.maximum(m[y0:y1, x0:x1], sub, out=m[y0:y1, x0:x1])
            b = (x0, y0, x1, y1)
            bb = b if bb is None else (min(bb[0], b[0]), min(bb[1], b[1]), max(bb[2], b[2]), max(bb[3], b[3]))
        return m, bb

    def _static(self, m_old, m_new, bbox, alphas, old, new, p, k, time, strength=1.0):
        """Combine the two rasters with the dieselpunk burst. Returns (mask, row_gain)."""
        S = self.L["static"]
        H, W = self.H, self.W
        x0, y0, x1, y1 = bbox
        x0, y0 = max(0, x0 - 12), max(0, y0 - 16)
        x1, y1 = min(W, x1 + 12), min(H, y1 + 16)
        frame_idx = int(round(time * self.fps))
        g = rng(self.seed, 7700, frame_idx)
        env = math.sin(math.pi * min(max(p, 0.0), 1.0)) * strength   # ramps the artefacts in and out

        # --- 2x2 ordered-dither dissolve (cell = one art pixel) ---------------------------
        cell = int(S["dither_cell_px"])
        yy = (np.arange(y0, y1) // cell) % 2
        xx = (np.arange(x0, x1) // cell) % 2
        thr = BAYER2[yy[:, None], xx[None, :]]
        # old keeps the cells whose threshold is above p, new takes the complementary cells:
        # at p=0.5 each language owns half of the 2x2 cells (checkerboard), by p=1 the new
        # language owns all of them. Linear in p so the four steps are evenly spaced in time.
        q = min(max(p, 0.0), 1.0)
        sub = np.where(thr > q, m_old[y0:y1, x0:x1], 0.0)
        sub = np.maximum(sub, np.where(thr <= q, m_new[y0:y1, x0:x1], 0.0)).astype(np.float32)

        # --- teletype drop-outs: 1-3 characters replaced by a block or an em-dash ----------
        gd = rng(self.seed, 7701, k)
        n_drop = int(gd.integers(S["dropouts"][0], S["dropouts"][1] + 1)) if strength >= 0.5 else 0
        ref = new if p >= 0.5 else old
        for j in range(n_drop):
            start = 0.08 + 0.62 * gd.random()
            dur = 0.10 + 0.12 * gd.random()
            li = int(gd.integers(0, self.n))
            cpos = gd.random()
            kind = gd.random() < 0.6
            if not (start <= p < start + dur):
                continue
            r = self.rasters[ref][li]
            if r is None or alphas[li] <= 0:
                continue
            cw = max(6.0, r["width"] / r["nchars"])
            cx0 = int(r["x_line"] + cpos * (r["width"] - cw))
            cx1 = int(cx0 + cw)
            top, bot = r["cap_top"], r["baseline"]
            a = alphas[li] * (DASH_ALPHA if li == DASH_LINE else 1.0)
            ly0, ly1 = r["y"] - y0, r["y"] + r["h"] - y0
            sx0, sx1 = max(0, cx0 - x0), min(x1 - x0, cx1 - x0)
            if sx1 <= sx0:
                continue
            sub[max(0, ly0):max(0, ly1), sx0:sx1] = 0.0          # the glyph drops
            if kind:                                              # filled block
                sub[max(0, top - y0):max(0, bot - y0), sx0 + 1:sx1 - 1] = a
            else:                                                 # em-dash bar
                mid = (top + bot) // 2
                th = max(2, int((bot - top) * 0.13))
                sub[max(0, mid - th // 2 - y0):max(0, mid + th // 2 + 1 - y0), sx0:sx1] = a

        # --- horizontal band displacements (cathode / teletype roll) -----------------------
        n_b = int(g.integers(S["bands"][0], S["bands"][1] + 1))
        hgt = y1 - y0
        for b in range(n_b):
            bh = int(g.integers(S["band_height_px"][0], S["band_height_px"][1] + 1))
            by = int(g.integers(0, max(1, hgt - bh)))
            mag = g.uniform(S["band_shift_px"][0], S["band_shift_px"][1]) * env
            dx = int(round(mag)) * (1 if g.random() < 0.5 else -1)
            dy = int(g.integers(-2, 3)) if (b == 0 and g.random() < 0.5) else 0
            if dx == 0 and dy == 0:
                continue
            band = sub[by:by + bh].copy()
            shifted = np.zeros_like(band)
            w = band.shape[1]
            if dx >= 0:
                shifted[:, dx:] = band[:, :w - dx]
            else:
                shifted[:, :w + dx] = band[:, -dx:]
            if dy:
                tmp = np.zeros_like(shifted)
                if dy > 0:
                    tmp[dy:] = shifted[:-dy]
                else:
                    tmp[:dy] = shifted[-dy:]
                shifted = tmp
            sub[by:by + bh] = shifted

        # --- luminance flicker + one thin scan band travelling down the block ---------------
        f = g.uniform(S["flicker"][0], S["flicker"][1])
        f_eff = 1.0 - (1.0 - f) * env
        ys = y0 - 8 + (y1 - y0 + 16) * p
        half = S["scan_band_px"] / 2.0
        rows = np.arange(y0, y1, dtype=np.float32)
        wgt = np.clip(1.0 - np.abs(rows - ys) / (half + 1e-6), 0.0, 1.0)
        gain_sub = f_eff * (1.0 + S["scan_gain"] * strength * wgt)
        in_band = wgt > 0.35                                   # slight tear inside the band
        if in_band.any():
            tear = sub[in_band]
            t2 = np.zeros_like(tear)
            t2[:, 2:] = tear[:, :-2]
            sub[in_band] = t2

        m = np.zeros((H, W), np.float32)
        m[y0:y1, x0:x1] = np.clip(sub, 0.0, 1.0)
        row_gain = np.ones(H, np.float32)
        row_gain[y0:y1] = gain_sub
        return m, row_gain, (x0, y0, x1, y1)

    # ------------------------------------------------------------------ public render
    def is_visible(self, time) -> bool:
        """False when render() would return the frame untouched (text-free frame)."""
        if time < min(self.in_s) or time >= self.t.get("out_s", 1e9) + self.t.get("out_fade_s", 0.5):
            return False
        return max(self.alpha(i, time) for i in range(self.n)) > 0

    def render(self, frame_rgb: np.ndarray, time: float, loop_index: int = 0) -> np.ndarray:
        """Composite the text onto an RGB uint8 frame. ``time`` is the time inside the
        15 s loop; ``loop_index`` selects the language in per_loop mode."""
        if time < min(self.in_s) or time >= self.t.get("out_s", 1e9) + self.t.get("out_fade_s", 0.5):
            return frame_rgb
        alphas = [self.alpha(i, time) for i in range(self.n)]
        vis = max(alphas)
        if vis <= 0:
            return frame_rgb
        old, new, p, k = self.language_state(time, loop_index)
        if p is None:
            mask, bb = self._block(new, alphas, time)
            if bb is None:
                return frame_rgb
            row_gain = None
            region = bb
        elif old == new:
            # per_loop reveal burst: the block resolves out of nothing through the static
            m_new, bb = self._block(new, alphas, time)
            if bb is None:
                return frame_rgb
            strength = float((self.L.get("reveal_burst") or {}).get("strength", 0.6))
            mask, row_gain, region = self._static(np.zeros_like(m_new), m_new, bb, alphas,
                                                  new, new, p, 0, time, strength=strength)
        else:
            m_old, bb_old = self._block(old, alphas, time)
            m_new, bb_new = self._block(new, alphas, time)
            if bb_old is None and bb_new is None:
                return frame_rgb
            bb_old = bb_old or bb_new
            bb_new = bb_new or bb_old
            union = (min(bb_old[0], bb_new[0]), min(bb_old[1], bb_new[1]),
                     max(bb_old[2], bb_new[2]), max(bb_old[3], bb_new[3]))
            mask, row_gain, region = self._static(m_old, m_new, union, alphas, old, new, p, k, time)
            # shade follows a blend of the two blocks so it does not pop
            bb = tuple(int(round(a * (1 - p) + b * p)) for a, b in zip(bb_old, bb_new))

        W, H = self.W, self.H
        # soft local darkening behind the block (same recipe as TextLayer)
        shade = Image.new("L", (W, H), 0)
        sd = ImageDraw.Draw(shade)
        x0, y0, x1, y1 = bb
        sd.rounded_rectangle((x0 - 70, y0 - 50, x1 + 90, y1 + 50), radius=60, fill=int(255 * 0.42))
        shade = shade.filter(ImageFilter.GaussianBlur(70))
        shade_arr = np.asarray(shade, np.float32) / 255.0 * vis
        if self.scrim is not None:
            # tighter, very soft dark scrim behind the block only (cfg["text"]["scrim"]),
            # fading with the text; combined multiplicatively with the soft shade
            sc = self.scrim
            px, py = sc["pad_px"]
            sm = Image.new("L", (W, H), 0)
            ImageDraw.Draw(sm).rounded_rectangle((x0 - px, y0 - py, x1 + px, y1 + py),
                                                 radius=int(sc["radius_px"]), fill=255)
            sm = sm.filter(ImageFilter.GaussianBlur(float(sc["feather_px"]) / 2.0))
            scrim_arr = np.asarray(sm, np.float32) / 255.0 * float(sc["opacity"]) * vis
            shade_arr = 1.0 - (1.0 - shade_arr) * (1.0 - scrim_arr)
        shade_arr = shade_arr[..., None]
        out = frame_rgb.astype(np.float32) * (1 - shade_arr) + np.array([6, 6, 9], np.float32) * shade_arr

        # text: single colour, optional per-row luminance gain during a burst; block region only
        rx0, ry0, rx1, ry1 = region
        rx0, ry0, rx1, ry1 = max(0, rx0 - 8), max(0, ry0 - 8), min(W, rx1 + 8), min(H, ry1 + 8)
        m2 = mask[ry0:ry1, rx0:rx1]
        sh = self.L.get("shadow") or {}
        if sh.get("enabled", False) and m2.size:
            # thin dark halo: dilate the text mask by a couple of px, soften, draw dark under it
            r = int(sh.get("px", 2))
            halo = Image.fromarray((m2 * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(2 * r + 1))
            if sh.get("blur_px", 0):
                halo = halo.filter(ImageFilter.GaussianBlur(float(sh["blur_px"])))
            h = np.asarray(halo, np.float32) / 255.0 * float(sh.get("opacity", 0.55))
            h = np.maximum(h - m2, 0.0)[..., None]          # only outside the glyphs
            out[ry0:ry1, rx0:rx1] *= (1 - h)
        m = m2[..., None]
        col = np.broadcast_to(self.col, (ry1 - ry0, rx1 - rx0, 3)).astype(np.float32)
        if row_gain is not None:
            col = np.clip(col * row_gain[ry0:ry1, None, None], 0, 255)
        out[ry0:ry1, rx0:rx1] = out[ry0:ry1, rx0:rx1] * (1 - m) + col * m
        return np.clip(out, 0, 255).astype(np.uint8)


# ===================================================================== standalone preview
def _load_background(time, frames_dir: Path, test_dir: Path, W, H):
    """A real render without baked-in text if available (frames before the first fade-in,
    or the text-free hero frame for the late part), else None."""
    cands = []
    if time >= 9.0:
        cands += [frames_dir / "f0449.png", test_dir / "f0449.png"]
    cands += [frames_dir / "f0044.png", frames_dir / "f0040.png", test_dir / "f0041.png",
              test_dir / "f0020.png", test_dir / "f0000.png", test_dir / "f0240.png"]
    for c in cands:
        if c.exists():
            im = Image.open(c).convert("RGB")
            if im.size != (W, H):
                im = im.resize((W, H), Image.NEAREST)
            return np.asarray(im)
    return None


def _neutral_background(W, H, seed=3):
    g = np.random.default_rng(seed)
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    base = (14 + 18 * y)[..., None] * np.array([1.0, 0.98, 1.08], np.float32)
    noise = g.integers(-3, 4, size=(H // 4, W // 4, 1)).repeat(4, 0).repeat(4, 1)
    return np.clip(base + noise, 0, 255).astype(np.uint8)


def _label(img, text, xy, size=28):
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(str(ROOT / "assets/fonts/ArchivoNarrow[wght].ttf"), size)
    bb = d.textbbox(xy, text, font=f)
    d.rectangle((bb[0] - 6, bb[1] - 4, bb[2] + 6, bb[3] + 4), fill=(0, 0, 0))
    d.text(xy, text, font=f, fill=(255, 200, 80))
    return img


def _fixed_background(path, W, H):
    im = Image.open(path).convert("RGB")
    if im.size != (W, H):
        im = im.resize((W, H), Image.NEAREST)
    return np.asarray(im)


def preview(out_path: str, times=None, cfg=None, neutral=False, bg_path=None):
    from src.core.common import load_config
    cfg = cfg or load_config()
    layer = MultilingualTextLayer(cfg)
    W, H = layer.W, layer.H
    times = times or [2.0, 4.9, 6.0, 7.5, 9.6, 11.0, 12.6, 14.0, 14.8]
    frames_dir, test_dir = paths().renders / "frames", paths().renders / "test"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    stem = out_path.with_suffix("")
    fixed = _fixed_background(bg_path, W, H) if bg_path else None

    rendered = []
    for tm in times:
        if fixed is not None:
            bg = fixed
        else:
            bg = None if neutral else _load_background(tm, frames_dir, test_dir, W, H)
        if bg is None:
            bg = _neutral_background(W, H)
        img = layer.render(bg, tm)
        old, new, p, _ = layer.language_state(tm)
        tag = f"t={tm:.2f}s  {new.upper()}" if p is None else f"t={tm:.2f}s  {old.upper()}>{new.upper()} p={p:.2f}"
        rendered.append((tm, Image.fromarray(img), tag))

    cols = 3
    rows = int(math.ceil(len(rendered) / cols))
    # 1) full frames, 3x3 at full resolution
    sheet = Image.new("RGB", (cols * W, rows * H), (0, 0, 0))
    for n, (tm, im, tag) in enumerate(rendered):
        c, r = n % cols, n // cols
        sheet.paste(_label(im.copy(), tag, (24, 24), 40), (c * W, r * H))
    sheet.save(out_path, optimize=False)
    # 2) 540x960 mobile downscale (LANCZOS, like a phone would)
    small = Image.new("RGB", (cols * 540, rows * 960), (0, 0, 0))
    for n, (tm, im, tag) in enumerate(rendered):
        c, r = n % cols, n // cols
        small.paste(_label(im.resize((540, 960), Image.LANCZOS), tag, (12, 12), 20), (c * 540, r * 960))
    small.save(f"{stem}_540.png")
    # 3) text-block crops at 100 % for legibility
    y_top = max(0, cfg["text"]["block_top"] - layer.block_shift - 110)
    y_bot = min(H, cfg["text"].get("safe_bottom", H) + 40)
    ch = y_bot - y_top
    crops = Image.new("RGB", (W, ch * len(rendered)), (0, 0, 0))
    for n, (tm, im, tag) in enumerate(rendered):
        crops.paste(_label(im.crop((0, y_top, W, y_bot)), tag, (W - 330, 10), 28), (0, n * ch))
    crops.save(f"{stem}_crops.png")
    print("wrote", out_path, f"{stem}_540.png", f"{stem}_crops.png")
    return layer


def preview_transition(out_path: str, centre_s: float, cfg=None, n=12, neutral=False, bg_path=None):
    """A strip of consecutive frames across one static burst (text block crops)."""
    from src.core.common import load_config
    cfg = cfg or load_config()
    layer = MultilingualTextLayer(cfg)
    W, H = layer.W, layer.H
    fixed = _fixed_background(bg_path, W, H) if bg_path else None
    fps = layer.fps
    tr = layer.L["transition_s"]
    f0 = int(round((centre_s - tr / 2) * fps)) - 1
    frames_dir, test_dir = paths().renders / "frames", paths().renders / "test"
    y_top = max(0, cfg["text"]["block_top"] - layer.block_shift - 60)
    y_bot = min(H, cfg["text"].get("safe_bottom", H) + 20)
    ch = y_bot - y_top
    strip = Image.new("RGB", (W, ch * n), (0, 0, 0))
    for j in range(n):
        tm = (f0 + j) / fps
        bg = fixed if fixed is not None else (None if neutral else _load_background(tm, frames_dir, test_dir, W, H))
        if bg is None:
            bg = _neutral_background(W, H)
        im = Image.fromarray(layer.render(bg, tm))
        old, new, p, _ = layer.language_state(tm)
        tag = f"f{f0 + j}  t={tm:.3f}  " + (new.upper() if p is None else f"{old.upper()}>{new.upper()} p={p:.2f}")
        strip.paste(_label(im.crop((0, y_top, W, y_bot)), tag, (W - 400, 8), 26), (0, j * ch))
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    strip.save(out_path)
    print("wrote", out_path)


def main():
    ap = argparse.ArgumentParser(description="Multilingual text layer preview (no renderer needed)")
    ap.add_argument("--out", default="previews/multilingual_sheet.png")
    ap.add_argument("--times", default=None, help="comma-separated seconds")
    ap.add_argument("--neutral", action="store_true", help="dark neutral background instead of renders/")
    ap.add_argument("--transition", type=float, default=None, help="centre time of a burst to strip out")
    ap.add_argument("--bg", default=None, help="composite every time over this PNG (e.g. renders/test/f0241.png)")
    ap.add_argument("--config", default=None)
    add_scene_arg(ap)
    args = ap.parse_args()
    use_scene_arg(args)
    args.out = str(paths().resolve(args.out))
    args.bg = str(paths().resolve(args.bg)) if args.bg else None
    from src.core.common import load_config
    cfg = load_config(args.config)
    times = [float(x) for x in args.times.split(",")] if args.times else None
    if args.transition is not None:
        preview_transition(args.out, args.transition, cfg=cfg, neutral=args.neutral, bg_path=args.bg)
    else:
        layer = preview(args.out, times, cfg=cfg, neutral=args.neutral, bg_path=args.bg)
        print("schedule:", ", ".join(f"{l}@{t:.2f}" for t, l in layer.schedule if t > -1e8))
        print("block shift (safe clamp):", layer.block_shift, "px")
        for lang in layer.order:
            sizes = [f"{r['size']:.0f}" if r else "-" for r in layer.rasters[lang]]
            print(f"  {lang}: sizes {sizes}")


if __name__ == "__main__":
    main()
