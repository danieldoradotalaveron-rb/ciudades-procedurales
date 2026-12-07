"""Standalone preview of the press layer (own moderngl EGL context; the project renderer
is not imported, no scene file is touched).

    python -m src.press.preview                 # both images
    python -m src.press.preview --sheet         # previews/press_sheet.png  (close-ups: statue, barricade, truck, gas, crowd)
    python -m src.press.preview --film          # previews/press_film.png   (film camera, t = 7.8 s, 270x480 art grid x4)
                                                #   + previews/press_film_debug.png (statue circled, anchors marked)
    python -m src.press.preview --film --t 4.6 --out /tmp/x.png

Geometry is lit by a minimal Lambert shader whose material branches are the real
`shader_snippets.glsl` PART 1 (so the snippets are compile-checked), effects are drawn with
the project's billboard.frag with PART 2 spliced in exactly as INTEGRATION.md describes.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import cv2
import moderngl
import numpy as np

from src.architecture.city import STRIDE, MATERIALS, box
from src.core.common import ROOT, camera_state, load_config, look_matrices, terrain_height
from src.core.scene import paths
from src.architecture.city import load_features
from src.press.geom import EMPTY, cat, billboards
from src.press.placements import build_press_layer, project, statue_height
from src.press.textures import load_graffiti_atlas, load_vest

HERE = Path(__file__).resolve().parent
PREVIEWS = paths().previews                       # scenes/<slug>/previews ($SCENE)
SNIPPETS = (HERE / "shader_snippets.glsl").read_text()


def _part(src, begin, end):
    a = src.index(begin) + len(begin); b = src.index(end)
    return src[a:b]


PART_G = _part(SNIPPETS, ">>> PRESS_GBUFFER_BEGIN", "// <<< PRESS_GBUFFER_END")
PART_FX = _part(SNIPPETS, ">>> PRESS_FX_BEGIN", "// <<< PRESS_FX_END")

VERT = (ROOT / "src" / "shaders" / "gbuffer.vert").read_text()

FRAG_HEAD = """
#version 430
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv;
flat in float v_mat; flat in float v_seed; flat in float v_p0; flat in float v_p1;
in float v_depth;
layout(location=0) out vec4 o_color;
uniform float u_time;
uniform vec3 u_cam;
uniform vec3 u_key;        // direction towards the key light
uniform vec3 u_keyCol;
uniform vec3 u_ambient;
uniform float u_fog;
uniform vec3 u_fogCol;
uniform int u_nLights;
uniform vec4 u_lightPos[8];
uniform vec4 u_lightCol[8];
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
    float rough = 0.8, thin = 0.0, wet = 0.0, ao = 1.0;
    float seed = v_seed, u = v_uv.x, v = v_uv.y;
    if (mat >= 50 && mat <= 60) {
        if (!pressMaterial(mat, v_uv, N, v_pos, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet, ao)) discard;
    } else if (mat == 9 || mat == 22) {
        float tw; if (!pressSilhouette(u - 0.3, v, v_p0, tw)) discard;
        albedo = mat == 9 ? mix(vec3(0.045,0.045,0.055), vec3(0.16,0.12,0.10), hash11(seed*5.0)) : vec3(0.04,0.045,0.062);
    } else if (mat == 10) {
        if (v >= 0.56) discard;
        float x = (u - 0.175) / 0.175, y = v / 0.55;
        float fl = sin(u_time*(9.0+6.0*seed) + seed*80.0);
        float shape = 1.0 - length(vec2(x*1.2, (y-0.4)*1.6 - 0.1*fl));
        if (shape < 0.0) discard;
        albedo = vec3(0.05);
        emis = mix(vec3(2.2,0.7,0.15), vec3(3.2,1.8,0.7), shape) * (0.85 + 0.15*fl) * 2.2;
    } else if (mat == 1) { albedo = vec3(0.075,0.075,0.08) * (0.8+0.3*fbm(v_pos.xy*0.02)); }
    else if (mat == 2) { albedo = vec3(0.045,0.05,0.058); }
    else if (mat == 13) { albedo = vec3(0.12,0.10,0.08); }
    else if (mat == 15) { albedo = vec3(0.12,0.12,0.14);
        float ph = fract(u_time*1.6 + seed*3.0); float str = (ph < 0.06 || (ph > 0.12 && ph < 0.18)) ? 1.0 : 0.0;
        if (v_p0 > 0.5) emis = vec3(0.25,0.45,2.2) * str * 3.2; }
    else if (mat == 19) { albedo = vec3(0.05); }
    // ---- minimal lighting: key (fire side) + sky ambient + up to 8 point lights + specular hint
    vec3 V = normalize(u_cam - v_pos);
    vec3 L = normalize(u_key);
    float lam = max(dot(N, L), 0.0);
    vec3 col = albedo * (u_ambient * (0.6 + 0.4*max(N.z, 0.0)) + u_keyCol * lam) * ao;
    for (int i = 0; i < u_nLights; i++) {
        vec3 d = u_lightPos[i].xyz - v_pos; float dist = length(d); d /= dist;
        float att = 1.0 / (1.0 + dist*dist*0.08) * smoothstep(u_lightPos[i].w*2.5, 0.0, dist);
        float nl = max(dot(N, d), 0.0);
        vec3 H = normalize(d + V);
        float spec = pow(max(dot(N, H), 0.0), mix(60.0, 6.0, rough)) * (1.0 - rough) * (0.4 + 0.6*wet);
        col += (albedo * nl + spec) * u_lightCol[i].rgb * att;
    }
    col += emis;
    float f = 1.0 - exp(-u_fog * v_depth);
    col = mix(col, u_fogCol, f);
    o_color = vec4(col, 1.0);
}
"""


def _billboard_frag():
    """The project's billboard.frag with PART 2 and its hook spliced in (what INTEGRATION.md asks for)."""
    src = (ROOT / "src" / "shaders" / "billboard.frag").read_text()
    src = src.replace("void main(){", PART_FX + "\nvoid main(){", 1)
    hook = "int kind = int(v_mat + 0.5);"
    src = src.replace(hook, hook + "\n    vec4 pc;\n    if (pressFX(kind, v_uv, v_seed, v_p0, v_p1, u_time, pc)) { if (pc.a < 0.01) discard; o_color = pc; return; }", 1)
    return src


def tonemap(hdr, exposure=1.0):
    x = np.clip(hdr[..., :3] * exposure, 0, None)
    a, b, c, d, e, f = 0.22, 0.30, 0.10, 0.20, 0.01, 0.30
    def H(v):
        return ((v * (a * v + c * b) + d * e) / (v * (a * v + b) + d * f)) - e / f
    y = H(x * 1.6) / H(np.array(6.0))
    return (np.clip(y, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)


class Preview:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.ctx = ctx = moderngl.create_context(standalone=True, backend="egl", require=430)
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG_HEAD + PART_G + FRAG_MAIN)
        self.prog_fx = ctx.program(vertex_shader=VERT, fragment_shader=_billboard_frag())
        self.tex = ctx.texture((W, H), 4, dtype="f4")
        self.depth = ctx.depth_texture((W, H))
        self.fbo = ctx.framebuffer(color_attachments=[self.tex], depth_attachment=self.depth)
        vest = load_vest(); atlas = load_graffiti_atlas()
        self.t_vest = ctx.texture((vest.shape[1], vest.shape[0]), 4, np.ascontiguousarray(np.flipud(vest)).tobytes())
        self.t_graf = ctx.texture((atlas.shape[1], atlas.shape[0]), 4, np.ascontiguousarray(np.flipud(atlas)).tobytes())
        for t in (self.t_vest, self.t_graf):
            t.filter = (moderngl.LINEAR, moderngl.LINEAR)
            t.repeat_x = t.repeat_y = False
        self.t_vest.use(5); self.t_graf.use(6)
        self.prog["t_vest"].value = 5; self.prog["t_graffiti"].value = 6

    def _vao(self, prog, verts):
        vbo = self.ctx.buffer(np.ascontiguousarray(verts, np.float32).tobytes())
        names = ["in_pos", "in_nrm", "in_uv", "in_mat", "in_seed", "in_p0", "in_p1"]
        sizes = [3, 3, 2, 1, 1, 1, 1]
        fmt, used = [], []
        for n, k in zip(names, sizes):
            if n in prog:
                fmt.append(f"{k}f"); used.append(n)
            else:
                fmt.append(f"{k}x4")
        return self.ctx.vertex_array(prog, [(vbo, " ".join(fmt), *used)]), vbo

    def render(self, geom, fx, view, proj, cam_pos, t, key=(-0.6, 0.5, 0.6), key_col=(0.9, 0.5, 0.25), ambient=(0.10, 0.11, 0.15),
               fog=0.0, fog_col=(0.05, 0.045, 0.05), lights=None, cull=True, exposure=1.0):
        ctx = self.ctx
        self.fbo.use()
        ctx.viewport = (0, 0, self.W, self.H)
        ctx.clear(0.012, 0.012, 0.018, 1.0, depth=1.0)
        ctx.enable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND)
        if cull:
            ctx.enable(moderngl.CULL_FACE); ctx.cull_face = "back"
        else:
            ctx.disable(moderngl.CULL_FACE)
        p = self.prog
        p["u_view"].write(view.T.astype(np.float32).tobytes()); p["u_proj"].write(proj.T.astype(np.float32).tobytes())
        p["u_time"].value = float(t); p["u_cam"].value = tuple(float(x) for x in cam_pos)
        p["u_key"].value = tuple(key); p["u_keyCol"].value = tuple(key_col); p["u_ambient"].value = tuple(ambient)
        p["u_fog"].value = float(fog); p["u_fogCol"].value = tuple(fog_col)
        lp, lc = lights if lights is not None else (np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32))
        n = min(len(lp), 8)
        p["u_nLights"].value = n
        if n:
            pad = np.zeros((8, 4), np.float32); pad[:n] = lp[:n]; p["u_lightPos"].write(pad.tobytes())
            pad = np.zeros((8, 4), np.float32); pad[:n] = lc[:n]; p["u_lightCol"].write(pad.tobytes())
        if len(geom):
            vao, vbo = self._vao(p, geom)
            vao.render(moderngl.TRIANGLES, vertices=len(geom)); vao.release(); vbo.release()
        if fx is not None and len(fx):
            ctx.disable(moderngl.CULL_FACE)
            ctx.enable(moderngl.BLEND)
            ctx.blend_func = (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ZERO, moderngl.ONE)
            self.fbo.depth_mask = False
            pf = self.prog_fx
            pf["u_view"].write(view.T.astype(np.float32).tobytes()); pf["u_proj"].write(proj.T.astype(np.float32).tobytes())
            pf["u_time"].value = float(t)
            vao, vbo = self._vao(pf, fx)
            vao.render(moderngl.TRIANGLES, vertices=len(fx)); vao.release(); vbo.release()
            self.fbo.depth_mask = True
            ctx.disable(moderngl.BLEND)
        data = np.frombuffer(self.tex.read(), np.float32).reshape(self.H, self.W, 4)[::-1]
        return tonemap(data, exposure)


def look_at(eye, target, vfov_deg, aspect, near=0.5, far=5000.0):
    eye = np.asarray(eye, np.float64); target = np.asarray(target, np.float64)
    d = target - eye
    yaw = math.atan2(d[1], d[0]); pitch = math.atan2(d[2], math.hypot(d[0], d[1]))
    view, proj, fwd, right, up = look_matrices(eye, yaw, pitch, math.radians(vfov_deg), aspect, near, far)
    return view, proj, right, fwd


def ground_patch(cx, cy, half, cell=20.0, mat=1):
    xs = np.arange(cx - half, cx + half + cell, cell); ys = np.arange(cy - half, cy + half + cell, cell)
    X, Y = np.meshgrid(xs, ys); Z = terrain_height(X, Y)
    tris = []
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            p00 = (X[j, i], Y[j, i], Z[j, i]); p10 = (X[j, i + 1], Y[j, i + 1], Z[j, i + 1])
            p01 = (X[j + 1, i], Y[j + 1, i], Z[j + 1, i]); p11 = (X[j + 1, i + 1], Y[j + 1, i + 1], Z[j + 1, i + 1])
            tris += [p00, p10, p11, p00, p11, p01]
    tris = np.array(tris, np.float32)
    g = np.zeros((len(tris), STRIDE), np.float32)
    g[:, :3] = tris; g[:, 5] = 1.0; g[:, 6:8] = tris[:, :2]; g[:, 8] = mat
    return g


# --------------------------------------------------------------------------- the two images
def render_film(t=7.8, out=PREVIEWS / "press_film.png", debug=True):
    cfg = load_config()
    feats = load_features()
    o = cfg["output"]
    px = int(o.get("pixel_scale", 1)); ss = int(o["supersample"])
    AW, AH = o["width"] // px, o["height"] // px                  # 270 x 480 art grid
    W, H = AW * ss, AH * ss
    aspect = o["width"] / o["height"]
    cam0 = camera_state(cfg, 0.0)
    layer = build_press_layer(feats, cam0["pos"][:2], cam0["yaw"])
    cam = camera_state(cfg, t / (o["frames"] / o["fps"]))
    view, proj, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], aspect, cam["near"], cam["far"])
    sp = layer["anchors"]["statue"]
    geom = cat([ground_patch(sp[0] + 30, sp[1] + 60, 420, cell=30.0), layer["statue"], layer["barricades"], layer["props"],
                layer["crowd_quads"](t, cam["pos"], right)])
    fx = layer["fx"](t, cam["pos"], right)
    lp, lc = layer["lights"](t)
    pv = Preview(W, H)
    img = pv.render(geom, fx, view, proj, cam["pos"], t, key=(-0.55, 0.65, 0.45), key_col=(0.55, 0.30, 0.14),
                    ambient=(0.07, 0.075, 0.10), fog=0.00045, fog_col=(0.06, 0.05, 0.05), lights=(lp, lc), exposure=1.15)
    art = cv2.resize(img, (AW, AH), interpolation=cv2.INTER_AREA)
    big = np.repeat(np.repeat(art, px, axis=0), px, axis=1)
    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), cv2.cvtColor(big, cv2.COLOR_RGB2BGR))
    print("[press] wrote", out)
    if debug:
        dbg = cv2.cvtColor(big.copy(), cv2.COLOR_RGB2BGR)
        gz = float(terrain_height(*sp)); Hs = statue_height(layer["statue_scale"])
        sx, sy, _ = project([(sp[0], sp[1], gz + Hs * 0.5)], cam, aspect)
        cv2.circle(dbg, (int(sx[0] * big.shape[1]), int(sy[0] * big.shape[0])), int(Hs / 2 / 0.6 * 4 * 1.6), (0, 255, 255), 2)
        for k, p in layer["anchors"].items():
            if k == "statue":
                continue
            sx, sy, _ = project([(p[0], p[1], float(terrain_height(*p)))], cam, aspect)
            cv2.drawMarker(dbg, (int(sx[0] * big.shape[1]), int(sy[0] * big.shape[0])), (255, 200, 0), cv2.MARKER_CROSS, 24, 2)
            cv2.putText(dbg, k, (int(sx[0] * big.shape[1]) + 14, int(sy[0] * big.shape[0]) - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 200, 0), 1)
        dpath = out.with_name(out.stem + "_debug.png")
        cv2.imwrite(str(dpath), dbg)
        print("[press] wrote", dpath)
        # a 6x blow-up of the statue region at art scale, for inspection
        cx, cy = int(sx[0] * 0), 0  # noqa
        sxs, sys_, _ = project([(sp[0], sp[1], gz + Hs * 0.5)], cam, aspect)
        ax, ay = int(sxs[0] * AW), int(sys_[0] * AH)
        crop = art[max(0, ay - 32):ay + 32, max(0, ax - 28):ax + 28]
        crop = np.repeat(np.repeat(crop, 8, axis=0), 8, axis=1)
        cpath = out.with_name(out.stem + "_statue_x8.png")
        cv2.imwrite(str(cpath), cv2.cvtColor(crop, cv2.COLOR_RGB2BGR))
        print("[press] wrote", cpath)
    return big


def render_sheet(out=PREVIEWS / "press_sheet.png"):
    from src.press.statue import StatueCrowd, statue_verts
    from src.press.barricades import barricade_fx, barricade_light, barricade_verts
    from src.press.teargas import TearGas, WaterCannon
    from src.press.placements import _StatueHaze
    cfg = load_config(); feats = load_features()
    cam0 = camera_state(cfg, 0.0)
    layer = build_press_layer(feats, cam0["pos"][:2], cam0["yaw"])
    sp = layer["anchors"]["statue"]; s = layer["statue_scale"]; gz = float(terrain_height(*sp))
    s_yaw = layer["statue_yaw"]
    objs = layer["objects"]
    panels = {}
    # (a) the statue from a low angle, like the reference, with its haze
    PW, PH = 640, 960
    pv = Preview(PW, PH)
    t = 7.8
    fdir = np.array([math.cos(s_yaw), math.sin(s_yaw)])
    eye = np.array([sp[0] + fdir[0] * 38 * s, sp[1] + fdir[1] * 38 * s, gz + 5.0])
    target = np.array([sp[0], sp[1], gz + statue_height(s) * 0.56])
    view, proj, right, fwd = look_at(eye, target, 42, PW / PH)
    ground = ground_patch(sp[0], sp[1], 120, cell=10.0)
    geom = cat([ground, layer["statue"], objs["crowd"].vertices(t, right)])
    fx = objs["haze"].quads(t, eye, right)
    lp, lc = objs["crowd"].lights(t)
    fire_l = (np.array([[sp[0] - fdir[1] * 30, sp[1] + fdir[0] * 30, gz + 4, 30.0]], np.float32), np.array([[14.0, 6.5, 2.2, 0]], np.float32))
    panels["statue"] = pv.render(geom, fx, view, proj, eye, t, key=(-fdir[1] * 0.7 - fdir[0] * 0.4, fdir[0] * 0.7 - fdir[1] * 0.4, 0.5),
                                 key_col=(0.75, 0.42, 0.22), ambient=(0.10, 0.11, 0.15), fog=0.004, fog_col=(0.16, 0.15, 0.15),
                                 lights=(np.concatenate([lp, fire_l[0]]), np.concatenate([lc, fire_l[1]])), exposure=1.0)
    # small panels
    SW = 480
    pv2 = Preview(SW, SW)
    # (b) barricade, burning
    b = objs["barricades"][0]
    bp = np.array(b["pos"]); bz = float(terrain_height(*bp))
    eye = bp + np.array([math.cos(b["yaw"]) * 16, math.sin(b["yaw"]) * 16]); eye = np.array([eye[0], eye[1], bz + 3.5])
    view, proj, right, fwd = look_at(eye, (bp[0], bp[1], bz + 1.5), 45, 1.0)
    geom = cat([ground_patch(bp[0], bp[1], 60, cell=10.0), barricade_verts(b["pos"], b["yaw"], b["size"], b["seed"])])
    panels["barricade"] = pv2.render(geom, barricade_fx(b["pos"], t, right, b["size"], b["seed"]), view, proj, eye, t,
                                     lights=barricade_light(b["pos"], t, b["size"], b["seed"]), key_col=(0.3, 0.2, 0.15), fog=0.004, fog_col=(0.08, 0.07, 0.07))
    # (c) water-cannon truck + jet (6.5 s)
    tr = objs["truck"]; tp = np.array([tr.x, tr.y]); tz = tr.z
    side = np.array([-math.sin(tr.yaw), math.cos(tr.yaw)])
    eye = np.array([*(tp + side * 22 - np.array([math.cos(tr.yaw), math.sin(tr.yaw)]) * 6), tz + 5.0])
    view, proj, right, fwd = look_at(eye, (*(tp + np.array([math.cos(tr.yaw), math.sin(tr.yaw)]) * 10), tz + 2.5), 50, 1.0)
    geom = cat([ground_patch(tp[0], tp[1], 80, cell=10.0), tr.verts()])
    panels["truck"] = pv2.render(geom, tr.quads(6.5, eye, right), view, proj, eye, 6.5, lights=tr.lights(6.5), key_col=(0.35, 0.25, 0.2), fog=0.003)
    # (d) tear gas cloud (4.9 s): canister landed 1.7 s ago
    g = objs["gas"]; sh = g.shots[0]
    land = sh["land"]; lz = sh["zl"]
    eye = np.array([land[0] + 26, land[1] - 20, lz + 4.0])
    view, proj, right, fwd = look_at(eye, (land[0], land[1], lz + 2.0), 50, 1.0)
    geom = cat([ground_patch(land[0], land[1], 80, cell=10.0), objs["crowd"].vertices(6.3, right)])
    panels["gas"] = pv2.render(geom, g.quads(6.3, eye, right), view, proj, eye, 6.3, key_col=(0.5, 0.3, 0.2), ambient=(0.12, 0.13, 0.16), fog=0.003)
    # (e) crowd: yellow vests, torches, flag, climbers at the pedestal foot
    cr = objs["crowd"]
    eye = np.array([sp[0] + fdir[0] * 20 * s - fdir[1] * 8, sp[1] + fdir[1] * 20 * s + fdir[0] * 8, gz + 2.2])
    view, proj, right, fwd = look_at(eye, (sp[0], sp[1], gz + 4.0 * s), 55, 1.0)
    geom = cat([ground, layer["statue"], cr.vertices(t, right)])
    panels["crowd"] = pv2.render(geom, None, view, proj, eye, t, lights=cr.lights(t), key_col=(0.6, 0.35, 0.2), ambient=(0.12, 0.13, 0.17), fog=0.002)
    # (f) statue back 3/4 at dusk key, to check the vest shell and the branch
    eye = np.array([sp[0] - fdir[0] * 30 * s + fdir[1] * 18 * s, sp[1] - fdir[1] * 30 * s - fdir[0] * 18 * s, gz + 12 * s])
    view, proj, right, fwd = look_at(eye, (sp[0], sp[1], gz + statue_height(s) * 0.55), 40, 1.0)
    panels["back"] = pv2.render(cat([ground, layer["statue"]]), None, view, proj, eye, t, key=(0.3, -0.5, 0.8), key_col=(0.5, 0.45, 0.4), ambient=(0.12, 0.13, 0.17))
    # compose: statue 640x960 | 3x2 grid of 480
    sheet = np.zeros((960, 640 + 3 * SW, 3), np.uint8)
    sheet[:, :640] = panels["statue"]
    order = [("barricade", "barricade (57/58/59/13 + flames 30/31)"), ("truck", "water cannon (60) + jet (39)"), ("gas", "tear gas (37) + canister (38)"),
             ("crowd", "vests (55), torches (10), tricolour (56)"), ("back", "statue back 3/4 (50/51/52/53)")]
    for i, (k, label) in enumerate(order):
        r_, c_ = divmod(i, 3)
        y0, x0 = r_ * SW, 640 + c_ * SW
        sheet[y0:y0 + SW, x0:x0 + SW] = panels[k]
        cv2.putText(sheet, label, (x0 + 8, y0 + SW - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (235, 235, 235), 1, cv2.LINE_AA)
    cv2.putText(sheet, "Marianne, Monument a la Republique, hi-vis vest (50..54) -- low angle, t = 7.8 s", (8, 950), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (235, 235, 235), 1, cv2.LINE_AA)
    # last cell: the statue from the film camera at art scale, x6
    film = render_film(7.8, out=Path("/tmp/press_film_tmp.png"), debug=False)
    cfg_o = cfg["output"]; px = cfg_o.get("pixel_scale", 1)
    art = film[::px, ::px]
    cam = camera_state(cfg, 7.8 / 15.0)
    sx, sy, _ = project([(sp[0], sp[1], gz + statue_height(s) * 0.5)], cam, cfg_o["width"] / cfg_o["height"])
    ax, ay = int(sx[0] * art.shape[1]), int(sy[0] * art.shape[0])
    crop = art[max(0, ay - 40):ay + 40, max(0, ax - 40):ax + 40]
    crop = cv2.resize(crop, (SW, SW), interpolation=cv2.INTER_NEAREST)
    sheet[SW:2 * SW, 640 + 2 * SW:640 + 3 * SW] = crop
    cv2.putText(sheet, "film camera, 270x480 art pixels (x6)", (640 + 2 * SW + 8, 2 * SW - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (235, 235, 235), 1, cv2.LINE_AA)
    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    print("[press] wrote", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--film", action="store_true")
    ap.add_argument("--t", type=float, default=7.8)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    both = not a.sheet and not a.film
    if a.sheet or both:
        render_sheet(Path(a.out) if (a.out and a.sheet and not a.film) else PREVIEWS / "press_sheet.png")
    if a.film or both:
        render_film(a.t, Path(a.out) if (a.out and a.film) else PREVIEWS / "press_film.png")


if __name__ == "__main__":
    main()
