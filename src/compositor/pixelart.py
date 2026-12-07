"""
Material-aware pixel-art compositor.

Takes the 2x supersampled HDR frame plus G-buffer passes and produces the
1080x1920 pixel-art image:

  1. grading / post-production in linear HDR (see grade.py: breathing exposure, bloom + halation,
     filmic tonemap, lifted tinted blacks, S-curve, split tone, vignette) -> display sRGB
  2. semantic class map (sky / smoke / fire / thin structures / near / mid /
     distant architecture / water) from material id, depth, emission and the
     volumetric transmittance
  3. class-constrained cluster averaging: each class is averaged over its own
     pixel-cluster grid (1..4 output px) WITHOUT mixing colours across class
     boundaries, so silhouettes stay crisp while surfaces become clusters
  4. palette quantisation (designed Oklab ramps, Oklab nearest) with per-class
     ordered / blue-noise dithering evaluated per cluster cell
  5. thin-structure coverage preservation (tower lattice, drones, figures)

All patterns are anchored in screen space and static over time: the camera
barely moves, so architecture stays stable and smoke drifts through a fixed
dither field like hand-animated pixel art.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import cv2

from src.core.common import ROOT
from src.smoke.textures import blue_noise
from src.compositor.grade import grade, chromatic_offset
from src.compositor.matrix_post import matrix_post

# ------------------------------------------------------------------ classes
C_SKY, C_SMOKE, C_FIRE, C_THIN, C_NEAR, C_MID, C_FAR, C_WATER = range(8)
THIN_MATS = {7, 8, 9, 10, 12, 15, 19, 20, 22, 23, 24, 70, 71, 72, 75, 79, 98}   # 98: library people (A15)
ARCH_MATS = {1, 2, 4, 5, 6, 13, 14, 16, 17, 18, 11, 21}
THIN_MATS |= {40, 41, 42, 43, 44, 46, 47, 61}      # dieselpunk aircraft: hulls, insignia, engines, nav lights, exhaust, prop discs
ARCH_MATS |= {45, 48, 49}                          # dieselpunk masses: airship skin, banners
ARCH_MATS |= {25, 26}                              # generic landmarks (src/architecture/landmarks.py): stone, metal
ARCH_MATS |= set(range(90, 98))                    # generic detail materials (src/architecture/instancer.py)
THIN_MATS |= {50, 51, 52, 55, 56}                  # press: statue bronze, vest, bands, vest figures, tricolour
ARCH_MATS |= {53, 54, 57, 58, 59, 60}              # press masses: pedestal, graffiti, bin, barrier, scorched metal, truck
THIN_MATS |= {80, 81, 83, 84, 85}                  # rave: dancers, dogs, laser beams, laser dots, strobe lamps
ARCH_MATS |= {82}                                  # rave masses: speakers, van, generator, truss, DJ table
THIN_MATS |= {63}                                  # set dressing: lamp posts
ARCH_MATS |= {62, 64}                              # set dressing: trees, benches / bins / rubble (59 = burnt cars, press)
THIN_MATS |= {86}                                  # weather: lightning bolt ribbon (1.3 art-px core keeps 1-px ownership)


def srgb(y):
    y = np.clip(y, 0, 1)
    return np.where(y <= 0.0031308, 12.92 * y, 1.055 * np.power(y, 1 / 2.4) - 0.055)


# ------------------------------------------------------------------ Oklab
def srgb_to_oklab(c):
    c = np.asarray(c, np.float32)
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    l = 0.4122214708 * lin[..., 0] + 0.5363325363 * lin[..., 1] + 0.0514459929 * lin[..., 2]
    m = 0.2119034982 * lin[..., 0] + 0.6806995451 * lin[..., 1] + 0.1073969566 * lin[..., 2]
    s = 0.0883024619 * lin[..., 0] + 0.2817188376 * lin[..., 1] + 0.6299787005 * lin[..., 2]
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    b = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return np.stack([L, a, b], axis=-1)


def oklab_to_srgb(lab):
    lab = np.asarray(lab, np.float32)
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    r = +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    bb = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    lin = np.clip(np.stack([r, g, bb], axis=-1), 0, 1)
    return np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * np.power(lin, 1 / 2.4) - 0.055)


# ------------------------------------------------------------------ palette
def _ramp(stops, n):
    """n colours through the sRGB `stops`, interpolated in Oklab and re-spaced so the lightness
    steps are perceptually even (pixel art reads by value first)."""
    lab = srgb_to_oklab(np.array(stops, np.float32))
    seg = np.cumsum(np.r_[0.0, np.abs(np.diff(lab[:, 0]))])             # arc length in L
    if seg[-1] < 1e-6:
        seg = np.linspace(0, 1, len(stops))
    seg = seg / seg[-1]
    t = np.linspace(0, 1, n)
    out = np.stack([np.interp(t, seg, lab[:, k]) for k in range(3)], axis=-1)
    return [tuple(c) for c in oklab_to_srgb(out)]


RAMP_GROUPS = ("sky", "neutral", "cold", "warmstone", "smokewarm", "smokecold", "ember", "fire")


def build_palette(override=None):
    """Designed palette (sRGB 0..1) with a group tag per entry.

    override (a look's `pixel_art.palette`): {"ramps": {group: [sRGB stops...]}, "tint": [r, g, b]}. A ramp listed
    replaces the designed stops of that group (RAMP_GROUPS; "fire" replaces the whole fire ramp, split into its three
    groups as usual) with the same number of colours; "tint" multiplies every non-accent colour, so a look can reach
    a sepia or a true blue night the grade alone cannot. Without it the palette is the designed one, unchanged.

    Night blacks with an indigo cast, cold blue-grey architecture in shadow against warm limestone on
    the fire side, a long perceptually-even fire ramp (oxblood -> vermilion -> amber -> pale yellow ->
    near-white core), smoke lit from below (umber) going cold slate-violet at the top, and a handful of
    accents (searchlight white, navigation red/green, flare red, emergency blue) that the LUT keeps pure.

    RAMP_STEPS scales every ramp (1.6 = the fine-grained 540x960 budget: ~100-160 colours in use per frame,
    still quantised but reading as a pre-rendered background rather than coarse pixel art)."""
    P = []
    G = []
    def add(entries, group):
        P.extend(entries); G.extend([group] * len(entries))
    def n_(k):
        return max(2, int(round(k * RAMP_STEPS)))
    ramps = (override or {}).get("ramps", {})
    unknown = set(ramps) - set(RAMP_GROUPS)
    if unknown:
        raise ValueError(f"pixel_art.palette.ramps: unknown groups {sorted(unknown)}; overridable: {list(RAMP_GROUPS)}")
    def S(group, stops):
        return [tuple(float(c) for c in st) for st in ramps[group]] if group in ramps else stops
    add(_ramp(S("sky", [(0.010, 0.010, 0.018), (0.028, 0.028, 0.052), (0.058, 0.061, 0.100), (0.105, 0.115, 0.170)]), n_(7)), "sky")
    add(_ramp(S("neutral", [(0.028, 0.026, 0.030), (0.105, 0.100, 0.105), (0.230, 0.220, 0.215), (0.360, 0.345, 0.335)]), n_(6)), "neutral")
    add(_ramp(S("cold", [(0.060, 0.072, 0.115), (0.135, 0.160, 0.225), (0.250, 0.290, 0.370), (0.410, 0.455, 0.540)]), n_(7)), "cold")
    add(_ramp(S("warmstone", [(0.160, 0.090, 0.050), (0.340, 0.200, 0.110), (0.550, 0.360, 0.200), (0.760, 0.550, 0.330), (0.900, 0.740, 0.520)]), n_(8)), "warmstone")
    add(_ramp(S("smokewarm", [(0.090, 0.055, 0.040), (0.200, 0.125, 0.080), (0.340, 0.225, 0.150), (0.500, 0.360, 0.255)]), n_(7)), "smokewarm")
    add(_ramp(S("smokecold", [(0.075, 0.072, 0.095), (0.160, 0.155, 0.190), (0.280, 0.270, 0.315), (0.430, 0.415, 0.465)]), n_(7)), "smokecold")
    add(_ramp(S("ember", [(0.280, 0.090, 0.035), (0.470, 0.165, 0.055), (0.660, 0.270, 0.080), (0.820, 0.410, 0.130), (0.930, 0.560, 0.220), (0.980, 0.720, 0.380)]), n_(10)), "ember")   # saturated fire-lit smoke / glow
    nf = n_(13)
    fire = _ramp(S("fire", [(0.200, 0.010, 0.006), (0.420, 0.030, 0.010), (0.700, 0.095, 0.020), (0.900, 0.250, 0.030),
                  (1.000, 0.470, 0.080), (1.000, 0.650, 0.200), (1.000, 0.820, 0.420), (1.000, 0.930, 0.700),
                  (1.000, 0.975, 0.900)]), nf)
    a, b = round(nf * 4 / 13), round(nf * 8 / 13)
    add(fire[:a], "firedark")                                                  # oxblood -> dark red (embers, coals)
    add(fire[a:b], "firemid")                                                  # vermilion -> red-orange
    add(fire[b:], "fire")                                                      # orange -> amber -> pale -> white core
    add([(0.30, 0.48, 1.00), (0.72, 0.82, 1.00), (0.78, 0.86, 1.00)], "blue")  # emergency blue strobes, the bolt's cold core
    add([(0.92, 0.12, 0.08), (0.18, 0.85, 0.34)], "nav")                       # drone navigation lights
    add([(1.00, 0.22, 0.12)], "flare")                                         # the parachute flare
    add([(0.97, 0.95, 0.90)], "white")                                         # searchlight / tower beacon
    # dieselpunk layer: faction colours (EAST rust / WEST slate / emblem bone)
    add([(0.25, 0.07, 0.05), (0.40, 0.10, 0.07), (0.55, 0.12, 0.08)], "rust")      # EAST hull bloom / banner field / emblem
    add([(0.06, 0.06, 0.07), (0.12, 0.13, 0.145), (0.19, 0.20, 0.21)], "slate")   # WEST hull / banner field
    add([(0.86, 0.82, 0.72), (0.90, 0.88, 0.84)], "bone")                          # emblem roundels, banner trim
    # press layer: the yellow vest (the only saturated non-fire colour) and the tricolour
    add([(0.95, 0.85, 0.08), (0.70, 0.62, 0.05), (0.45, 0.40, 0.04)], "hivis")
    add([(0.05, 0.20, 0.55), (0.90, 0.90, 0.87), (0.80, 0.12, 0.12)], "tricolour")
    # rave layer: the only green in the film (laser beams, pool light on the dancers) and the 2-frame strobes
    add([(0.02, 0.10, 0.05), (0.04, 0.24, 0.10), (0.08, 0.45, 0.18),
         (0.16, 0.78, 0.30), (0.45, 0.95, 0.55), (0.80, 1.00, 0.86)], "laser")   # bottle green -> laser green -> mint-white
    add([(0.93, 0.97, 0.95), (1.00, 1.00, 1.00)], "strobe")                       # 2-frame white flashes, the bolt
    # weather layer: near-neutral pale ramp for the rain streaks / splashes (they cross sky, smoke and architecture;
    # without it the faint grey streaks snap to the nearest sky indigo and vanish). Leaflets land on bone / slate.
    add([(0.14, 0.15, 0.17), (0.30, 0.32, 0.36), (0.52, 0.55, 0.60), (0.74, 0.77, 0.82)], "rain")
    # horizon layer: the dull red-orange ember line under the mushroom caps and the fading young cloud (sky class)
    add([(0.30, 0.12, 0.06), (0.52, 0.20, 0.08)], "horizon")
    pal = np.clip(np.array(P, np.float32), 0, 1)
    G = np.array(G)
    tint = (override or {}).get("tint")
    if tint is not None:
        keep = np.isin(G, list(ACCENT_GROUPS))
        pal = np.where(keep[:, None], pal, np.clip(pal * np.asarray(tint, np.float32), 0, 1)).astype(np.float32)
    return pal, G


RAMP_STEPS = 1.9                                   # ramp density multiplier (1.0 = the original 270x480 palette)
ACCENT_GROUPS = {"blue", "nav", "flare", "white", "strobe"}      # laser is not an accent: the pool light on the dancers / lawn must stay green


class PaletteLUT:
    def __init__(self, palette, n=48, tag="all", accent=None):
        """accent: bool mask of entries that are only chosen for colours very close to them (they are
        kept pure for the lights they represent, never used to approximate a muddy mid-tone)."""
        self.pal = palette
        self.n = n
        accent = np.zeros(len(palette), bool) if accent is None else np.asarray(accent, bool)
        key = hashlib.sha1(np.ascontiguousarray(palette, np.float32).tobytes() + accent.tobytes()).hexdigest()[:8]
        fname = f"palette_lut_{tag}_{n}_{key}.npy"
        shipped = ROOT / "assets" / "textures" / fname         # the designed palette's LUTs ship with the repo
        if shipped.exists():
            self.lut = np.load(shipped)
            return
        # any other palette (a look's pixel_art.palette) is cached outside the repo
        import os
        cache = Path(os.environ.get("PAC_LUT_CACHE", "~/.cache/pac/palette_lut")).expanduser() / fname
        if cache.exists():
            self.lut = np.load(cache)
            return
        cache.parent.mkdir(parents=True, exist_ok=True)
        g = (np.arange(n) + 0.5) / n
        R, G, B = np.meshgrid(g, g, g, indexing="ij")
        grid = np.stack([R, G, B], axis=-1).reshape(-1, 3)
        lab = srgb_to_oklab(grid)
        plab = srgb_to_oklab(palette)
        # weight lightness more: pixel art reads by value first
        w = np.array([1.1, 1.0, 1.0], np.float32)
        penalty = np.where(accent, 0.012, 0.0).astype(np.float32)[None]      # ~0.11 Oklab units
        idx = np.zeros(len(grid), np.int32)
        for i in range(0, len(grid), 65536):
            d = (((lab[i:i + 65536, None, :] - plab[None]) * w) ** 2).sum(-1) + penalty
            idx[i:i + 65536] = d.argmin(1)
        self.lut = idx.reshape(n, n, n).astype(np.int32)
        np.save(cache, self.lut)

    def quantize(self, img):
        q = np.clip((img * self.n).astype(np.int32), 0, self.n - 1)
        idx = self.lut[q[..., 0], q[..., 1], q[..., 2]]
        return self.pal[idx], idx


BAYER8 = (np.array([
    [0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26], [12, 44, 4, 36, 14, 46, 6, 38],
    [60, 28, 52, 20, 62, 30, 54, 22], [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25],
    [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21]], np.float32) + 0.5) / 64.0


# ------------------------------------------------------------------ core
class PixelArtCompositor:
    def __init__(self, cfg):
        self.cfg = cfg
        self.pa = cfg["pixel_art"]
        self.grade = cfg["grading"]
        px = int(cfg["output"].get("pixel_scale", 1))
        self.W, self.H = cfg["output"]["width"] // px, cfg["output"]["height"] // px
        self.ss = cfg["output"]["supersample"]
        self.period_s = cfg["output"]["frames"] / cfg["output"]["fps"]
        self.pal, groups = build_palette(self.pa.get("palette"))
        from src.compositor.styles import spec as _style_spec
        self.style = _style_spec(self.pa)
        # class-specific sub-palettes: material decides which ramps may be used
        subsets = {
            "sky":   {"sky", "neutral", "cold", "smokecold", "smokewarm", "laser",
                      "rain", "horizon", "strobe"},                          # + rain sheets, mushroom embers, the white pinpoint
            "smoke": {"sky", "neutral", "smokewarm", "smokecold", "ember", "warmstone", "fire", "cold", "laser", "strobe",
                      "rain", "horizon"},
            "fire":  {"firedark", "firemid", "fire", "ember", "warmstone", "smokewarm", "neutral", "flare", "white"},
            "arch":  {"sky", "neutral", "cold", "warmstone", "smokecold", "smokewarm", "ember", "firemid", "fire",
                      "blue", "nav", "flare", "white",
                      "rust", "slate", "bone", "hivis", "tricolour",         # + dieselpunk / press accents
                      "laser", "strobe",                                    # + rave (beams, dancers, stage, strobes)
                      "rain"},                                              # + rain streaks over the buildings / crowd
            "water": {"sky", "neutral", "cold", "smokecold", "fire", "warmstone", "blue", "white"},
        }
        self.luts = {}
        for name, grp in subsets.items():
            m = np.isin(groups, list(grp))
            self.luts[name] = PaletteLUT(self.pal[m], tag=name, accent=np.isin(groups[m], list(ACCENT_GROUPS)))
        self.class_lut = {C_SKY: "sky", C_SMOKE: "smoke", C_FIRE: "fire", C_THIN: "arch",
                          C_NEAR: "arch", C_MID: "arch", C_FAR: "arch", C_WATER: "water"}
        self.blue = blue_noise()
        cs = self.pa["cluster_sizes"]
        self.cluster = {C_SKY: cs["sky"], C_SMOKE: cs["smoke"], C_FIRE: cs["fire"], C_THIN: cs["thin"],
                        C_NEAR: cs["near"], C_MID: cs["mid"], C_FAR: cs["distant"], C_WATER: cs["water"]}
        da = self.pa["dither_amplitude"]
        self.dither_amp = {C_SKY: da["sky"], C_SMOKE: da["smoke"], C_FIRE: da["fire"], C_THIN: da["fire"],
                           C_NEAR: da["architecture"], C_MID: da["architecture"], C_FAR: da["architecture"] * 1.3,
                           C_WATER: da["water"]}
        self.dither_kind = {C_SKY: "bayer", C_SMOKE: "blue", C_FIRE: "blue", C_THIN: "none",
                            C_NEAR: "bayer", C_MID: "bayer", C_FAR: "bayer", C_WATER: "bayer"}
        self._dither_cache = {}

    # ------------------------------------------------------------ class map
    def classify(self, mat, depth, emis_lum, trans, hdr_lum, hdr_rgb):
        pa = self.pa
        cls = np.full(mat.shape, C_MID, np.int8)
        cls[depth > pa["mid_m"]] = C_MID
        cls[depth <= pa["mid_m"]] = C_NEAR
        cls[depth > pa["distant_m"]] = C_FAR
        cls[mat == 3] = C_WATER
        cls[mat == 0] = C_SKY
        thin = np.isin(mat, list(THIN_MATS))
        cls[thin] = C_THIN
        # fire: bright warm pixels (volumetric flames, billboards, emissive windows of burning blocks)
        r, g, b = hdr_rgb[..., 0], hdr_rgb[..., 1], hdr_rgb[..., 2]
        fire = (hdr_lum > 0.9) & (r > g * 1.15) & (g > b * 1.1)
        fire |= (emis_lum > 1.5) & (r > g)
        cls[fire] = C_FIRE
        # smoke dominates where the volumetric layer hides most of what is behind
        smoke = trans < 0.45
        cls[smoke & ~fire] = C_SMOKE
        # thin structures seen through light smoke still count as thin
        cls[thin & (trans > 0.25) & ~fire] = C_THIN
        return cls

    # ------------------------------------------------------ cluster averaging
    def _cell_average(self, img, mask, s):
        """Average img over s x s output-pixel cells (2s x 2s input px) restricted to mask. Returns at output res."""
        k = s * self.ss
        H, W = mask.shape
        Hc, Wc = H // k, W // k
        m = mask.astype(np.float32)
        num = cv2.resize(img * m[..., None], (Wc, Hc), interpolation=cv2.INTER_AREA)
        den = cv2.resize(m, (Wc, Hc), interpolation=cv2.INTER_AREA)
        avg = num / np.maximum(den[..., None], 1e-6)
        # expand back to output resolution (nearest, so cells stay flat)
        avg = cv2.resize(avg, (self.W, self.H), interpolation=cv2.INTER_NEAREST)
        cov = cv2.resize(den, (self.W, self.H), interpolation=cv2.INTER_NEAREST)
        return avg, cov

    # ---------------------------------------------------------------- main
    def process(self, hdr, gbuf, vol_T=None, t=None):
        """hdr: (H2,W2,4) linear rgb + depth. gbuf: list of 4 G-buffer arrays. vol_T: (H2,W2) transmittance.
        t: frame time in seconds (drives the slow exposure breathing; None = off)."""
        albedo, normal, emis, misc = gbuf
        mat = np.rint(normal[..., 3]).astype(np.int32)
        depth = emis[..., 3]
        hdr_rgb = hdr[..., :3]
        hdr_lum = hdr_rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        emis_lum = emis[..., :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        trans = vol_T if vol_T is not None else np.ones_like(depth)
        cls = self.classify(mat, depth, emis_lum, trans, hdr_lum, hdr_rgb)

        # display-referred colour at 2x (graded in linear HDR first)
        disp = grade(hdr_rgb, self.grade, t, self.period_s)
        disp = srgb(disp).astype(np.float32)

        # ---- per-class cluster averages at output resolution
        H, W = self.H, self.W
        out = np.zeros((H, W, 3), np.float32)
        cls_out = np.full((H, W), -1, np.int8)
        best_cov = np.zeros((H, W), np.float32)
        # priority: thin and fire win with low coverage so silhouettes survive
        priority = {C_THIN: 0.22, C_FIRE: 0.30}
        avgs = {}
        for c in [C_SKY, C_FAR, C_MID, C_NEAR, C_WATER, C_SMOKE, C_FIRE, C_THIN]:
            m = cls == c
            if not m.any():
                continue
            s = self.cluster[c]
            avg, cov = self._cell_average(disp, m, s)
            # own-pixel coverage at output res (2x2 block) decides ownership
            cov1 = cv2.resize(m.astype(np.float32), (W, H), interpolation=cv2.INTER_AREA)
            take = cov1 > best_cov
            if c in priority:
                take = cov1 >= priority[c]
            take &= cov1 > 0
            out[take] = avg[take]
            cls_out[take] = c
            best_cov[take] = np.maximum(best_cov[take], cov1[take])
        # any pixel left (should not happen) -> plain downsample
        left = cls_out < 0
        if left.any():
            plain = cv2.resize(disp, (W, H), interpolation=cv2.INTER_AREA)
            out[left] = plain[left]
            cls_out[left] = C_MID
        # dim 'fire' cells (an ember or flame tip averaged with its dark surroundings) are not fire any
        # more: route them to the smoke ramps so they do not become oxblood speckles
        dim = (cls_out == C_FIRE) & (out.max(axis=-1) < 0.33)
        cls_out[dim] = C_SMOKE
        # 1-px chromatic offset on the brightest highlights only (art-pixel scale)
        out = chromatic_offset(out, int(self.grade.get("chromatic_px", 0)))

        # ---- alternative styles (src/compositor/styles.py): smooth and halftone skip the palette
        st = self.style
        if st["kind"] in ("smooth", "halftone"):
            from src.compositor import styles
            res = out if st["kind"] == "smooth" else styles.halftone(out, cls_out, st, C_FIRE)
            res = matrix_post(np.clip(res, 0, 1), self.grade.get("matrix"), t, self.cfg["output"])
            return (res * 255 + 0.5).astype(np.uint8), cls_out
        # ---- ordered / blue-noise dithering per cluster cell, then palette
        yy, xx = np.mgrid[0:H, 0:W]
        th = np.full((H, W), 0.5, np.float32)
        amp = np.zeros((H, W), np.float32)
        for c in range(8):
            m = cls_out == c
            if not m.any():
                continue
            s = self.cluster[c]
            cx, cy = xx // s, yy // s
            kind = self.dither_kind[c]
            if kind == "bayer":
                th[m] = BAYER8[cy % 8, cx % 8][m]
            elif kind == "blue":
                th[m] = self.blue[cy % 64, cx % 64][m]
            amp[m] = self.dither_amp[c]
        dithered = np.clip(out + (th - 0.5)[..., None] * amp[..., None] * 2.0, 0, 1)
        quant = np.zeros_like(out)
        for c in range(8):
            m = cls_out == c
            if not m.any():
                continue
            q, _ = self.luts[self.class_lut[c]].quantize(dithered[m])
            quant[m] = q
        if st["kind"] == "mono":
            from src.compositor import styles
            quant = styles.mono(quant, cls_out, st, C_FIRE)
        quant = matrix_post(quant, self.grade.get("matrix"), t, self.cfg["output"])   # 'Matrix' finish on the art grid
        return (quant * 255 + 0.5).astype(np.uint8), cls_out
