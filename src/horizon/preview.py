"""Standalone preview of the horizon layer (own EGL context; the project renderer is untouched).

    python -m src.horizon.preview                 # all three images + closure report
    python -m src.horizon.preview --sheet         # previews/horizon_sheet.png  (mushroom stages, dome, ring, glow dome)
    python -m src.horizon.preview --film          # previews/horizon_film.png   (film camera t = 0 / 10.27 / 11.0 / 13.5, art px)
    python -m src.horizon.preview --motion        # previews/horizon_motion.png (old cloud boil t = 0 / 5 / 10 + |t=15 - t=0|)

Compiles the real blocks of shader_snippets.glsl under #version 430: [HF1]+[HF2] in a billboard program,
[HS0]+[HS1]+[HS2] in a fullscreen sky program (a copy of lighting.frag's skyColor), [HS0]+[HV2] in a
volumetric-style haze program, [HL1] inside a forward copy of lighting.frag's light loop.
The proxy scene: ground, a tower silhouette, a far-city band of boxes 3-9.5 km NW (the facades the flash
should gleam on) and a few near blocks at 1-2 km (which must NOT react), lit by the film's own fire lights.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import cv2
import moderngl
import numpy as np

from src.core.common import load_config, camera_state, look_matrices, rng
from src.core.scene import paths
from src.rave.preview import VERT, FS_VERT, HASHES, FX_HEAD, _vao, _film_fire_lights
from src.rave.placement import film_camera, project
from src.architecture.city import STRIDE
from .common import all_snippets, SEED_SALT
from .detonations import Horizon

PREVIEWS = paths().previews                       # scenes/<slug>/previews ($SCENE)
MAXL = 192

# ------------------------------------------------------------------------------------------- shaders
GEO_FRAG_HEAD = """
#version 430
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv;
flat in float v_mat; flat in float v_seed; flat in float v_p0; flat in float v_p1;
in float v_depth;
layout(location=0) out vec4 o_color;
uniform float u_time; uniform vec3 u_cam; uniform float u_ambient;
uniform int u_nLights; uniform vec4 u_lightPos[%d]; uniform vec4 u_lightCol[%d];
const vec3 LUMW = vec3(0.2126, 0.7152, 0.0722);
const float AP_START = 600.0, AP_SCALE = 3200.0;
const vec3  AP_COL   = vec3(0.0095, 0.0090, 0.0160);
""" % (MAXL, MAXL) + HASHES

GEO_FRAG_MAIN = """
void main(){
    int mat = int(v_mat + 0.5);
    vec3 N = normalize(v_nrm);
    vec3 albedo = vec3(0.1), emis = vec3(0.0);
    float rough = 0.8, wet = 0.0, thin = 0.0;
    if (mat == 1) { albedo = vec3(0.045,0.045,0.05) * (0.8+0.3*fbm(v_pos.xy*0.02)); wet = 0.3; rough = 0.55; }
    else if (mat == 8) { albedo = vec3(0.10,0.08,0.06); thin = 0.6; }
    else if (mat == 20) {       // city block: stone facade, sparse dim windows
        albedo = vec3(0.11,0.10,0.095) * (0.8 + 0.4*hash21(floor(v_pos.xy/7.0)));
        vec2 cell = vec2(floor(dot(v_pos.xy, vec2(-N.y, N.x)) / 2.7), floor(v_pos.z / 3.25));
        float h = hash21(cell + v_seed*13.0);
        if (abs(N.z) < 0.5 && h > 0.94) emis = vec3(0.9,0.55,0.25) * 0.12 * (h-0.9)*10.0;
        rough = 0.6; wet = 0.25;
    }
    vec3 P = v_pos;
    float depth = v_depth;
    vec3 Vv = normalize(u_cam - P);
    float ndv = max(dot(N, Vv), 0.0);
    float fres = pow(1.0 - ndv, 3.0);
    float horiz = clamp(N.z, 0.0, 1.0);
    float sky = 0.55 + 0.45*N.z;
    vec3 col = albedo * mix(vec3(0.022,0.028,0.046), vec3(0.040,0.047,0.070), sky) * u_ambient;
    vec3 spec = vec3(0.0); vec3 rimAcc = vec3(0.0);
    for (int i=0;i<u_nLights;i++){
        vec3 L = u_lightPos[i].xyz - P;
        float d2 = dot(L,L);
        float r = u_lightPos[i].w;
        int kind = int(u_lightCol[i].w + 0.5);
        if (kind != 2 && d2 > r*r*196.0) continue;
        float d = sqrt(d2);
        L /= d;
        float att = r*r / (d2 + 0.35*r*r);
        if (kind != 2) att *= 1.0 - smoothstep(r*10.0, r*14.0, d);
        else           att = min(att, 0.30);
        %s
        vec3 lc = u_lightCol[i].rgb;
        float ndl_raw = dot(N, L);
        float ndl = max(ndl_raw, 0.0);
        float facade = pow(ndl, 1.7);
        float wrap = max((ndl_raw + 0.30) / 1.30, 0.0); wrap *= wrap;
        float diff = mix(facade, wrap, 0.12 + 0.55*horiz);
        col += albedo * lc * att * diff * mix(1.0, 0.4, thin);
        float back = clamp(dot(L, -Vv)*0.5 + 0.5, 0.0, 1.0);
        float rim = fres * back * clamp(ndl_raw + 0.55, 0.0, 1.0);
        rimAcc += lc * att * (rim * (0.30 + 0.35*wet) + thin * 0.14 * back * back);
        vec3 H = normalize(L + Vv);
        float nh = max(dot(N,H), 0.0);
        float shin = mix(6.0, 120.0, (1.0-rough));
        float s = pow(nh, shin) * (shin+2.0)/16.0;
        spec += lc * att * s * (0.04 + 0.9*wet) * 0.7;
    }
    col += rimAcc * mix(albedo * 2.5, vec3(1.0), 0.35);
    col += spec + emis;
    float ap = 1.0 - exp(-max(depth - AP_START, 0.0) / AP_SCALE);
    col = mix(col, vec3(dot(col, LUMW)), ap * 0.55);
    col = mix(col, AP_COL, ap * 0.45);
    o_color = vec4(col, depth);
}
"""

FX_MAIN = """
void main(){
    int kind = int(v_mat + 0.5);
    %s
    discard;
}
"""

SKY_HEAD = """
#version 430
in vec2 v_uv;
layout(location=0) out vec4 o_color;
uniform mat4 u_invVP; uniform vec3 u_cam; uniform float u_time; uniform float u_far;
uniform vec3 u_skyZenith, u_skyHorizon;
uniform int u_nLights; uniform vec4 u_lightPos[%d]; uniform vec4 u_lightCol[%d];
const float DECK_Z = 620.0;
""" % (MAXL, MAXL) + HASHES + """
vec3 fireLightAt(vec3 P, float minRadius){
    vec3 acc = vec3(0.0);
    for (int i=0;i<u_nLights;i++){
        float r = u_lightPos[i].w;
        int kind = int(u_lightCol[i].w + 0.5);
        if (r < minRadius && kind != 2) continue;
        vec3 L = u_lightPos[i].xyz - P;
        float d2 = dot(L, L);
        acc += u_lightCol[i].rgb * (r*r / (d2 + r*r)) * (kind == 2 ? 1.5 : 1.0);
    }
    return acc;
}
"""
SKY_MAIN = """
vec3 skyColor(vec3 dir){
    float el = clamp(dir.z, -0.05, 1.0);
    float t = pow(1.0 - clamp(el, 0.0, 1.0), 3.0);
    vec3 col = mix(u_skyZenith, u_skyHorizon, t);
    vec2 p = dir.xy / max(dir.z + 0.08, 0.02);
    vec2 q = p*0.9 + vec2(u_time*0.004, 0.0);
    float w1 = fbm(q*0.6 + 3.1);
    float cl = fbm(q*1.1 + vec2(w1*1.6, -w1*0.9) + u_time*0.003);
    float deck = smoothstep(0.38, 0.72, cl);
    float horizonGlow = exp(-max(dir.z,0.0)*6.0);
    vec3 fire = vec3(0.0);
    if (dir.z > 0.01) {
        vec3 Pd = u_cam + dir * ((DECK_Z - u_cam.z) / dir.z);
        fire = fireLightAt(Pd, 60.0) * 0.007;
    }
    vec3 under = mix(vec3(0.022,0.013,0.010), vec3(0.055,0.028,0.017), w1) * (0.35 + 0.65*horizonGlow) + fire * (0.6 + 0.4*w1);
    vec3 dark  = u_skyZenith*0.8;
    col = mix(col, mix(dark, under, 0.55 + 0.45*horizonGlow), deck*0.9);
    col += vec3(0.022,0.012,0.008)*horizonGlow*(1.0-deck);
    %s
    return col;
}
void main(){
    vec4 c = vec4(v_uv*2.0-1.0, 1.0, 1.0); vec4 w = u_invVP * c; vec3 V = normalize(w.xyz / w.w - u_cam);
    o_color = vec4(skyColor(V), u_far);
}
"""

HAZE_HEAD = """
#version 430
in vec2 v_uv;
layout(location=0) out vec4 o_out;
uniform sampler2D t_color;
uniform mat4 u_invVP; uniform vec3 u_cam; uniform vec3 u_fwd; uniform float u_time; uniform float u_far;
uniform float u_hazeDensity, u_hazeFalloff; uniform vec3 u_hazeColor;
float hazeTau(vec3 o, vec3 d, float L){
    float k = u_hazeFalloff; float z0 = max(o.z, 0.0); float dz = d.z;
    if (abs(dz) < 1e-4) return u_hazeDensity * exp(-k*z0) * L;
    float a = exp(-k*z0), b = exp(-k*(z0+dz*L));
    return u_hazeDensity * (a - b) / (k*dz);
}
"""
HAZE_MAIN = """
void main(){
    vec4 src = texture(t_color, v_uv);
    vec4 c = vec4(v_uv*2.0-1.0, 1.0, 1.0); vec4 w = u_invVP * c; vec3 V = normalize(w.xyz / w.w - u_cam);
    float depth = (src.a <= 0.0) ? u_far : src.a;
    float tmax = min(depth / max(dot(V, u_fwd), 1e-3), 12000.0);
    float hazeA = 1.0 - exp(-hazeTau(u_cam, V, tmax));
    vec3 hc = u_hazeColor; float T = 1.0;
    vec3 col = hazeA * hc * 0.55;
    %s
    o_out = vec4(src.rgb * (1.0 - hazeA) + col, src.a);
}
"""


def tonemap(hdr, exposure=1.0):
    x = np.clip(hdr[..., :3] * exposure, 0, None)
    a, b, c, d, e, f = 0.22, 0.30, 0.10, 0.20, 0.01, 0.30
    def H(v):
        return ((v * (a * v + c * b) + d * e) / (v * (a * v + b) + d * f)) - e / f
    y = H(x * 1.6) / H(np.array(6.0))
    y = np.clip(y, 0, 1) ** (1 / 2.2)
    return (y * 255).astype(np.uint8)


# ------------------------------------------------------------------------------------------- GL harness
class Preview:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.ctx = ctx = moderngl.create_context(standalone=True, backend="egl", require=430)
        sn = all_snippets()
        self.prog_geo = ctx.program(vertex_shader=VERT, fragment_shader=GEO_FRAG_HEAD + (GEO_FRAG_MAIN % sn["HL1"]))
        self.prog_fx = ctx.program(vertex_shader=VERT, fragment_shader=FX_HEAD + sn["HF1"] + (FX_MAIN % sn["HF2"]))
        self.prog_sky = ctx.program(vertex_shader=FS_VERT, fragment_shader=SKY_HEAD + sn["HS0"] + sn["HS1"] + (SKY_MAIN % sn["HS2"]))
        self.prog_haze = ctx.program(vertex_shader=FS_VERT, fragment_shader=HAZE_HEAD + sn["HS0"] + (HAZE_MAIN % sn["HV2"]))
        self.vao_sky = ctx.vertex_array(self.prog_sky, [])
        self.vao_haze = ctx.vertex_array(self.prog_haze, [])
        self.tex = ctx.texture((W, H), 4, dtype="f4"); self.tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self.tex2 = ctx.texture((W, H), 4, dtype="f4")
        self.depth = ctx.depth_renderbuffer((W, H))
        self.fbo = ctx.framebuffer(color_attachments=[self.tex], depth_attachment=self.depth)
        self.fbo2 = ctx.framebuffer(color_attachments=[self.tex2])
        self.vbo = ctx.buffer(reserve=1 << 22, dynamic=True)
        self.vao_geo = _vao(ctx, self.prog_geo, self.vbo)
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
            self.vao_geo = _vao(self.ctx, self.prog_geo, self.vbo); self.vao_fx = _vao(self.ctx, self.prog_fx, self.vbo)
        self.vbo.write(verts.tobytes())
        return len(verts)

    @staticmethod
    def _pad(arr, n):
        out = np.zeros((n, 4), np.float32); out[:len(arr)] = arr[:n]; return out.tobytes()

    def _lights(self, p, lights):
        lp, lc = lights; m = min(len(lp), MAXL)
        self._set(p, "u_nLights", m)
        if m:
            self._set(p, "u_lightPos", data=self._pad(lp, MAXL)); self._set(p, "u_lightCol", data=self._pad(lc, MAXL))

    def begin(self, clear=(0.004, 0.0045, 0.011)):
        self.fbo.use()
        self.ctx.viewport = (0, 0, self.W, self.H)
        self.ctx.clear(*clear, 0.0, depth=1.0)

    def sky(self, invVP, cam, time, lights, uni, far, cfg):
        ctx = self.ctx
        ctx.disable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND)
        p = self.prog_sky
        self._set(p, "u_invVP", data=invVP.T.astype(np.float32).tobytes())
        self._set(p, "u_cam", tuple(float(x) for x in cam)); self._set(p, "u_time", float(time)); self._set(p, "u_far", float(far))
        a = cfg["atmosphere"]
        self._set(p, "u_skyZenith", tuple(a["sky_zenith"])); self._set(p, "u_skyHorizon", tuple(a["sky_horizon"]))
        self._lights(p, lights)
        Horizon.apply_uniforms(p, uni)
        self.vao_sky.render(moderngl.TRIANGLES, vertices=3)

    def geometry(self, verts, view, proj, cam, time, lights, ambient=1.0):
        if verts is None or len(verts) == 0:
            return
        ctx = self.ctx
        n = self._upload(verts)
        ctx.enable(moderngl.DEPTH_TEST); ctx.depth_func = "<"; ctx.disable(moderngl.BLEND); ctx.disable(moderngl.CULL_FACE)
        p = self.prog_geo
        self._set(p, "u_view", data=view.T.astype(np.float32).tobytes()); self._set(p, "u_proj", data=proj.T.astype(np.float32).tobytes())
        self._set(p, "u_time", float(time)); self._set(p, "u_cam", tuple(float(x) for x in cam)); self._set(p, "u_ambient", float(ambient))
        self._lights(p, lights)
        self.vao_geo.render(moderngl.TRIANGLES, vertices=n)

    def fx(self, verts, view, proj, time):
        if verts is None or len(verts) == 0:
            return
        ctx = self.ctx
        n = self._upload(verts)
        ctx.enable(moderngl.DEPTH_TEST); ctx.depth_func = "<"
        self.fbo.depth_mask = False
        ctx.enable(moderngl.BLEND); ctx.blend_func = (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ZERO, moderngl.ONE)
        p = self.prog_fx
        self._set(p, "u_view", data=view.T.astype(np.float32).tobytes()); self._set(p, "u_proj", data=proj.T.astype(np.float32).tobytes())
        self._set(p, "u_time", float(time))
        self.vao_fx.render(moderngl.TRIANGLES, vertices=n)
        ctx.disable(moderngl.BLEND)
        self.fbo.depth_mask = True

    def haze(self, invVP, cam, fwd, time, uni, far, cfg):
        ctx = self.ctx
        self.fbo2.use()
        ctx.viewport = (0, 0, self.W, self.H)
        ctx.disable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND)
        p = self.prog_haze
        self.tex.use(0); self._set(p, "t_color", 0)
        a = cfg["atmosphere"]
        self._set(p, "u_invVP", data=invVP.T.astype(np.float32).tobytes())
        self._set(p, "u_cam", tuple(float(x) for x in cam)); self._set(p, "u_fwd", tuple(float(x) for x in fwd))
        self._set(p, "u_time", float(time)); self._set(p, "u_far", float(far))
        self._set(p, "u_hazeDensity", float(a["haze_density"])); self._set(p, "u_hazeFalloff", float(a["haze_height_falloff"]))
        self._set(p, "u_hazeColor", tuple(a["haze_color"]))
        Horizon.apply_uniforms(p, uni)
        self.vao_haze.render(moderngl.TRIANGLES, vertices=3)

    def read(self, second=False):
        t = self.tex2 if second else self.tex
        return np.frombuffer(t.read(), np.float32).reshape(self.H, self.W, 4)[::-1].astype(np.float32)


# ------------------------------------------------------------------------------------------- proxy scene
def _box(cx, cy, z0, w, d, h, mat, seed):
    """Axis-aligned box (6 quads = 12 tris) with outward normals; (36, STRIDE)."""
    x0, x1, y0, y1, z1 = cx - w / 2, cx + w / 2, cy - d / 2, cy + d / 2, z0 + h
    faces = [((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (0, -1, 0)),
             ((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (0, 1, 0)),
             ((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (-1, 0, 0)),
             ((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1), (1, 0, 0)),
             ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (0, 0, 1))]
    V = np.zeros((len(faces) * 6, STRIDE), np.float32)
    k = 0
    for a, b, c, d_, n in faces:
        for p, uv in ((a, (0, 0)), (b, (1, 0)), (c, (1, 1)), (a, (0, 0)), (c, (1, 1)), (d_, (0, 1))):
            V[k, 0:3] = p; V[k, 3:6] = n; V[k, 6:8] = uv; V[k, 8] = mat; V[k, 9] = seed; k += 1
    return V


def proxy_scene(cfg, hz: Horizon):
    """Ground, tower silhouette, far-city band (3-9.5 km) and near blocks (0.9-2.2 km) in the view wedge."""
    r = rng(cfg["seed"], SEED_SALT, 99)
    cam = hz.cam0; yaw = hz.yaw
    fwd = np.array([math.cos(yaw), math.sin(yaw)]); right = np.array([math.sin(yaw), -math.cos(yaw)])
    parts = []
    g = 13000.0
    G = np.array([(cam[0] - g, cam[1] - g, 0), (cam[0] + g, cam[1] - g, 0), (cam[0] + g, cam[1] + g, 0),
                  (cam[0] - g, cam[1] - g, 0), (cam[0] + g, cam[1] + g, 0), (cam[0] - g, cam[1] + g, 0)], np.float32)
    V = np.zeros((6, STRIDE), np.float32); V[:, 0:3] = G; V[:, 5] = 1.0; V[:, 8] = 1.0
    parts.append(V)
    parts.append(_box(0.0, 0.0, 0.0, 40.0, 40.0, 300.0, 8, 0.1))          # tower silhouette proxy
    parts.append(_box(0.0, 0.0, 0.0, 110.0, 110.0, 55.0, 8, 0.2))
    # far-city band: dense boxes, roofline 18-40 m, a few towers (Neuilly / Levallois office slabs)
    for i in range(900):
        d = r.uniform(3000.0, 9500.0)
        sx = r.uniform(-0.15, 1.15)
        p = cam[:2] + fwd * d + right * (sx - 0.5) * 2.0 * hz.tx * d
        w = r.uniform(40.0, 140.0) * (1.0 + d / 6000.0)
        h = r.uniform(16.0, 40.0) if r.random() > 0.06 else r.uniform(60.0, 130.0)
        parts.append(_box(p[0], p[1], 0.0, w, w * r.uniform(0.6, 1.4), h, 20, r.random()))
    # near blocks: Haussmann height, both sides of the frame (should not react to the far flash)
    for i in range(70):
        d = r.uniform(900.0, 2200.0)
        sx = r.choice([r.uniform(-0.05, 0.3), r.uniform(0.7, 1.05)])
        p = cam[:2] + fwd * d + right * (sx - 0.5) * 2.0 * hz.tx * d
        parts.append(_box(p[0], p[1], 0.0, r.uniform(30, 70), r.uniform(30, 70), r.uniform(18, 26), 20, r.random()))
    return np.concatenate(parts)


def film_lights(cfg, hz, t):
    fp, fc = _film_fire_lights(cfg, t)
    fc = fc.copy(); fc[:, :3] *= 0.4                     # the proxy has no SSAO / roads / albedo map: tame the fires
    hp, hc = hz.lights(t)
    return np.concatenate([hp, fp]).astype(np.float32), np.concatenate([hc, fc]).astype(np.float32)


def render_film_frame(pv, cfg, hz, scene, t, with_fx=True, freeze=None):
    cam, view, proj, fwd, right, up = film_camera(cfg, t)
    invVP = np.linalg.inv(proj @ view)
    tl = t if freeze is None else freeze
    lights = film_lights(cfg, hz, t)
    uni = hz.uniforms(t)
    pv.begin()
    pv.sky(invVP, cam["pos"], tl, lights, uni, cam["far"], cfg)
    pv.geometry(scene, view, proj, cam["pos"], tl, lights)
    if with_fx:
        pv.fx(hz.vertices(t, cam["pos"], right, up), view, proj, t)
    pv.haze(invVP, cam["pos"], fwd, t, uni, cam["far"], cfg)
    return pv.read(second=True)


def _label(img, text, y=22, x=8, scale=0.5):
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (235, 235, 235), 1, cv2.LINE_AA)
    return img


def _bgr(rgb8):
    return cv2.cvtColor(rgb8, cv2.COLOR_RGB2BGR)


# ------------------------------------------------------------------------------------------- images
def render_film(out_path: Path, cfg, times=(0.0, 10.267, 11.0, 13.5)):
    W, H = 540, 960
    pv = Preview(W, H)
    hz = Horizon(cfg)
    scene = proxy_scene(cfg, hz)
    tiles, crops = [], []
    for t in times:
        hdr = render_film_frame(pv, cfg, hz, scene, t)
        img = tonemap(hdr)
        s, w = hz.sky_flash(t)
        nl = len(hz.lights(t)[0])
        # zoomed horizon strip (art rows 230-330, full width, x4): the sprites are 12-30 art px tall
        crop = np.repeat(np.repeat(img[230:330], 4, axis=0), 4, axis=1)
        crops.append(_label(crop, f"horizon rows 230-330 x4  t={t:.3f}s", y=20, scale=0.55))
        img = _label(img.copy(), f"t={t:.3f}s  frame {int(round(t*30))}  flash {s:.2f} warmth {w:.2f}  nuke lights {nl}", y=H - 12)
        # mark the reserved text block (rows 1174-1553 of 1920 -> art rows 587-776) and the horizon
        cv2.rectangle(img, (0, 587), (W - 1, 776), (70, 70, 70), 1)
        tiles.append(img)
    sheet = np.concatenate(tiles, axis=1)
    sheet = np.repeat(np.repeat(sheet, 2, axis=0), 2, axis=1)   # x2 nearest: 1080x1920 per tile
    sheet = _label(sheet, "horizon layer -- film camera, proxy scene (ground / tower / far-city band / near blocks), fires + flash light, sky + haze snippets", y=30, scale=0.7)
    strip = np.concatenate(crops, axis=0)                        # 4 x (400 x 2160)
    strip = cv2.resize(strip, (sheet.shape[1], int(strip.shape[0] * sheet.shape[1] / strip.shape[1])), interpolation=cv2.INTER_NEAREST)
    sheet = np.concatenate([sheet, strip], axis=0)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), _bgr(sheet))
    print("[horizon preview] wrote", out_path)
    return hz


def _studio(pv, cfg, hz, verts, lights=None, uni=None, bg=(0.040, 0.030, 0.028), t=0.0, sky=False, dist=100.0):
    """Studio tile: camera at the origin looking +x, quad(s) at x = dist."""
    pos = np.array([0.0, 0.0, 0.0])
    view, proj, fwd, right, up = look_matrices(pos, 0.0, 0.0, math.radians(30.0), 1.0, 0.5, 20000.0)
    invVP = np.linalg.inv(proj @ view)
    lights = lights or (np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32))
    uni = uni or {"u_nuke_flash": (1.0, 0.0, 0.0, 0.0), "u_nNukeGlow": 0, "u_nuke_glow": np.zeros((3, 4), np.float32)}
    pv.begin(clear=bg)
    if sky:
        pv.sky(invVP, pos, t, lights, uni, 20000.0, cfg)
    pv.fx(verts, view, proj, t)
    return pv.read()


def render_sheet(out_path: Path, cfg):
    from .common import facing_quads, oriented_quads, KIND_MUSHROOM, KIND_DOME, KIND_RING
    S = 256
    pv = Preview(S, S)
    hz = Horizon(cfg)
    right = np.array([0.0, -1.0, 0.0]); up = np.array([0.0, 0.0, 1.0])
    rows = []
    # row 1: mushroom maturity 0.05 / 0.25 / 0.55 / 0.95 (young hot -> old cold), boil phase 0.3
    tiles = []
    for m in (0.05, 0.25, 0.55, 0.95):
        h = 40.0
        v = facing_quads(np.array([[100.0, 0.0, -22.0]]), [h * 1.15], [h], right, up, KIND_MUSHROOM, [0.37], [0.3], [1000.0 + m], anchor_bottom=True)
        img = tonemap(_studio(pv, cfg, hz, v), 1.0)
        tiles.append(_label(img, f"49 mushroom  maturity {m:.2f}"))
    rows.append(np.concatenate(tiles, 1))
    # row 2: same old cloud at 4 boil phases (p0 0 / .25 / .5 / .75) -> the slow boil, loop-closed
    tiles = []
    for ph in (0.0, 0.25, 0.5, 0.75):
        v = facing_quads(np.array([[100.0, 0.0, -22.0]]), [46.0], [40.0], right, up, KIND_MUSHROOM, [0.71], [ph], [1000.0 + 0.95], anchor_bottom=True)
        tiles.append(_label(tonemap(_studio(pv, cfg, hz, v)), f"49 boil phase {ph:.2f}"))
    rows.append(np.concatenate(tiles, 1))
    # row 3: dome ages 0.02 (pinpoint) / 0.12 / 0.4 / 0.85
    tiles = []
    for a in (0.02, 0.12, 0.4, 0.85):
        v = facing_quads(np.array([[100.0, 0.0, 6.0]]), [40.0], [40.0], right, up, KIND_DOME, [0.5], [a], [1.0])
        tiles.append(_label(tonemap(_studio(pv, cfg, hz, v, bg=(0.012, 0.010, 0.014))), f"50 dome age {a:.2f}"))
    rows.append(np.concatenate(tiles, 1))
    # row 4: ring (top view) ages 0.05 / 0.35 / 0.7 + the sky glow domes / flash (sky-only tiles)
    tiles = []
    for a in (0.05, 0.35, 0.7):
        v = oriented_quads(np.array([[100.0, 0.0, 0.0]]), np.array([[0.0, -44.0, 0.0]]), np.array([[0.0, 0.0, 44.0]]), KIND_RING, [0.5], [a], [1.0])
        tiles.append(_label(tonemap(_studio(pv, cfg, hz, v, bg=(0.012, 0.010, 0.014)), 2.0), f"51 deck ring age {a:.2f} (x2 exp)"))
    # sky tile: film camera sky only with the glow domes and the flash at its peak, no geometry
    pvs = Preview(S, S * 2)
    cam, view, proj, fwd, right_c, up_c = film_camera(cfg, 10.25)
    invVP = np.linalg.inv(proj @ view)
    pvs.begin(); pvs.sky(invVP, cam["pos"], 10.25, film_lights(cfg, hz, 10.25), hz.uniforms(10.25), cam["far"], cfg)
    skyimg = tonemap(pvs.read())
    skyimg = cv2.resize(skyimg, (S, S), interpolation=cv2.INTER_AREA)
    tiles.append(_label(skyimg, "sky: glow domes + flash peak (sky only)"))
    rows.append(np.concatenate(tiles, 1))
    sheet = np.concatenate(rows, 0)
    sheet = np.repeat(np.repeat(sheet, 2, axis=0), 2, axis=1)
    sheet = _label(sheet, "horizon layer sprite sheet (studio, 40 m quads at 100 m; film sizes are 12-30 art px)", y=24, scale=0.6)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), _bgr(sheet))
    print("[horizon preview] wrote", out_path)


def render_motion(out_path: Path, cfg, times=(0.0, 5.0, 10.0)):
    W, H = 540, 960
    pv = Preview(W, H)
    hz = Horizon(cfg)
    scene = proxy_scene(cfg, hz)
    # crop around the left old cloud: screen x 0.075, base y ~0.30 -> art px
    cx, cy = int(0.075 * W), int(0.30 * H)
    x0, x1, y0, y1 = max(cx - 40, 0), cx + 40, cy - 62, cy + 2
    tiles = []
    frames = {}
    for t in list(times) + [15.0]:
        hdr = render_film_frame(pv, cfg, hz, scene, t, freeze=0.0)       # freeze: fires / legacy sky drift frozen
        frames[t] = hdr
    for t in times:
        crop = tonemap(frames[t][y0:y1, x0:x1])
        crop = np.repeat(np.repeat(crop, 6, axis=0), 6, axis=1)
        tiles.append(_label(crop, f"t={t:.1f}s  (x6)", y=18, scale=0.45))
    d = np.abs(frames[15.0][y0:y1, x0:x1, :3] - frames[0.0][y0:y1, x0:x1, :3]).max()
    diff = tonemap(np.abs(frames[15.0][y0:y1, x0:x1] - frames[0.0][y0:y1, x0:x1]) * 20.0)
    diff = np.repeat(np.repeat(diff, 6, axis=0), 6, axis=1)
    tiles.append(_label(diff, f"|t=15 - t=0| x20  max {d:.2e}", y=18, scale=0.45))
    # right cloud too, at t = 0 / 10
    cx2, cy2 = int(0.84 * W), int(0.30 * H)
    x0, x1, y0, y1 = cx2 - 40, min(cx2 + 40, W), cy2 - 62, cy2 + 2
    for t in (0.0, 10.0):
        crop = tonemap(frames[t][y0:y1, x0:x1]); crop = np.repeat(np.repeat(crop, 6, axis=0), 6, axis=1)
        tiles.append(_label(crop, f"right cloud t={t:.0f}s", y=18, scale=0.45))
    sheet = np.concatenate(tiles, 1)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), _bgr(sheet))
    print(f"[horizon preview] wrote {out_path}   (HDR max |t=15 - t=0| in the crop: {d:.3e})")


def closure_report(cfg):
    hz = Horizon(cfg)
    cam, view, proj, fwd, right, up = film_camera(cfg, 0.0)
    a, b = hz.vertices(0.0, cam["pos"], right, up), hz.vertices(15.0, cam["pos"], right, up)
    out = {"vertices": float(np.abs(a - b).max()) if a.shape == b.shape else float("nan"),
           "n_fx_quads_t0": len(a) // 6, "n_fx_quads_t15": len(b) // 6,
           "lights": abs(len(hz.lights(0.0)[0]) - len(hz.lights(15.0)[0])),
           "sky_flash": max(abs(x - y) for x, y in zip(hz.sky_flash(0.0), hz.sky_flash(15.0)))}
    lf = hz.light_frames()
    out["light_frames"] = (lf[0], lf[-1], len(lf))
    print("[horizon preview] loop closure max|t=15 - t=0|:", out)
    hz.describe()
    # screen positions
    for o in hz.old:
        sx, sy, d = project(cfg, 0.0, [o["pos"] + np.array([0, 0, o["h_m"] * 0.5])])[0]
        print(f"   {o['name']:28s} screen ({sx:.3f}, {sy:.3f}) depth {d:.0f} m  base->top art rows {sy*960 + o['h_px']/2:.0f}->{sy*960 - o['h_px']/2:.0f}")
    f = hz.fresh
    sx, sy, d = project(cfg, 10.27, [f["pos"] + np.array([0, 0, f["h_m"] * 0.4])])[0]
    print(f"   fresh                        screen ({sx:.3f}, {sy:.3f}) depth {d:.0f} m")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", action="store_true"); ap.add_argument("--film", action="store_true"); ap.add_argument("--motion", action="store_true")
    args = ap.parse_args()
    cfg = load_config()
    do_all = not (args.sheet or args.film or args.motion)
    closure_report(cfg)
    if args.sheet or do_all:
        render_sheet(PREVIEWS / "horizon_sheet.png", cfg)
    if args.film or do_all:
        render_film(PREVIEWS / "horizon_film.png", cfg)
    if args.motion or do_all:
        render_motion(PREVIEWS / "horizon_motion.png", cfg)


if __name__ == "__main__":
    main()
