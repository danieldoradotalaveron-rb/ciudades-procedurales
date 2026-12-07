"""Standalone preview of the dieselpunk layer (own EGL context, does not touch
the project renderer).

    python -m src.dieselpunk.preview            # both images
    python -m src.dieselpunk.preview --sheet    # previews/dieselpunk_sheet.png (+ _px.png at 270x480 art scale)
    python -m src.dieselpunk.preview --flights  # previews/dieselpunk_flights.png (+ _px.png), film camera at t=7 s
    python -m src.dieselpunk.preview --flights --t 11.5 --out /tmp/x.png

The fragment shader is the real snippet file (shader_snippets.glsl) wrapped in a
minimal flat-lit main, so the snippets are compile-checked here.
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
from . import geom as G
from .aircraft import template, SPANS
from .banners import banner, pole_banner
from .flights import FlightSystem
from .insignia import insignia_texture
from .materials import EAST, WEST

HERE = Path(__file__).resolve().parent
PREVIEWS = paths().previews                       # scenes/<slug>/previews ($SCENE)

VERT = """
#version 430
layout(location=0) in vec3 in_pos;
layout(location=1) in vec3 in_nrm;
layout(location=2) in vec2 in_uv;
layout(location=3) in float in_mat;
layout(location=4) in float in_seed;
layout(location=5) in float in_p0;
layout(location=6) in float in_p1;
uniform mat4 u_view, u_proj;
out vec3 v_pos; out vec3 v_nrm; out vec2 v_uv;
flat out float v_mat; flat out float v_seed; flat out float v_p0; flat out float v_p1;
out float v_depth;
void main(){
    vec4 vp = u_view * vec4(in_pos, 1.0);
    gl_Position = u_proj * vp;
    v_pos = in_pos; v_nrm = in_nrm; v_uv = in_uv; v_mat = in_mat; v_seed = in_seed; v_p0 = in_p0; v_p1 = in_p1;
    v_depth = -vp.z;
}
"""

FRAG_HEAD = """
#version 430
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv;
flat in float v_mat; flat in float v_seed; flat in float v_p0; flat in float v_p1;
in float v_depth;
layout(location=0) out vec4 o_color;
uniform float u_time;
uniform vec3 u_cam;
uniform vec3 u_key;        // key light direction (towards the light)
uniform vec3 u_keyCol;
uniform float u_fog;       // simple distance fog for the film mock
float hash11(float p){ p = fract(p*0.1031); p *= p+33.33; p *= p+p; return fract(p); }
float hash21(vec2 p){ vec3 p3 = fract(vec3(p.xyx)*0.1031); p3 += dot(p3,p3.yzx+33.33); return fract((p3.x+p3.y)*p3.z); }
float vnoise(vec2 p){
    vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
    return mix(mix(hash21(i),hash21(i+vec2(1,0)),f.x), mix(hash21(i+vec2(0,1)),hash21(i+vec2(1,1)),f.x), f.y);
}
float fbm(vec2 p){ float a=0.5, s=0.0; for(int i=0;i<4;i++){ s+=a*vnoise(p); p=p*2.03+vec2(1.7,9.2); a*=0.5;} return s; }
"""

FRAG_MAIN = """
void main(){
    int mat = int(v_mat + 0.5);
    vec3 N = normalize(v_nrm);
    if (!gl_FrontFacing) N = -N;
    vec3 albedo = vec3(0.1), emis = vec3(0.0);
    float rough = 0.8, thin = 0.0, wet = 0.0;
    if ((mat >= 40 && mat <= 49) || mat == 61) {
        if (dp_material(mat, v_pos, N, v_uv, v_seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
    } else if (mat == 8) { albedo = vec3(0.07,0.05,0.04); }
    else if (mat == 1) { albedo = vec3(0.012,0.012,0.014); }
    else { albedo = vec3(0.2); }
    vec3 V = normalize(u_cam - v_pos);
    vec3 L = normalize(u_key);
    float d1 = max(dot(N, L), 0.0);
    // warm fire key from below / front, cold sky fill from above, faint rim
    vec3 fill = vec3(0.22, 0.27, 0.40) * (0.45 + 0.55 * clamp(N.z, -1.0, 1.0) * 0.5 + 0.5) * 0.35;
    float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0) * 0.15;
    vec3 col = albedo * (u_keyCol * d1 + fill + vec3(0.03)) + albedo * rim + emis;
    float fog = exp(-v_depth * u_fog);
    col = mix(vec3(0.02, 0.018, 0.022), col, fog);
    o_color = vec4(col, 1.0);
}
"""


def _snippets():
    return (HERE / "shader_snippets.glsl").read_text()


def tonemap(hdr, exposure=1.0):
    x = np.clip(hdr[..., :3] * exposure, 0, None)
    y = x / (1.0 + x) * 1.25
    y = np.clip(y, 0, 1) ** (1 / 2.2)
    return (y * 255).astype(np.uint8)


class Preview:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.ctx = moderngl.create_context(standalone=True, backend="egl", require=430)
        ctx = self.ctx
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG_HEAD + _snippets() + FRAG_MAIN)
        self.tex = ctx.texture((W, H), 4, dtype="f4")
        self.depth = ctx.depth_renderbuffer((W, H))
        self.fbo = ctx.framebuffer(color_attachments=[self.tex], depth_attachment=self.depth)
        self.ins = {}
        for f, name in ((EAST, "t_insignia_east"), (WEST, "t_insignia_west")):
            img = insignia_texture(f, 256)[::-1].copy()          # GL: row 0 = bottom -> uv.y up = emblem up
            t = ctx.texture((256, 256), 4, img.tobytes())
            t.build_mipmaps()
            t.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
            t.repeat_x = t.repeat_y = False
            self.ins[name] = t
        self.vbo = None

    def set(self, name, value=None, data=None):
        if name not in self.prog:
            return
        if data is not None:
            self.prog[name].write(data)
        else:
            self.prog[name].value = value

    def render(self, verts, view, proj, cam, time=0.0, key=(0.3, -0.6, -0.75), key_col=(1.0, 0.6, 0.35), key_gain=1.5,
               fog=0.0, viewport=None, clear=True, cull=False):
        ctx = self.ctx
        verts = np.ascontiguousarray(verts, np.float32)
        if self.vbo is None or self.vbo.size < verts.nbytes:
            if self.vbo is not None:
                self.vbo.release()
            self.vbo = ctx.buffer(reserve=max(verts.nbytes, 1 << 16), dynamic=True)
            self.vao = ctx.vertex_array(self.prog, [(self.vbo, "3f 3f 2f 1f 1f 1f 1f", "in_pos", "in_nrm", "in_uv", "in_mat", "in_seed", "in_p0", "in_p1")])
        self.vbo.write(verts.tobytes())
        self.fbo.use()
        ctx.viewport = viewport or (0, 0, self.W, self.H)
        if clear:
            ctx.clear(0.02, 0.018, 0.022, 1.0, depth=1.0)
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.BLEND)
        if cull:
            ctx.enable(moderngl.CULL_FACE); ctx.cull_face = "back"
        else:
            ctx.disable(moderngl.CULL_FACE)
        self.ins["t_insignia_east"].use(5); self.ins["t_insignia_west"].use(6)
        self.set("t_insignia_east", 5); self.set("t_insignia_west", 6)
        self.set("u_view", data=view.T.astype(np.float32).tobytes())
        self.set("u_proj", data=proj.T.astype(np.float32).tobytes())
        self.set("u_time", float(time))
        self.set("u_cam", tuple(float(x) for x in cam))
        self.set("u_key", tuple(float(x) for x in key))
        self.set("u_keyCol", tuple(float(x) * key_gain for x in key_col))
        self.set("u_fog", float(fog))
        self.vao.render(moderngl.TRIANGLES, vertices=len(verts))

    def read(self):
        arr = np.frombuffer(self.tex.read(), np.float32).reshape(self.H, self.W, 4)[::-1]
        return arr.astype(np.float32)


def _look_at(eye, target, vfov, aspect, near=0.5, far=5000.0):
    eye = np.asarray(eye, np.float64); target = np.asarray(target, np.float64)
    d = target - eye
    yaw = math.atan2(d[1], d[0]); pitch = math.atan2(d[2], math.hypot(d[0], d[1]))
    view, proj, fwd, right, up = look_matrices(eye, yaw, pitch, vfov, aspect, near, far)
    return view, proj


# ------------------------------------------------------------------ sheet
def render_sheet(out_path: Path, W=1080, H=1920):
    cols, rows = 2, 4
    tw, th = W // cols, H // rows
    pv = Preview(W, H)
    pv.ctx.clear(0.02, 0.018, 0.022, 1.0, depth=1.0)
    subjects = [
        ("EAST heavy bomber  35 m", "east_bomber", EAST),
        ("WEST gull-wing dive bomber / jet  16 m", "west_gull", WEST),
        ("WEST flying wing  20 m", "west_flying_wing", WEST),
        ("EAST fighter  11 m", "east_fighter", EAST),
        ("WEST surveillance airship  90 m", "airship", WEST),
        ("underside view: bomber + gull (as the film camera sees them)", None, None),
        ("banners 2x8 m: EAST, WEST, torn", "banners", None),
        ("insignia  256 / 64 / 10 / 7 px", "insignia", None),
    ]
    labels = []
    for i, (label, kind, faction) in enumerate(subjects):
        cx, cy = i % cols, i // cols
        vp = (cx * tw, H - (cy + 1) * th, tw, th)
        aspect = tw / th
        vfov = math.radians(32)
        if kind in SPANS:
            v = template(kind, faction, 0.3).copy()
            # spin the props a bit so blades show
            pm = v[:, 8] == 61
            v[pm, 10] = (0.13 + v[pm, 9]) % 1.0
            span = SPANS[kind]
            ext = max(span, v[:, 0].max() - v[:, 0].min())
            dist = ext * 0.62 / math.tan(vfov / 2) * (0.78 if kind != "airship" else 1.0)
            # 3/4 front-high view, nose pointing screen-left-ish
            az = math.radians(-125.0 if kind != "airship" else -118.0)
            el = math.radians(22.0 if kind != "airship" else 12.0)
            eye = np.array([math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el)]) * dist
            centre = 0.5 * (v[:, :3].max(axis=0) + v[:, :3].min(axis=0))
            view, proj = _look_at(eye + centre, centre, vfov, aspect)
            pv.render(v, view, proj, eye + centre, time=1.3, key=(0.6, 0.3, -0.75), key_col=(1.0, 0.62, 0.38), key_gain=1.7,
                      viewport=vp, clear=False)
        elif kind is None:
            # underside: camera below and in front, as the film camera (which is ~100 m lower) sees them
            b = G.transform(template("east_bomber", EAST, 0.3), (0, 0, 0), G.rot_matrix(0.0, 0.0, 0.0))
            g = G.transform(template("west_gull", WEST, 0.3), (12, -34, -2), G.rot_matrix(math.radians(20), 0.0, 0.12))
            v = np.concatenate([b, g])
            centre = np.array([4.0, -14.0, -1.0])
            eye = centre + np.array([-30.0, -62.0, -36.0])
            view, proj = _look_at(eye, centre, vfov, aspect)
            pv.render(v, view, proj, eye, time=1.3, key=(0.2, -0.3, -0.93), key_col=(1.0, 0.55, 0.3), key_gain=1.9, viewport=vp, clear=False)
        elif kind == "banners":
            parts = [banner((-3.4, 0, 8.5), (0, -1), EAST, 8.0, 2.0, False, 0.11),
                     banner((0.0, 0, 8.5), (0, -1), WEST, 8.0, 2.0, False, 0.52),
                     banner((3.4, 0, 8.5), (0, -1), EAST, 5.5, 2.0, True, 0.77),
                     pole_banner((7.5, 0.0, 0.0), (0, -1), WEST, 8.0, 2.0, False, 0.31)]
            v = G.cat(parts)
            centre = np.array([2.0, 0.0, 5.0])
            eye = centre + np.array([2.0, -24.0, 1.5])
            view, proj = _look_at(eye, centre, vfov, aspect)
            pv.render(v, view, proj, eye, time=0.4, key=(0.4, -0.8, -0.3), key_col=(1.0, 0.6, 0.35), key_gain=1.4, viewport=vp, clear=False)
        labels.append((label, vp))
    img = tonemap(pv.read(), 1.0)
    img = np.ascontiguousarray(img[..., ::-1])    # BGR for cv2
    # insignia tile: blit the raw textures
    _, vp = labels[7]
    x0, y0 = vp[0], H - vp[1] - vp[3]
    bg = np.full((th, tw, 3), (70, 62, 55), np.uint8)
    for j, f in enumerate((EAST, WEST)):
        t = cv2.resize(insignia_texture(f, 256), (160, 160), interpolation=cv2.INTER_AREA); t64 = insignia_texture(f, 64)
        yy = 40 + j * 200
        for k, (im, s) in enumerate(((t, 1), (t64, 1), (cv2.resize(t64, (10, 10), interpolation=cv2.INTER_AREA), 8),
                                     (cv2.resize(t64, (7, 7), interpolation=cv2.INTER_AREA), 8))):
            im = cv2.resize(im, (im.shape[1] * s, im.shape[0] * s), interpolation=cv2.INTER_NEAREST) if s > 1 else im
            a = im[..., 3:4] / 255.0
            hh, ww = im.shape[:2]
            xx = 30 + [0, 200, 300, 410][k]
            yy2 = yy if k == 0 else yy + 80 - hh // 2
            bg[yy2:yy2 + hh, xx:xx + ww] = (bg[yy2:yy2 + hh, xx:xx + ww] * (1 - a) + im[..., :3][..., ::-1] * a).astype(np.uint8)
    img[y0:y0 + th, x0:x0 + tw] = bg
    for label, vp in labels:
        x0, y0 = vp[0], H - vp[1] - vp[3]
        cv2.rectangle(img, (x0, y0), (x0 + tw - 1, y0 + th - 1), (40, 40, 44), 1)
        cv2.putText(img, label, (x0 + 10, y0 + th - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (200, 195, 185), 1, cv2.LINE_AA)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), img)
    # art-scale check: the film is 270x480 art pixels upscaled x4
    small = cv2.resize(img, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    px = cv2.resize(small, (W, H), interpolation=cv2.INTER_NEAREST)
    cv2.imwrite(str(out_path.with_name(out_path.stem + "_px.png")), px)
    print("[preview] wrote", out_path)


# ---------------------------------------------------------------- flights
def _reference_geometry():
    """Tower proxy (4 edges + 3 platforms) and a ground plane, for composition only."""
    parts = []
    base = 62.0
    for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        parts.append(G.beam((sx * base, sy * base, 0.0), (sx * 8.0, sy * 8.0, 300.0), 1.6, 8, 0.0))
        parts.append(G.beam((sx * 8.0, sy * 8.0, 300.0), (0, 0, 324.0), 1.2, 8, 0.0))
    for z, hw in ((57.0, 70.0), (115.0, 45.0), (276.0, 14.0)):
        for sx, sy in ((1, 1), (1, -1), (-1, -1), (-1, 1)):
            nx, ny = (sy, -sx)
            parts.append(G.beam((sx * hw, sy * hw, z), (nx * hw, ny * hw, z), 1.5, 8, 0.0))
    g = 6000.0
    parts.append(G.quad((-g, -g, 4.0), (g, -g, 4.0), (g, g, 4.0), (-g, g, 4.0), 1, 0.0))
    return G.cat(parts)


def render_flights(out_path: Path, t=7.0, refs=True, W=1080, H=1920, cfg=None):
    cfg = cfg or load_config()
    aspect = cfg["output"]["width"] / cfg["output"]["height"]
    cam0 = camera_state(cfg, 0.0)
    _, _, fwd, right, up = look_matrices(cam0["pos"], cam0["yaw"], cam0["pitch"], cam0["vfov"], aspect, cam0["near"], cam0["far"])
    fs = FlightSystem(cfg, cam0, fwd, right, up, aspect)
    cam = camera_state(cfg, t / 15.0)
    view, proj, fwd_t, _, _ = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], aspect, cam["near"], cam["far"])
    v = fs.vertices(t)
    if refs:
        v = np.concatenate([_reference_geometry(), v])
    pv = Preview(W, H)
    # key from below-left: fire light on the undersides, mild distance fog
    pv.render(v, view, proj, cam["pos"], time=t, key=(0.35, -0.45, -0.82), key_col=(1.0, 0.5, 0.28), key_gain=1.6, fog=0.00025)
    img = tonemap(pv.read(), 1.2)
    img = np.ascontiguousarray(img[..., ::-1])
    cv2.putText(img, f"FlightSystem geometry, film camera t={t:.1f}s" + ("  (tower proxy for reference)" if refs else ""),
                (20, H - 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (170, 165, 155), 1, cv2.LINE_AA)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), img)
    small = cv2.resize(img, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    px = cv2.resize(small, (W, H), interpolation=cv2.INTER_NEAREST)
    cv2.imwrite(str(out_path.with_name(out_path.stem + "_px.png")), px)
    print("[preview] wrote", out_path)
    print(fs.describe(t))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--flights", action="store_true")
    ap.add_argument("--t", type=float, default=7.0)
    ap.add_argument("--no-refs", action="store_true")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    both = not (args.sheet or args.flights)
    if args.sheet or both:
        render_sheet(Path(args.out) if (args.out and args.sheet) else PREVIEWS / "dieselpunk_sheet.png")
    if args.flights or both:
        render_flights(Path(args.out) if (args.out and args.flights) else PREVIEWS / "dieselpunk_flights.png", t=args.t, refs=not args.no_refs)


if __name__ == "__main__":
    main()
