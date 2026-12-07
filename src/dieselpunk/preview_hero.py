"""Standalone preview of the hero fly-by (own EGL context; does not touch the project renderer).

    python -m src.dieselpunk.preview_hero                 # all three images
    python -m src.dieselpunk.preview_hero --film          # previews/hero_pass_film.png   (2x3 film-camera moments)
    python -m src.dieselpunk.preview_hero --detail        # previews/hero_pass_detail.png (closest approach + 2x crop)
    python -m src.dieselpunk.preview_hero --motion        # previews/hero_pass_motion.png (3 consecutive frames)
    python -m src.dieselpunk.preview_hero --bg /tmp/x.png # composite over a real rendered frame instead of the mock

Geometry goes through the real dieselpunk snippets (shader_snippets.glsl, as in preview.py); the leaflets
go through the kind-48 branch (hero_pass.LEAFLET_GLSL), which is therefore compile-checked here. The mock
background is a dark gradient + a tower proxy + bright fire-lit smoke blobs where the film has them (the
explosion column right of centre, the two signature columns at the edges).
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import cv2
import moderngl
import numpy as np

from src.core.common import load_config, camera_state, look_matrices
from src.core.scene import paths
from . import preview as PV
from .hero_pass import HeroPass, LEAFLET_GLSL, LEAFLET_GLSL_CALL

PREVIEWS = paths().previews                       # scenes/<slug>/previews ($SCENE)

FX_FRAG = """
#version 430
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv;
flat in float v_mat; flat in float v_seed; flat in float v_p0; flat in float v_p1;
in float v_depth;
layout(location=0) out vec4 o_color;
uniform float u_time;
float hash21(vec2 p){ vec3 p3 = fract(vec3(p.xyx)*0.1031); p3 += dot(p3,p3.yzx+33.33); return fract((p3.x+p3.y)*p3.z); }
""" + LEAFLET_GLSL + """
void main(){
    int kind = int(v_mat + 0.5);
""" + LEAFLET_GLSL_CALL + """
    discard;
}
"""

TEXT_RECT = (0.078, 0.611, 0.922, 0.809)     # text block (frame fractions), for the overlay only


class HeroPreview(PV.Preview):
    """preview.Preview (geometry program) + a blended FX program for the kind-48 leaflets."""

    def __init__(self, W, H):
        super().__init__(W, H)
        self.prog_fx = self.ctx.program(vertex_shader=PV.VERT, fragment_shader=FX_FRAG)
        self.fx_vbo = None

    def render_fx(self, verts, view, proj, time):
        if verts is None or len(verts) == 0:
            return
        ctx = self.ctx
        verts = np.ascontiguousarray(verts, np.float32)
        if self.fx_vbo is None or self.fx_vbo.size < verts.nbytes:
            if self.fx_vbo is not None:
                self.fx_vbo.release()
            self.fx_vbo = ctx.buffer(reserve=max(verts.nbytes, 1 << 16), dynamic=True)
            # unused attributes are optimised out of the FX program: pad them in the format string
            fmt, names = [], []
            for name, n in (("in_pos", 3), ("in_nrm", 3), ("in_uv", 2), ("in_mat", 1), ("in_seed", 1), ("in_p0", 1), ("in_p1", 1)):
                if name in self.prog_fx:
                    fmt.append(f"{n}f"); names.append(name)
                else:
                    fmt.append(f"{n}x4")
            self.fx_vao = ctx.vertex_array(self.prog_fx, [(self.fx_vbo, " ".join(fmt), *names)])
        self.fx_vbo.write(verts.tobytes())
        self.fbo.use()
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.depth_func = "<"
        self.fbo.depth_mask = False
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA)
        ctx.disable(moderngl.CULL_FACE)
        self.prog_fx["u_view"].write(view.T.astype(np.float32).tobytes())
        self.prog_fx["u_proj"].write(proj.T.astype(np.float32).tobytes())
        if "u_time" in self.prog_fx:
            self.prog_fx["u_time"].value = float(time)
        self.fx_vao.render(moderngl.TRIANGLES, vertices=len(verts))
        ctx.disable(moderngl.BLEND)
        self.fbo.depth_mask = True


def _fbm2(h, w, seed, octaves=5):
    r = np.random.default_rng(seed)
    acc = np.zeros((h, w), np.float32); amp = 1.0; tot = 0.0
    for o in range(octaves):
        s = 2 ** (octaves - o + 1)
        n = r.random((h // s + 2, w // s + 2)).astype(np.float32)
        n = cv2.resize(n, (w, h), interpolation=cv2.INTER_CUBIC)
        acc += amp * n; tot += amp; amp *= 0.5
    return acc / tot


def mock_background(W, H, t, cfg):
    """Linear-HDR mock of the film's backdrop: near-black sky, warm horizon, fire-lit smoke columns where the film
    has them (left column sx~0.11, Trocadero/behind the tower sx~0.55, right column + explosion plume sx~0.9),
    dark city ground with a faint warm glow. Good enough to judge a silhouette; not the real lighting."""
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    zen = np.array(cfg["atmosphere"]["sky_zenith"], np.float32) * 1.5
    hor = np.array(cfg["atmosphere"]["sky_horizon"], np.float32) * 2.0
    sky = zen[None, None] * (1 - y[..., None]) + hor[None, None] * np.clip(y[..., None] / 0.55, 0, 1)
    img = np.repeat(sky, W, axis=1).copy()
    n = _fbm2(H, W, 7)
    expl = 1.0 if t >= 9.1 else (0.15 if t < 8.6 else 0.15 + 0.85 * (t - 8.6) / 0.5)
    expl *= 1.0 - 0.8 * np.clip((t - 12.0) / 2.6, 0, 1)
    # smoke columns: bright at the base (horizon ~0.55), fading upwards; (cx, half-width, gain)
    for (cx, sx, gain) in ((0.11, 0.09, 0.30), (0.55, 0.07, 0.22), (0.90, 0.11, 0.34), (0.82, 0.08, 0.5 * expl)):
        g = np.exp(-((x - cx) / sx) ** 2) * np.exp(-np.clip(0.55 - y, 0, 1) / 0.25)
        col = np.array([1.0, 0.46, 0.17], np.float32)
        img += (g * (0.25 + 1.0 * n ** 1.5) * gain)[..., None] * col[None, None]
    # dark ground below the horizon-ish band (city at sy > 0.55), with faint warm fire glow
    ground = np.clip((y - 0.53) / 0.06, 0, 1)
    img = img * (1 - ground[..., None]) + ground[..., None] * (np.array([0.03, 0.02, 0.015], np.float32)[None, None] * (0.4 + n[..., None]))
    return img


def _geometry_pass(pv, hp, t, view, proj, cam, refs=True):
    v = hp.vertices(t)
    if refs:
        v = np.concatenate([PV._reference_geometry(), v])
    # fire key from below-right-front; dim so the hull stays a silhouette, undersides catch some warmth
    pv.render(v, view, proj, cam["pos"], time=t, key=(0.4, -0.35, -0.85), key_col=(1.0, 0.5, 0.26), key_gain=0.7, clear=False)


def render_moment(pv, hp, cfg, t, W, H, bg_img=None, refs=True, overlay=True):
    cam, view, proj, fwd, right, up = hp._cam(t)
    pv.fbo.use()
    pv.ctx.viewport = (0, 0, W, H)
    pv.ctx.clear(0.0, 0.0, 0.0, 0.0, depth=1.0)
    _geometry_pass(pv, hp, t, view, proj, cam, refs)
    pv.render_fx(hp.fx_vertices(t, cam["pos"], right, up), view, proj, t)
    layer = pv.read()                                   # premultiplied rgb, alpha
    if bg_img is None:
        bg = mock_background(W, H, t, cfg)
        hdr = bg * (1 - layer[..., 3:4]) + layer[..., :3]
        img = PV.tonemap(hdr, 1.5)
    else:
        bg = cv2.resize(bg_img, (W, H), interpolation=cv2.INTER_AREA)[..., ::-1].astype(np.float32) / 255.0
        fg = PV.tonemap(layer, 1.5).astype(np.float32) / 255.0
        img = ((bg * (1 - layer[..., 3:4]) + fg * (layer[..., 3:4] > 0.002)) * 255).astype(np.uint8)
    img = np.ascontiguousarray(img[..., ::-1])
    if overlay:
        x0, y0, x1, y1 = TEXT_RECT
        cv2.rectangle(img, (int(x0 * W), int(y0 * H)), (int(x1 * W), int(y1 * H)), (70, 70, 90), 1)
    return img


def label(img, text, y=None):
    y = img.shape[0] - 16 if y is None else y
    cv2.putText(img, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(img, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (225, 220, 205), 1, cv2.LINE_AA)
    return img


def _setup(cfg):
    aspect = cfg["output"]["width"] / cfg["output"]["height"]
    cam0 = camera_state(cfg, 0.0)
    _, _, fwd, right, up = look_matrices(cam0["pos"], cam0["yaw"], cam0["pitch"], cam0["vfov"], aspect, cam0["near"], cam0["far"])
    return HeroPass(cfg, cam0, fwd, right, up, aspect)


def render_film(out, cfg, hp, bg=None, tile=(540, 960)):
    W, H = tile
    pv = HeroPreview(W, H)
    tc, dc = hp.closest_approach()
    ts = list(np.linspace(hp.t_start + 0.12, hp.t_end - 0.05, 5))
    ts[-1] = min(ts[-1], hp.t_end - 0.05)
    ts.append(14.3)                                     # after the pass: the leaflet ribbon sinking over the city
    tiles = []
    for i, t in enumerate(ts):
        img = render_moment(pv, hp, cfg, t, W, H, bg)
        st = hp.state(t)
        n = len(hp.fx_vertices(t, hp._cam(t)[0]["pos"], hp._cam(t)[4], hp._cam(t)[5])) // 6
        txt = (f"t={t:.2f}s  frame {int(round(t * 30))}  dist {st.get('dist', 0):.0f} m  leaflets {n}" if st["visible"]
               else f"t={t:.2f}s  frame {int(round(t * 30))}  (aircraft gone)  leaflets {n}")
        label(img, txt)
        if abs(t - ts[4]) < 1e-6:
            label(img, "closest approach", H - 40)
        tiles.append(img)
    rows = [np.concatenate(tiles[i:i + 2], axis=1) for i in range(0, 6, 2)]
    sheet = np.concatenate(rows, axis=0)
    label(sheet, f"HeroPass film camera: {hp.describe()}"[:150], 24)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet)
    print("[preview] wrote", out)


def render_detail(out, cfg, hp, bg=None, W=1080, H=1920):
    pv = HeroPreview(W, H)
    t = hp.t_end - 0.55                                  # closest approach is at the exit; this frame is fully in frame
    img = render_moment(pv, hp, cfg, t, W, H, bg, overlay=False)
    hw = hp.hatch_world(t)
    cam, view, proj, fwd, right, up = hp._cam(t)
    sx, sy, _ = hp.project(t, hw[None])
    cx, cy = int(sx[0] * W), int(sy[0] * H)
    size = 300
    x0 = int(np.clip(cx - size // 2, 0, W - size)); y0 = int(np.clip(cy - size // 2, 0, H - size))
    crop = cv2.resize(img[y0:y0 + size, x0:x0 + size], (size * 2, size * 2), interpolation=cv2.INTER_NEAREST)
    cv2.rectangle(img, (x0, y0), (x0 + size, y0 + size), (90, 200, 240), 2)
    panel = np.zeros((H, size * 2 + 40, 3), np.uint8)
    panel[40:40 + size * 2, 20:20 + size * 2] = crop
    label(panel, "2x crop: open bay + leaflet stream", 30)
    # second crop lower on the ribbon
    P, alpha, tumble, alive = hp.leaflet_positions(t)
    if len(P):
        sx2, sy2, _ = hp.project(t, P)
        ok = (sx2 > 0.05) & (sx2 < 0.95) & (sy2 > 0.05) & (sy2 < 0.95)
        if ok.any():
            mx, my = float(np.median(sx2[ok])), float(np.median(sy2[ok]))
            x1 = int(np.clip(mx * W - size // 2, 0, W - size)); y1 = int(np.clip(my * H - size // 2, 0, H - size))
            crop2 = cv2.resize(img[y1:y1 + size, x1:x1 + size], (size * 2, size * 2), interpolation=cv2.INTER_NEAREST)
            cv2.rectangle(img, (x1, y1), (x1 + size, y1 + size), (90, 240, 160), 2)
            panel[size * 2 + 120:size * 2 + 120 + size * 2, 20:20 + size * 2] = crop2
            label(panel, "2x crop: leaflet ribbon (median of the cloud)", size * 2 + 110)
    label(img, f"closest approach with the airframe fully in frame: t={t:.2f}s (frame {int(round(t * 30))}), "
               f"dist {hp.state(t)['dist']:.0f} m, full res")
    sheet = np.concatenate([img, panel], axis=1)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet)
    print("[preview] wrote", out)


def render_motion(out, cfg, hp, bg=None, W=1080, H=1920):
    pv = HeroPreview(W, H)
    t0 = hp.t_end - 0.9
    tiles = []
    for k in range(3):
        t = t0 + k / 30.0
        img = render_moment(pv, hp, cfg, t, W, H, bg, overlay=False)
        b = hp.screen_bbox(t)
        cx = int(0.5 * (b[0] + b[2]) * W); cy = int(0.5 * (b[1] + b[3]) * H)
        w, h = 760, 620
        x0 = int(np.clip(cx - w // 2, 0, W - w)); y0 = int(np.clip(cy - h // 2 + 120, 0, H - h))
        crop = np.ascontiguousarray(img[y0:y0 + h, x0:x0 + w])
        label(crop, f"frame {int(round(t * 30))}  t={t:.3f}s")
        tiles.append(crop)
    sheet = np.concatenate(tiles, axis=1)
    label(sheet, "3 consecutive frames: prop discs turn 0.5 turn/frame, leaflets stream back from the bay", 24)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet)
    print("[preview] wrote", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--film", action="store_true")
    ap.add_argument("--detail", action="store_true")
    ap.add_argument("--motion", action="store_true")
    ap.add_argument("--bg", default=None, help="real rendered frame (png) to composite over instead of the mock backdrop")
    ap.add_argument("--outdir", default=None)
    args = ap.parse_args()
    cfg = load_config()
    hp = _setup(cfg)
    print(hp.describe())
    bg = cv2.imread(args.bg) if args.bg else None
    outdir = Path(args.outdir) if args.outdir else PREVIEWS
    everything = not (args.film or args.detail or args.motion)
    if args.film or everything:
        render_film(outdir / "hero_pass_film.png", cfg, hp, bg)
    if args.detail or everything:
        render_detail(outdir / "hero_pass_detail.png", cfg, hp, bg)
    if args.motion or everything:
        render_motion(outdir / "hero_pass_motion.png", cfg, hp, bg)


if __name__ == "__main__":
    main()
