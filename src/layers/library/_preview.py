"""Isolated preview harness of the C7 library layers (own EGL context; the project renderer is untouched).

Draws just one layer's FX over a plain backdrop (sky gradient, a dark ground band and a far skyline of boxes) with the
real spliced hooks (`shader_hooks.fx_code()`, so the fx.glsl of every plugin is compile-checked), the premultiplied
"over" FX blend of the engine, and a film-like camera (540x960 art pixels, 30 degree vfov). Output: a contact sheet of
a few times plus, per layer, the loop-seam report |f(15) - f(0)|.

    python -m src.layers.library.<name>.preview [--t 2 6 10] [--out sheet.png] [--scale 1]
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
from types import SimpleNamespace

import cv2
import moderngl
import numpy as np

W, H = 540, 960
VERT = """
#version 430
layout(location=0) in vec3 in_pos; layout(location=1) in vec3 in_nrm; layout(location=2) in vec2 in_uv;
layout(location=3) in float in_mat; layout(location=4) in float in_seed; layout(location=5) in float in_p0; layout(location=6) in float in_p1;
uniform mat4 u_view, u_proj;
out vec2 v_uv; flat out float v_mat; flat out float v_seed; flat out float v_p0; flat out float v_p1;
void main(){ gl_Position = u_proj * (u_view * vec4(in_pos, 1.0)); v_uv = in_uv; v_mat = in_mat; v_seed = in_seed; v_p0 = in_p0; v_p1 = in_p1; }
"""
FRAG = """
#version 430
in vec2 v_uv; flat in float v_mat; flat in float v_seed; flat in float v_p0; flat in float v_p1;
layout(location=0) out vec4 o_color;
uniform float u_time;
%s
void main(){
    int kind = int(v_mat + 0.5);
    vec4 lc; int lr = lib_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, lc);
    if (lr != 1) discard;
    o_color = lc;
}
"""


def fake_fc(cfg, cam_pos=(0.0, -300.0, 14.0), pitch_deg=-1.5, vfov_deg=30.0):
    """A FrameContext stand-in with the film-like camera (looking along +y)."""
    from src.core.common import look_matrices
    pitch = math.radians(pitch_deg)
    cfg = {"seed": 1891, "output": {"width": 1080, "height": 1920, "pixel_scale": 2}, **cfg}
    view, proj, fwd, right, up = look_matrices(np.array(cam_pos, np.float64), math.pi / 2, pitch, math.radians(vfov_deg),
                                               W / H, 0.5, 20000.0)
    fc = SimpleNamespace(cfg=cfg, cam0={"pos": np.array(cam_pos, np.float64), "yaw": math.pi / 2, "vfov": math.radians(vfov_deg)},
                         fwd0=fwd, right0=right, up0=up)
    fc.view, fc.proj = view, proj
    return fc


def backdrop(kind="dawn"):
    y = np.linspace(0, 1, H)[:, None, None]
    if kind == "night":
        top, hor, ground = np.array([0.012, 0.014, 0.03]), np.array([0.05, 0.05, 0.075]), np.array([0.012, 0.012, 0.016])
    else:
        top, hor, ground = np.array([0.30, 0.32, 0.36]), np.array([0.62, 0.60, 0.58]), np.array([0.08, 0.08, 0.09])
    sky = top + (hor - top) * np.clip(y / 0.55, 0, 1) ** 1.2
    img = np.repeat(sky, W, axis=1).astype(np.float32)
    rs = np.random.default_rng(3)
    for i in range(34):                                   # far skyline: dark boxes sitting on the horizon band
        x0 = int(rs.random() * W); w = int(8 + rs.random() * 30); h = int(20 + rs.random() * 90 * (0.4 + (i % 5) / 4))
        img[max(0, 600 - h):600, x0:x0 + w] = ground * 1.6 + 0.01
    img[600:] = ground + (hor - ground)[None, None, :] * 0.12 * np.linspace(1, 0, H - 600)[:, None, None]
    return img


class Harness:
    def __init__(self):
        from src.layers.shader_hooks import fx_code
        self.ctx = ctx = moderngl.create_context(standalone=True, backend="egl", require=430)
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG % fx_code())
        self.tex = ctx.texture((W, H), 4, dtype="f4")
        self.fbo = ctx.framebuffer(color_attachments=[self.tex])
        self.vbo = ctx.buffer(reserve=1 << 20, dynamic=True)
        self.vao = ctx.vertex_array(self.prog, [(self.vbo, "3f 12x 2f 1f 1f 1f 1f", "in_pos", "in_uv", "in_mat", "in_seed", "in_p0", "in_p1")])

    def render(self, fc, verts, t, bg):
        ctx = self.ctx
        self.fbo.use(); ctx.viewport = (0, 0, W, H); ctx.clear(0, 0, 0, 0)
        ctx.disable(moderngl.DEPTH_TEST); ctx.enable(moderngl.BLEND)
        ctx.blend_func = (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA)
        verts = np.ascontiguousarray(verts, np.float32)
        if len(verts):
            if verts.nbytes > self.vbo.size:
                self.vbo.orphan(verts.nbytes * 2)
            self.vbo.write(verts.tobytes())
            self.prog["u_view"].write(fc.view.T.astype(np.float32).tobytes()); self.prog["u_proj"].write(fc.proj.T.astype(np.float32).tobytes())
            self.prog["u_time"].value = float(t)
            self.vao.render(moderngl.TRIANGLES, vertices=len(verts))
        fx = np.frombuffer(self.tex.read(), np.float32).reshape(H, W, 4)[::-1]
        out = fx[..., :3] + bg * (1.0 - fx[..., 3:4])
        return out


def to_u8(rgb):
    x = np.clip(rgb, 0, None)
    x = x / (1.0 + x)                                     # a soft Reinhard, enough to judge tone
    return (np.clip(x, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)


def run(name, block, layer_cls, times, out, scale=1, bg="dawn", crop=None, label_fn=None):
    from src.layers import FrameView
    fc = fake_fc({name: block})
    L = layer_cls(fc)
    v = FrameView(pos=fc.cam0["pos"], fwd=fc.fwd0, right=fc.right0, up=fc.up0)
    h = Harness()
    base = backdrop(bg)
    tiles = []
    for t in times:
        verts = L.fx(t, v)[name]
        img = to_u8(h.render(fc, verts, t, base))
        if crop:
            x0, y0, x1, y1 = crop; img = img[y0:y1, x0:x1]
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        cv2.putText(img, f"t={t:.2f}s  verts={len(verts)}", (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(img)
    sheet = np.concatenate(tiles, axis=1)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    a, b = L.fx(15.0, v)[name], L.fx(0.0, v)[name]
    seam = (float(np.abs(a - b).max()) if a.size else 0.0) if a.shape == b.shape else float("nan")
    print(f"[{name}] wrote {out}  seam max|f(15)-f(0)| = {seam:.2e}")
    return seam


def cli(name, block, layer_cls, times, bg="dawn", crop=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--t", type=float, nargs="*", default=times)
    ap.add_argument("--out", default=None)
    ap.add_argument("--scale", type=int, default=1)
    a = ap.parse_args()
    out = a.out
    if out is None:
        try:
            from src.core.scene import paths
            out = paths().previews / f"{name}_sheet.png"
        except Exception:
            out = Path("previews") / f"{name}_sheet.png"
    run(name, block, layer_cls, a.t, out, a.scale, bg, crop)
