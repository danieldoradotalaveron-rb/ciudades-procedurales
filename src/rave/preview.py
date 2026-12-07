"""Standalone preview of the rave layer (own EGL context; the project renderer is untouched).

    python -m src.rave.preview                 # all three images
    python -m src.rave.preview --sheet         # previews/rave_sheet.png  (dancers, dogs, stage, truss, fans, crowd)
    python -m src.rave.preview --film          # previews/rave_film.png   (film camera, 270x480 art scale x4, 2x2 grid)
    python -m src.rave.preview --motion        # previews/rave_motion.png (t = 7.50 / 7.57 / 7.63 crops, art px x12)
    python -m src.rave.preview --film --t 7.5 --out /tmp/x.png

The shaders are the real blocks of shader_snippets.glsl ([G1] in a forward-lit program, [F1] in a
billboard program, [V1]+[V2] in a fullscreen program), so all three are compile-checked here, and the
lighting maths mirror lighting.frag / volumetric.frag.
"""
from __future__ import annotations

import argparse
import math
import re
from pathlib import Path

import cv2
import moderngl
import numpy as np

from src.core.common import load_config, camera_state, look_matrices, terrain_height
from src.core.scene import paths
from src.architecture.city import STRIDE, beam, cap_polygon, _ccw, _dedupe
from .placement import project, film_camera, ASPECT, ground_height

_RC = load_config().get("rave", {})
RAVE_CENTRE = tuple(float(v) for v in _RC.get("centre", (0.0, 0.0)))     # the scene's rave (scene.json::rave)
RAVE_YAW = math.radians(float(_RC.get("yaw_deg", 0.0)))
from .crowd import RaveCrowd, MAT_DANCER, MAT_DOG, _quads as crowd_quads
from .stage import RaveStage, LASER_RGB, strobe_level

HERE = Path(__file__).resolve().parent
PREVIEWS = paths().previews                       # scenes/<slug>/previews ($SCENE)
MAX_LIGHTS = 64

VERT = """
#version 430
layout(location=0) in vec3 in_pos; layout(location=1) in vec3 in_nrm; layout(location=2) in vec2 in_uv;
layout(location=3) in float in_mat; layout(location=4) in float in_seed; layout(location=5) in float in_p0; layout(location=6) in float in_p1;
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

HASHES = """
float hash11(float p){ p = fract(p*0.1031); p *= p+33.33; p *= p+p; return fract(p); }
float hash21(vec2 p){ vec3 p3 = fract(vec3(p.xyx)*0.1031); p3 += dot(p3,p3.yzx+33.33); return fract((p3.x+p3.y)*p3.z); }
float vnoise(vec2 p){
    vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
    return mix(mix(hash21(i),hash21(i+vec2(1,0)),f.x), mix(hash21(i+vec2(0,1)),hash21(i+vec2(1,1)),f.x), f.y);
}
float fbm(vec2 p){ float a=0.5, s=0.0; for(int i=0;i<4;i++){ s+=a*vnoise(p); p=p*2.03+vec2(1.7,9.2); a*=0.5;} return s; }
"""

FRAG_HEAD = """
#version 430
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv;
flat in float v_mat; flat in float v_seed; flat in float v_p0; flat in float v_p1;
in float v_depth;
layout(location=0) out vec4 o_color;
layout(location=1) out vec4 o_mat;
uniform float u_time;
uniform vec3 u_cam;
uniform float u_ambient;
uniform int u_nLights;
uniform vec4 u_lightPos[%d];
uniform vec4 u_lightCol[%d];
uniform int u_nSpots;
uniform vec4 u_spotPos[4];
uniform vec4 u_spotDir[4];
uniform vec4 u_spotCol[4];
""" % (MAX_LIGHTS, MAX_LIGHTS) + HASHES

# forward version of lighting.frag (same attenuation / wrap / spot cone) so brightness is representative
FRAG_MAIN = """
void main(){
    int mat = int(v_mat + 0.5);
    vec3 N = normalize(v_nrm);
    vec3 albedo = vec3(0.1), emis = vec3(0.0);
    float rough = 0.8, thin = 0.0, wet = 0.0, ao = 1.0;
    if (mat >= 80 && mat <= 85) {
        if (rave_material(mat, v_pos, N, v_uv, v_seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
    }
    else if (mat == 1) { albedo = vec3(0.075,0.075,0.08) * (0.8+0.3*fbm(v_pos.xy*0.02)); wet = 0.3; }
    else if (mat == 4) { albedo = vec3(0.06,0.08,0.05) * (0.7+0.5*fbm(v_pos.xy*0.03)); }
    else if (mat == 8) { albedo = vec3(0.14,0.10,0.075); }
    else if (mat == 2) { albedo = vec3(0.045,0.05,0.058); wet = 1.0; rough = 0.25; }
    else { albedo = vec3(0.2); }
    vec3 P = v_pos;
    float sky = 0.55 + 0.45*N.z;
    vec3 col = albedo * mix(vec3(0.030,0.036,0.052), vec3(0.055,0.060,0.078), sky) * u_ambient * ao;
    vec3 Vv = normalize(u_cam - P);
    vec3 spec = vec3(0.0);
    for (int i=0;i<u_nLights;i++){
        vec3 L = u_lightPos[i].xyz - P;
        float d2 = dot(L,L); float r = u_lightPos[i].w;
        if (d2 > r*r*196.0) continue;
        float d = sqrt(d2); L /= d;
        float att = 1.0 / (1.0 + (d*d)/(r*r));
        att *= 1.0 - smoothstep(r*10.0, r*14.0, d);
        float ndl = max(dot(N,L), 0.0);
        float wrap = max((dot(N,L)+0.25)/1.25, 0.0);
        vec3 lc = u_lightCol[i].rgb;
        col += albedo * lc * att * mix(ndl, wrap, 0.4) * (0.6 + 0.4*ao);
        vec3 H = normalize(L + Vv);
        float shin = mix(6.0, 120.0, (1.0-rough));
        float s = pow(max(dot(N,H),0.0), shin) * (shin+2.0)/16.0;
        spec += lc * att * s * (0.04 + 0.9*wet);
    }
    for (int i=0;i<u_nSpots;i++){
        vec3 L = u_spotPos[i].xyz - P;
        float d = length(L); L/=d;
        float cosang = dot(-L, normalize(u_spotDir[i].xyz));
        float cone = smoothstep(u_spotDir[i].w, mix(u_spotDir[i].w, 1.0, 0.45), cosang);
        float att = cone / (1.0 + d*d/(u_spotPos[i].w*u_spotPos[i].w*0.25));
        col += albedo * u_spotCol[i].rgb * att * max(dot(N,L),0.0);
    }
    col += spec + emis;
    o_color = vec4(col, v_depth);
    o_mat = vec4(v_mat, thin, 0.0, 1.0);
}
"""

FX_HEAD = """
#version 430
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv;
flat in float v_mat; flat in float v_seed; flat in float v_p0; flat in float v_p1;
in float v_depth;
layout(location=0) out vec4 o_color;
uniform float u_time;
float hash21(vec2 p){ vec3 p3 = fract(vec3(p.xyx)*0.1031); p3 += dot(p3,p3.yzx+33.33); return fract((p3.x+p3.y)*p3.z); }
"""
FX_MAIN = """
void main(){
    int kind = int(v_mat + 0.5);
    { vec4 rc; if (rave_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, rc)) { if (dot(rc, rc) < 1e-7) discard; o_color = rc; return; } }
    discard;
}
"""

FS_VERT = """
#version 430
out vec2 v_uv;
void main(){
    vec2 p = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);
    v_uv = p * 0.5 + 0.5;
    gl_Position = vec4(p, 0.0, 1.0);
}
"""
VOL_HEAD = """
#version 430
in vec2 v_uv;
layout(location=0) out vec4 o_color;
uniform sampler2D t_color;     // rgb HDR, a = linear depth
uniform mat4 u_invVP;
uniform vec3 u_cam;
uniform vec3 u_fwd;
uniform float u_hazeDensity, u_hazeFalloff;
uniform int u_nSpots;
uniform vec4 u_spotPos[4];
uniform vec4 u_spotDir[4];
uniform vec4 u_spotCol[4];
uniform float u_farDepth;
const float PI = 3.14159265;
vec3 worldDir(vec2 uv){ vec4 c = vec4(uv*2.0-1.0, 1.0, 1.0); vec4 w = u_invVP * c; return normalize(w.xyz / w.w - u_cam); }
float hazeTau(vec3 o, vec3 d, float L){
    float k = u_hazeFalloff; float z0 = max(o.z, 0.0); float dz = d.z;
    if (abs(dz) < 1e-4) return u_hazeDensity * exp(-k*z0) * L;
    float a = exp(-k*z0), b = exp(-k*(z0+dz*L));
    return u_hazeDensity * (a - b) / (k*dz);
}
"""
VOL_MAIN = """
void main(){
    vec4 src = texture(t_color, v_uv);
    vec3 V = worldDir(v_uv);
    float depth = (src.a <= 0.0) ? u_farDepth : src.a;
    float tmax = min(depth / max(dot(V, u_fwd), 1e-3), 12000.0);
    // green spot cone in-scatter (volumetric.frag haze march, HS = 40)
    vec3 spotScatter = vec3(0.0);
    if (u_nSpots > 0) {
        const int HS = 40;
        float Lm = min(tmax, 5000.0); float dt = Lm/float(HS); float t = dt*0.5;
        for (int s=0;s<HS;s++){
            vec3 p = u_cam + V*t;
            float hd = u_hazeDensity * exp(-u_hazeFalloff*max(p.z,0.0));
            for (int j=0;j<u_nSpots;j++){
                vec3 L = u_spotPos[j].xyz - p; float d = length(L); L/=d;
                float cosang = dot(-L, normalize(u_spotDir[j].xyz));
                float cone = smoothstep(u_spotDir[j].w, mix(u_spotDir[j].w, 1.0, 0.45), cosang);
                if (cone <= 0.0) continue;
                float att = cone / (1.0 + d*d/(u_spotPos[j].w*u_spotPos[j].w*0.3));
                float g = 0.5; float ct = dot(-V, -L);
                float ph = (1.0-g*g)/(4.0*PI*pow(1.0+g*g-2.0*g*ct,1.5));
                spotScatter += u_spotCol[j].rgb * att * ph * hd * dt * 2.2;
            }
            t += dt;
        }
    }
    if (u_nRaveBeams > 0) spotScatter += rave_laser_scatter_ray(u_cam, V, tmax, u_hazeDensity, u_hazeFalloff);
    float T = exp(-hazeTau(u_cam, V, tmax));
    o_color = vec4(src.rgb * T + spotScatter, src.a);
}
"""


def _block(text, tag):
    m = re.search(r"// >>> PASTE \[%s\].*?\n(.*?)// <<< end \[%s\]" % (re.escape(tag), re.escape(tag)), text, re.S)
    if not m:
        raise RuntimeError(f"block {tag} not found in shader_snippets.glsl")
    return m.group(1)


def snippets():
    txt = (HERE / "shader_snippets.glsl").read_text()
    return {k: _block(txt, k) for k in ("G1", "F1", "V1", "V2")}


# ----------------------------------------------------------------------------- tonemap (pixelart.py's curve)
def _hable(x):
    a, b, c, d, e, f = 0.22, 0.30, 0.10, 0.20, 0.01, 0.30
    return ((x * (a * x + c * b) + d * e) / (x * (a * x + b) + d * f)) - e / f


def tonemap(hdr, g):
    x = np.clip(hdr[..., :3] * g["exposure"] * 1.6, 0, None)
    norm = _hable(np.array(6.0, np.float32))
    y_ch = _hable(x) / norm
    mx = np.maximum(x.max(axis=-1, keepdims=True), 1e-5)
    y_ratio = x / mx * (_hable(mx) / norm)
    y = np.clip(0.3 * y_ch + 0.7 * y_ratio, 0, 1)
    lum = (y @ np.array([0.2126, 0.7152, 0.0722], np.float32))[..., None]
    y = lum + (y - lum) * g["saturation"]
    y = np.clip(0.18 * (np.maximum(y, 1e-5) / 0.18) ** g["contrast"], 0, 1)
    y = y * (1 - g["shadow_lift"]) + g["shadow_lift"]
    y = np.clip(y, 0, 1)
    s = np.where(y <= 0.0031308, 12.92 * y, 1.055 * np.power(y, 1 / 2.4) - 0.055)
    return (s * 255 + 0.5).astype(np.uint8)


# ----------------------------------------------------------------------------- GL harness
def _vao(ctx, prog, vbo):
    """Shared 12-float layout; attributes the compiler dropped are padded (same trick as renderer.py)."""
    names = ["in_pos", "in_nrm", "in_uv", "in_mat", "in_seed", "in_p0", "in_p1"]
    sizes = [3, 3, 2, 1, 1, 1, 1]
    fmt, used = [], []
    for n, k in zip(names, sizes):
        if n in prog:
            fmt.append(f"{k}f"); used.append(n)
        else:
            fmt.append(f"{k}x4")
    return ctx.vertex_array(prog, [(vbo, " ".join(fmt), *used)])


class Preview:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.ctx = ctx = moderngl.create_context(standalone=True, backend="egl", require=430)
        sn = snippets()
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG_HEAD + sn["G1"] + FRAG_MAIN)
        self.prog_fx = ctx.program(vertex_shader=VERT, fragment_shader=FX_HEAD + sn["F1"] + FX_MAIN)
        self.prog_v = ctx.program(vertex_shader=FS_VERT, fragment_shader=VOL_HEAD + sn["V1"] + sn["V2"] + VOL_MAIN)
        self.vao_fs = ctx.vertex_array(self.prog_v, [])
        self.tex = ctx.texture((W, H), 4, dtype="f4"); self.tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self.tex2 = ctx.texture((W, H), 4, dtype="f4")
        self.tex_mat = ctx.texture((W, H), 4, dtype="f4"); self.tex_mat.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self.depth = ctx.depth_renderbuffer((W, H))
        self.fbo = ctx.framebuffer(color_attachments=[self.tex, self.tex_mat], depth_attachment=self.depth)
        self.fbo2 = ctx.framebuffer(color_attachments=[self.tex2])
        self.vbo = ctx.buffer(reserve=1 << 22, dynamic=True)
        self.vao = _vao(ctx, self.prog, self.vbo)
        self.vao_fx = _vao(ctx, self.prog_fx, self.vbo)

    @staticmethod
    def _set(prog, name, value=None, data=None):
        if name not in prog:
            return
        if data is not None:
            prog[name].write(data)
        else:
            prog[name].value = value

    def _upload(self, verts):
        verts = np.ascontiguousarray(verts, np.float32)
        if verts.nbytes > self.vbo.size:
            self.vbo.release()
            self.vbo = self.ctx.buffer(reserve=verts.nbytes * 2, dynamic=True)
            self.vao = _vao(self.ctx, self.prog, self.vbo)
            self.vao_fx = _vao(self.ctx, self.prog_fx, self.vbo)
        self.vbo.write(verts.tobytes())
        return len(verts)

    def _pad(self, arr, n):
        out = np.zeros((n, 4), np.float32); out[:len(arr)] = arr[:n]; return out.tobytes()

    def begin(self, viewport=None, clear=(0.006, 0.007, 0.011)):
        self.fbo.use()
        self.ctx.viewport = viewport or (0, 0, self.W, self.H)
        if viewport is None:
            self.ctx.clear(*clear, 0.0, depth=1.0)
        else:
            self.ctx.scissor = viewport
            self.ctx.clear(*clear, 0.0, depth=1.0)
            self.ctx.scissor = None

    def geometry(self, verts, view, proj, cam, time, lights, spots, ambient=1.0):
        ctx = self.ctx
        n = self._upload(verts)
        ctx.enable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND); ctx.disable(moderngl.CULL_FACE)
        p = self.prog
        self._set(p, "u_view", data=view.T.astype(np.float32).tobytes())
        self._set(p, "u_proj", data=proj.T.astype(np.float32).tobytes())
        self._set(p, "u_time", float(time)); self._set(p, "u_cam", tuple(float(x) for x in cam)); self._set(p, "u_ambient", float(ambient))
        lp, lc = lights
        m = min(len(lp), MAX_LIGHTS)
        self._set(p, "u_nLights", m)
        if m:
            self._set(p, "u_lightPos", data=self._pad(lp, MAX_LIGHTS)); self._set(p, "u_lightCol", data=self._pad(lc, MAX_LIGHTS))
        sp, sd, sc = spots
        k = min(len(sp), 4)
        self._set(p, "u_nSpots", k)
        if k:
            self._set(p, "u_spotPos", data=self._pad(sp, 4)); self._set(p, "u_spotDir", data=self._pad(sd, 4)); self._set(p, "u_spotCol", data=self._pad(sc, 4))
        self.vao.render(moderngl.TRIANGLES, vertices=n)

    def fx(self, verts, view, proj, time):
        if verts is None or len(verts) == 0:
            return
        ctx = self.ctx
        n = self._upload(verts)
        ctx.enable(moderngl.DEPTH_TEST); ctx.depth_func = "<"
        self.fbo.depth_mask = False
        ctx.enable(moderngl.BLEND); ctx.blend_func = (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ZERO, moderngl.ONE)
        p = self.prog_fx
        self._set(p, "u_view", data=view.T.astype(np.float32).tobytes())
        self._set(p, "u_proj", data=proj.T.astype(np.float32).tobytes())
        self._set(p, "u_time", float(time))
        self.vao_fx.render(moderngl.TRIANGLES, vertices=n)
        ctx.disable(moderngl.BLEND)
        self.fbo.depth_mask = True

    def volumetric(self, invVP, cam, fwd, atmos, spots, beams, far_depth, scatter=1.0, viewport=None):
        """Haze + green spot cone + laser line in-scatter (fullscreen, tex -> tex2)."""
        ctx = self.ctx
        self.fbo2.use()
        ctx.viewport = viewport or (0, 0, self.W, self.H)
        ctx.disable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND)
        p = self.prog_v
        self.tex.use(0); self._set(p, "t_color", 0)
        self._set(p, "u_invVP", data=invVP.T.astype(np.float32).tobytes())
        self._set(p, "u_cam", tuple(float(x) for x in cam)); self._set(p, "u_fwd", tuple(float(x) for x in fwd))
        self._set(p, "u_hazeDensity", float(atmos["haze_density"])); self._set(p, "u_hazeFalloff", float(atmos["haze_height_falloff"]))
        self._set(p, "u_farDepth", float(far_depth))
        sp, sd, sc = spots
        k = min(len(sp), 4)
        self._set(p, "u_nSpots", k)
        if k:
            self._set(p, "u_spotPos", data=self._pad(sp, 4)); self._set(p, "u_spotDir", data=self._pad(sd, 4)); self._set(p, "u_spotCol", data=self._pad(sc, 4))
        a, b, nb = beams
        self._set(p, "u_nRaveBeams", int(nb))
        self._set(p, "u_raveBeamA", data=a.astype(np.float32).tobytes()); self._set(p, "u_raveBeamB", data=b.astype(np.float32).tobytes())
        self._set(p, "u_raveCol", tuple(float(x) for x in LASER_RGB)); self._set(p, "u_raveScatter", float(scatter))
        self.vao_fs.render(moderngl.TRIANGLES, vertices=3)

    def read(self, second=False):
        t = self.tex2 if second else self.tex
        return np.frombuffer(t.read(), np.float32).reshape(self.H, self.W, 4)[::-1].astype(np.float32)

    def read_mat(self):
        return np.rint(np.frombuffer(self.tex_mat.read(), np.float32).reshape(self.H, self.W, 4)[::-1, :, 0]).astype(np.int32)


def _look_at(eye, target, vfov, aspect, near=0.3, far=6000.0):
    eye = np.asarray(eye, np.float64); target = np.asarray(target, np.float64)
    d = target - eye
    yaw = math.atan2(d[1], d[0]); pitch = math.atan2(d[2], math.hypot(d[0], d[1]))
    view, proj, fwd, right, up = look_matrices(eye, yaw, pitch, vfov, aspect, near, far)
    return view, proj, fwd, right


# ----------------------------------------------------------------------------- scene pieces
def _reference_geometry(centre, half=900.0, step=18.0):
    """Terrain patch (mat 1) with the Champ de Mars lawn (mat 4) and a tower proxy (mat 8)."""
    import json
    cx, cy = centre
    xs = np.arange(cx - half, cx + half + 1, step); ys = np.arange(cy - half, cy + half + 1, step)
    X, Y = np.meshgrid(xs, ys); Z = terrain_height(X, Y) - 0.05
    p00 = np.stack([X[:-1, :-1], Y[:-1, :-1], Z[:-1, :-1]], -1); p10 = np.stack([X[:-1, 1:], Y[:-1, 1:], Z[:-1, 1:]], -1)
    p01 = np.stack([X[1:, :-1], Y[1:, :-1], Z[1:, :-1]], -1); p11 = np.stack([X[1:, 1:], Y[1:, 1:], Z[1:, 1:]], -1)
    tris = np.stack([p00, p10, p11, p00, p11, p01], axis=2).reshape(-1, 3)
    g = np.zeros((len(tris), STRIDE), np.float32); g[:, :3] = tris; g[:, 5] = 1.0; g[:, 6:8] = tris[:, :2]; g[:, 8] = 1
    parts = [g]
    feats = json.loads(paths().features.read_text())
    for w in feats["land"]:
        if w["tags"].get("name") == "Champ de Mars" and w["type"] == "way":
            ring = _ccw(_dedupe(np.asarray(w["coords"])))
            parts.append(cap_polygon(ring, lambda x, y: terrain_height(x, y) + 0.15, 4, 0.0, 0.0, 0.0))
    # Eiffel proxy for composition
    for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        parts.append(beam((sx * 62.0, sy * 62.0, 0.0), (sx * 8.0, sy * 8.0, 300.0), 1.8, 8))
        parts.append(beam((sx * 8.0, sy * 8.0, 300.0), (0, 0, 324.0), 1.2, 8))
    for z, hw in ((57.0, 70.0), (115.0, 45.0), (276.0, 14.0)):
        for sx, sy in ((1, 1), (1, -1), (-1, -1), (-1, 1)):
            parts.append(beam((sx * hw, sy * hw, z), (sy * hw, -sx * hw, z), 1.5, 8))
    return np.concatenate(parts).astype(np.float32)


def _film_fire_lights(cfg, t):
    """The film's fire lights (large + scattered), so the orange world is in the preview for contrast."""
    from src.fire.fires import FireSystem
    from src.architecture.city import load_features
    if "fires" not in _CACHE:
        cam0 = camera_state(cfg, 0.0)
        _CACHE["fires"] = FireSystem(cfg, load_features()["roads"], cam0["pos"][:2], cam0["yaw"])
    return _CACHE["fires"].lights(t)


_CACHE: dict = {}


class RaveScene:
    def __init__(self, cfg, spot_mode=1):
        self.cfg = cfg
        self.crowd = RaveCrowd(cfg, RAVE_CENTRE)
        self.stage = RaveStage(cfg, RAVE_CENTRE, RAVE_YAW, spot_mode=spot_mode)
        self.refs = _reference_geometry(RAVE_CENTRE)

    def verts(self, t, right, fwd, refs=True):
        parts = [self.stage.static, self.crowd.vertices(t, right, fwd), self.stage.dynamic_vertices(t, right)]
        if refs:
            parts.insert(0, self.refs)
        return np.concatenate(parts)

    def lights(self, t, with_fires=True):
        lp, lc = self.stage.lights(t)
        if with_fires:
            fp, fc = _film_fire_lights(self.cfg, t)
            lp = np.concatenate([lp, fp]); lc = np.concatenate([lc, fc])
        return lp, lc


# ----------------------------------------------------------------------------- film view
def render_film_frame(pv, scene, t, cfg, scatter=1.0):
    cam, view, proj, fwd, right, up = film_camera(cfg, t)
    pv.begin()
    v = scene.verts(t, right, fwd)
    pv.geometry(v, view, proj, cam["pos"], t, scene.lights(t), scene.stage.spotlights(t))
    pv.fx(scene.stage.fx_vertices(t, cam["pos"], right), view, proj, t)
    invVP = np.linalg.inv(proj @ view)
    pv.volumetric(invVP, cam["pos"], fwd, cfg["atmosphere"], scene.stage.spotlights(t), scene.stage.beam_segments(t), cam["far"], scatter)
    return pv.read(second=True), pv.read_mat()


THIN_EMU = {7, 8, 9, 10, 12, 15, 19, 20, 22, 23, 24, 80, 81, 83, 84, 85}


def art_scale(hdr, cfg, up=2, mat=None):
    """540x960 HDR -> tonemapped 270x480 art pixels -> nearest x`up`.

    Emulates the compositor's thin-class rule (pixelart.py): a 2x2 block owned >= 22 % by a thin material
    takes the average of *those* samples only, so figures and beams keep 1-px ownership instead of being
    diluted by the area average."""
    img = tonemap(hdr, cfg["grading"]).astype(np.float32)
    h, w = img.shape[0] // 2, img.shape[1] // 2
    small = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    if mat is not None:
        thin = np.isin(mat, list(THIN_EMU)).astype(np.float32)
        cov = cv2.resize(thin, (w, h), interpolation=cv2.INTER_AREA)
        num = cv2.resize(img * thin[..., None], (w, h), interpolation=cv2.INTER_AREA)
        avg = num / np.maximum(cov[..., None], 1e-6)
        take = cov >= 0.22
        small[take] = avg[take]
    small = np.clip(small + 0.5, 0, 255).astype(np.uint8)
    return small, cv2.resize(small, (small.shape[1] * up, small.shape[0] * up), interpolation=cv2.INTER_NEAREST)


def render_film(out_path: Path, cfg=None, times=(0.0, 3.75, 7.5, 11.25), spot_mode=1):
    cfg = cfg or load_config()
    o = cfg["output"]
    W, H = o["width"] // o["pixel_scale"] * o["supersample"], o["height"] // o["pixel_scale"] * o["supersample"]
    pv = Preview(W, H)
    scene = RaveScene(cfg, spot_mode)
    tiles = []
    for t in times:
        hdr, mat = render_film_frame(pv, scene, t, cfg)
        small, big = art_scale(hdr, cfg, up=2, mat=mat)
        big = np.ascontiguousarray(big[..., ::-1])
        s = project(cfg, t, np.array([[RAVE_CENTRE[0], RAVE_CENTRE[1], scene.stage.gz + 1.0]]))[0]
        cv2.putText(big, f"film camera  t={t:.2f}s  beat {t*128/60:.0f}  rave centre at ({s[0]:.2f},{s[1]:.2f})  strobe={strobe_level(t):.0f}",
                    (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1, cv2.LINE_AA)
        # lower-middle third guide
        cv2.rectangle(big, (big.shape[1] // 3, big.shape[0] * 2 // 3), (big.shape[1] * 2 // 3, big.shape[0] - 1), (60, 60, 70), 1)
        tiles.append(big)
    grid = np.concatenate([np.concatenate(tiles[:2], axis=1), np.concatenate(tiles[2:], axis=1)], axis=0)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), grid)
    print("[rave preview] wrote", out_path)
    return pv, scene


def render_motion(out_path: Path, cfg=None, frames=(225, 227, 229), zoom=12, crop=(72, 48)):
    cfg = cfg or load_config()
    o = cfg["output"]
    W, H = o["width"] // o["pixel_scale"] * o["supersample"], o["height"] // o["pixel_scale"] * o["supersample"]
    pv = Preview(W, H)
    scene = RaveScene(cfg)
    strips = []
    for f in frames:
        t = f / o["fps"]
        hdr, mat = render_film_frame(pv, scene, t, cfg)
        small, _ = art_scale(hdr, cfg, up=1, mat=mat)
        s = project(cfg, t, np.array([[RAVE_CENTRE[0], RAVE_CENTRE[1], scene.stage.gz + 1.0]]))[0]
        cx, cy = int(s[0] * small.shape[1]), int(s[1] * small.shape[0])
        cw, ch = crop
        x0 = int(np.clip(cx - cw // 2, 0, small.shape[1] - cw)); y0 = int(np.clip(cy - ch * 0.62, 0, small.shape[0] - ch))
        c = small[y0:y0 + ch, x0:x0 + cw]
        big = cv2.resize(c, (cw * zoom, ch * zoom), interpolation=cv2.INTER_NEAREST)
        big = np.ascontiguousarray(big[..., ::-1])
        cv2.putText(big, f"frame {f}  t={t:.3f}s  beat phase {(t*128/60)%1:.2f}  ({cw}x{ch} art px, x{zoom})", (10, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
        strips.append(big)
        # dog markers: tiny circles where the dogs are
        dx, dy, vx, vy = scene.crowd.dog_positions(t)
        dz = ground_height(dx, dy) + 0.3
        sd = project(cfg, t, np.stack([dx, dy, dz], 1))
        for sx, sy, _ in sd:
            px = (sx * small.shape[1] - x0) * zoom; py = (sy * small.shape[0] - y0) * zoom
            if 0 <= px < big.shape[1] and 0 <= py < big.shape[0]:
                cv2.circle(big, (int(px), int(py)), zoom, (60, 60, 255), 1, cv2.LINE_AA)
    # fourth panel: what moved between the first and last crop (|difference| x4), dogs ringed in red
    diff = np.clip(np.abs(strips[2].astype(np.int16) - strips[0].astype(np.int16)) * 4, 0, 255).astype(np.uint8)
    diff[:40] = 0
    cv2.putText(diff, f"|frame {frames[2]} - frame {frames[0]}| x4: bouncing heads, swinging fans, running dogs", (10, 26),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
    strips.append(diff)
    sep = np.full((strips[0].shape[0], 8, 3), 40, np.uint8)
    img = np.concatenate([strips[0], sep, strips[1], sep, strips[2], sep, strips[3]], axis=1)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), img)
    print("[rave preview] wrote", out_path)


# ----------------------------------------------------------------------------- sheet
def render_sheet(out_path: Path, cfg=None, W=1080, H=1920):
    cfg = cfg or load_config()
    cols, rows = 2, 4
    tw, th = W // cols, H // rows
    pv = Preview(W, H)
    pv.begin()
    crowd = RaveCrowd(cfg, RAVE_CENTRE)
    stage = RaveStage(cfg, RAVE_CENTRE, RAVE_YAW, beam_width_m=0.08)       # true 8 cm beams for the close-ups
    stage_px = RaveStage(cfg, RAVE_CENTRE, RAVE_YAW)                       # film-width beams for the wide shots
    gz = stage.gz
    C = np.array([RAVE_CENTRE[0], RAVE_CENTRE[1], gz])
    vfov = math.radians(32)
    aspect = tw / th
    labels = []
    green_ring = stage.lights(0.0)
    atmos = cfg["atmosphere"]
    no_spots = (np.zeros((0, 4), np.float32),) * 3
    no_beams = (np.zeros((16, 4), np.float32), np.zeros((16, 4), np.float32), 0)

    def tile(i):
        cx, cy = i % cols, i // cols
        return (cx * tw, H - (cy + 1) * th, tw, th)

    def studio_lights(centre, h=4.0, r=6.0, I=2.2, n=4):
        pos, col = [], []
        for k in range(n):
            a = 2 * math.pi * (k + 0.5) / n
            pos.append((centre[0] + math.cos(a) * r, centre[1] + math.sin(a) * r, centre[2] + h, 7.0)); col.append((*(LASER_RGB * I), 3.0))
        pos.append((centre[0], centre[1] - 8.0, centre[2] + 1.5, 10.0)); col.append((0.9 * 0.5, 0.5 * 0.5, 0.25 * 0.5, 3.0))   # faint warm fill (fire world)
        return np.array(pos, np.float32), np.array(col, np.float32)

    # --- 1 dancers: the four variants at four phases, plus airborne
    vp = tile(0); pv.begin(vp)
    xs = []
    n = 9
    P = np.zeros((n, 3)); P[:, 0] = C[0] + (np.arange(n) - n / 2 + 0.5) * 1.15; P[:, 1] = C[1]; P[:, 2] = gz
    variants = np.array([0, 0, 1, 1, 2, 2, 2, 3, 3], np.float32)
    phases = np.array([0.0, 0.5, 0.2, 0.7, 0.05, 0.35, 0.75, 0.3, 1.3], np.float32)       # 1.3 = airborne
    bounce = 0.3 * 0.5 * (1 - np.cos(2 * np.pi * (phases % 1)))
    bounce[-1] = 0.55
    eye = C + np.array([0.0, -13.5, 2.2]); view, proj, fwd, right = _look_at(eye, C + (0, 0, 1.3), vfov, aspect)
    v = crowd_quads(P[:, 0], P[:, 1], P[:, 2] + bounce, 1.0, 2.4, right, fwd, MAT_DANCER, np.linspace(0.05, 0.95, n), phases, variants)
    pv.geometry(np.concatenate([_ground(C, 30), v]), view, proj, eye, 0.0, studio_lights(C), no_spots)
    labels.append(("dancers 80: bob / arms up / pumping (3 phases) / jumper + airborne", vp))
    # --- 2 dogs
    vp = tile(1); pv.begin(vp)
    n = 6
    P = np.zeros((n, 3)); P[:, 0] = C[0] + (np.arange(n) - n / 2 + 0.5) * 1.3; P[:, 1] = C[1]; P[:, 2] = gz
    eye = C + np.array([0.0, -7.0, 1.4]); view, proj, fwd, right = _look_at(eye, C + (0, 0, 0.3), vfov, aspect)
    v = crowd_quads(P[:, 0], P[:, 1], P[:, 2], 0.9, 0.6, right, fwd, MAT_DOG, np.linspace(0.05, 0.95, n),
                    np.linspace(0, 0.85, n), np.array([1, -1, 1, -1, 1, -1], np.float32))
    pv.geometry(np.concatenate([_ground(C, 20), v]), view, proj, eye, 0.3, studio_lights(C, h=3.0, r=4.0), no_spots)
    labels.append(("dogs 81: coat / size from seed, facing +-1, run phase, 4 Hz tail", vp))
    # --- 3 sound system / van / generator
    vp = tile(2); pv.begin(vp)
    eye = stage.world((11.0, 14.0, 4.5)); view, proj, fwd, right = _look_at(eye, C + (0, 0, 1.8), vfov, aspect)
    pv.geometry(np.concatenate([_ground(C, 40), stage.static]), view, proj, eye, 1.0, studio_lights(C, h=5.0, r=7.0, I=1.6), no_spots)
    labels.append(("stage 82: speaker stacks (green LEDs), DJ table, van, generator, truss, heads, strobes 85", vp))
    # --- 4 truss + heads + beams close (8 cm beams)
    vp = tile(3); pv.begin(vp)
    t4 = 2.0
    eye = stage.world((-9.0, 16.0, 3.0)); view, proj, fwd, right = _look_at(eye, C + (0, 0, 6.0), vfov, aspect)
    v = np.concatenate([_ground(C, 60), stage.static, stage.dynamic_vertices(t4, right)])
    pv.geometry(v, view, proj, eye, t4, studio_lights(C, h=5.0, r=7.0, I=1.4), no_spots)
    labels.append(("truss + 4 laser heads, fans of 8 beams (true 8 cm boxes), t=2.0", vp))
    # --- 5 wide: fans from 110 m, t=2.0 (slow sweep) with crowd
    for k, (t5, lab) in enumerate(((2.0, "slow sine sweeps, fans opening"), (8.0, "the drop: fast half-beat scans, jumpers airborne"))):
        vp = tile(4 + k); pv.begin(vp)
        eye = stage.world((70.0, -95.0, 24.0)); view, proj, fwd, right = _look_at(eye, C + (0, 0, 14.0), math.radians(40), aspect)
        v = np.concatenate([_ground(C, 400), stage_px.static, crowd.vertices(t5, right, fwd), stage_px.dynamic_vertices(t5, right)])
        pv.geometry(v, view, proj, eye, t5, stage_px.lights(t5), stage_px.spotlights(t5))
        pv.fx(stage_px.fx_vertices(t5, eye, right), view, proj, t5)
        labels.append((f"wide from 115 m, t={t5:.1f}s: {lab}", vp))
    # --- 7 crowd ring from above: the green pool
    vp = tile(6); pv.begin(vp)
    t7 = 7.5
    eye = stage.world((40.0, 48.0, 38.0)); view, proj, fwd, right = _look_at(eye, C + (0, 0, 2.0), math.radians(42), aspect)
    v = np.concatenate([_ground(C, 120), stage_px.static, crowd.vertices(t7, right, fwd), stage_px.dynamic_vertices(t7, right)])
    pv.geometry(v, view, proj, eye, t7, stage_px.lights(t7), stage_px.spotlights(t7))
    pv.fx(stage_px.fx_vertices(t7, eye, right), view, proj, t7)
    labels.append((f"ring of {len(crowd.x0)} dancers + {crowd.nd} dogs, 8 green pool lights, strobe frame t=7.50", vp))
    img = tonemap(pv.read(), cfg["grading"])
    img = np.ascontiguousarray(img[..., ::-1])
    # --- 8 dog circuits + dancer plan (cv2 drawing, top-down, 15 s of positions)
    vp = tile(7)
    x0, y0 = vp[0], H - vp[1] - vp[3]
    plan = np.full((th, tw, 3), (18, 16, 14), np.uint8)
    sc = tw / 70.0
    def tp(x, y):
        return int((x - C[0]) * sc + tw / 2), int(th / 2 - (y - C[1]) * sc)
    dx, dy = crowd.dancer_positions(0.0)[:2]
    for x, y in zip(dx, dy):
        cv2.circle(plan, tp(x, y), 1, (90, 150, 90), -1)
    for t in np.linspace(0, 15, 301):
        ddx, ddy, vx, vy = crowd.dog_positions(t)
        for j, (x, y) in enumerate(zip(ddx, ddy)):
            col = (80, 80, 255) if crowd.dog_kind[j] else (255, 160, 60)
            cv2.circle(plan, tp(x, y), 1, col, -1)
    for lx, ly in ((-4.4, 2.3), (4.4, 2.3), (4.4, -2.3), (-4.4, -2.3)):
        w = stage.world((lx, ly, 0)); cv2.circle(plan, tp(w[0], w[1]), 3, (200, 200, 200), -1)
    cam0 = camera_state(cfg, 0.0)
    d = cam0["pos"][:2] - C[:2]; d /= np.linalg.norm(d)
    cv2.arrowedLine(plan, tp(*(C[:2] + d * 24)), tp(*(C[:2] + d * 32)), (200, 200, 200), 2, tipLength=0.4)
    cv2.putText(plan, "to camera", (tp(*(C[:2] + d * 33))[0] - 40, tp(*(C[:2] + d * 33))[1] + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1, cv2.LINE_AA)
    img[y0:y0 + th, x0:x0 + tw] = plan
    labels.append(("plan: dancers (green), dog circuits over 15 s (blue inner loops, orange edge arcs), truss posts", vp))
    for label, vp in labels:
        x0, y0 = vp[0], H - vp[1] - vp[3]
        cv2.rectangle(img, (x0, y0), (x0 + tw - 1, y0 + th - 1), (40, 40, 44), 1)
        cv2.putText(img, label, (x0 + 8, y0 + th - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (200, 195, 185), 1, cv2.LINE_AA)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), img)
    print("[rave preview] wrote", out_path)


def _ground(C, half):
    x0, y0, z = C[0] - half, C[1] - half, C[2] - 0.02
    x1, y1 = C[0] + half, C[1] + half
    q = np.array([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y0, z), (x1, y1, z), (x0, y1, z)])
    g = np.zeros((6, STRIDE), np.float32); g[:, :3] = q; g[:, 5] = 1.0; g[:, 6:8] = q[:, :2]; g[:, 8] = 4
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--film", action="store_true")
    ap.add_argument("--motion", action="store_true")
    ap.add_argument("--t", type=float, default=None)
    ap.add_argument("--spot-mode", type=int, default=1)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    cfg = load_config()
    all_ = not (args.sheet or args.film or args.motion)
    if args.sheet or all_:
        render_sheet(Path(args.out) if (args.out and args.sheet) else PREVIEWS / "rave_sheet.png", cfg)
    if args.film or all_:
        times = (args.t, args.t, args.t, args.t) if args.t is not None else (0.0, 3.75, 7.5, 11.25)
        pv, scene = render_film(Path(args.out) if (args.out and args.film) else PREVIEWS / "rave_film.png", cfg, times, args.spot_mode)
        scene.crowd.describe(); scene.stage.describe(7.5)
    if args.motion or all_:
        render_motion(Path(args.out) if (args.out and args.motion) else PREVIEWS / "rave_motion.png", cfg)


if __name__ == "__main__":
    main()
