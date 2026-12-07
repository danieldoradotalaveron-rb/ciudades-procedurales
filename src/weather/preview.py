"""Standalone preview of the weather layer (own EGL context; the project renderer is untouched).

    python -m src.weather.preview                 # all three images
    python -m src.weather.preview --sheet         # previews/weather_sheet.png  (rain parallax, bolt + deck flash, leaflets, landed, loop diff)
    python -m src.weather.preview --film          # previews/weather_film.png   (film camera t = 2.0 / 4.467 strike / 7.5 / 12.0, art px)
    python -m src.weather.preview --motion        # previews/weather_motion.png (t = 7.50 / 7.53 / 7.57 crops + |diff|)

Compiles the real blocks of shader_snippets.glsl under #version 430: [WG1] in a forward-lit program, [WF1] in a
billboard program, [WS0]+[WS1] in a fullscreen sky program (a copy of lighting.frag's skyColor with the
[WS2] call), [WV1]+[WV2] in a fullscreen haze program (compile check + the curtain overlay).
"""
from __future__ import annotations

import argparse
import math
import time as _time
from pathlib import Path

import cv2
import moderngl
import numpy as np

from src.core.common import load_config, camera_state, look_matrices
from src.core.scene import paths
from src.rave.preview import (VERT, FRAG_HEAD, FX_HEAD, FS_VERT, HASHES, MAX_LIGHTS, _vao, tonemap, art_scale,
                              _reference_geometry, _film_fire_lights, _ground, _look_at)
from src.rave.placement import film_camera, project, ground_height
from src.dieselpunk.flights import FlightSystem
from .sky import all_snippets, sky_uniforms
from .rain import Rain
from .lightning import Lightning
from .leaflets import Leaflets
from .common import LightProbe

PREVIEWS = paths().previews                       # scenes/<slug>/previews ($SCENE)

FRAG_MAIN = """
uniform float u_sky_flash;
uniform vec3 u_hazeCol;
uniform float u_hazeK;
void main(){
    int mat = int(v_mat + 0.5);
    vec3 N = normalize(v_nrm);
    vec3 albedo = vec3(0.1), emis = vec3(0.0);
    float rough = 0.8, thin = 0.0, wet = 0.0, ao = 1.0;
    if (mat == 86) { if (weather_material(mat, v_pos, N, v_uv, v_seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard; }
    else if (mat == 1) { albedo = vec3(0.075,0.075,0.08) * (0.8+0.3*fbm(v_pos.xy*0.02)); wet = 0.3; rough = 0.55; }
    else if (mat == 4) { albedo = vec3(0.06,0.08,0.05) * (0.7+0.5*fbm(v_pos.xy*0.03)); wet = 0.3; }
    else if (mat == 8) { albedo = vec3(0.14,0.10,0.075); }
    else { albedo = vec3(0.2); }
    vec3 P = v_pos;
    float sky = 0.55 + 0.45*N.z;
    vec3 col = albedo * mix(vec3(0.030,0.036,0.052), vec3(0.055,0.060,0.078), sky) * u_ambient * ao;
    col += albedo * vec3(0.62,0.72,1.0) * u_sky_flash * 0.08 * sky;          // sheet lightning on upward faces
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
    col += spec + emis;
    float haze = 1.0 - exp(-v_depth * u_hazeK);
    col = mix(col, u_hazeCol, haze * (mat == 86 ? 0.35 : 1.0));
    o_color = vec4(col, v_depth);
    o_mat = vec4(v_mat, thin, 0.0, 1.0);
}
"""

FX_MAIN = """
void main(){
    int kind = int(v_mat + 0.5);
    { vec4 wc; if (weather_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, wc)) { if (wc.a < 0.003) discard; o_color = wc; return; } }
    discard;
}
"""

# fullscreen sky: lighting.frag's skyColor() (deck, fire under-light) + the weather snippet
SKY_HEAD = """
#version 430
in vec2 v_uv;
layout(location=0) out vec4 o_color;
layout(location=1) out vec4 o_mat;
uniform mat4 u_invVP;
uniform vec3 u_cam;
uniform float u_time;
uniform vec3 u_skyZenith, u_skyHorizon;
uniform int u_nLights;
uniform vec4 u_lightPos[%d];
uniform vec4 u_lightCol[%d];
uniform float u_far;
const float DECK_Z = 620.0;
""" % (MAX_LIGHTS, MAX_LIGHTS) + HASHES + """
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
    o_mat = vec4(0.0);
}
"""

# volumetric-style compile check + curtain overlay (reads the colour buffer, writes tex2)
VOL_HEAD = """
#version 430
in vec2 v_uv;
layout(location=0) out vec4 o_vol;
uniform sampler2D t_color;
uniform float u_time;
uniform float u_hazeDensity, u_hazeFalloff;
uniform vec3 u_hazeColor;
uniform float u_far;
"""
VOL_MAIN = """
void main(){
    vec4 src = texture(t_color, v_uv);
    float tmax = (src.a <= 0.0) ? u_far : src.a;
    float hazeA = 1.0 - exp(-u_hazeDensity * tmax * 0.6);
    vec3 hc = u_hazeColor; float T = 1.0 - hazeA;
    vec3 col = vec3(0.0);
    %s
    o_vol = vec4(src.rgb + col, src.a);
}
"""


def _wrap(view, proj):
    return view.T.astype(np.float32).tobytes(), proj.T.astype(np.float32).tobytes()


class PointProbe:
    """Stand-in LightProbe for the studio tiles: a few explicit warm lights."""
    def __init__(self, pos, rad, I):
        self.pos, self.rad, self.I = np.asarray(pos, np.float64).reshape(-1, 3), np.asarray(rad, np.float64), np.asarray(I, np.float64)

    def lights(self, t):
        return self.pos, self.rad, self.I

    def factor(self, P, t, floor=0.0):
        d2 = ((P[:, None, :] - self.pos[None]) ** 2).sum(-1)
        r2 = self.rad[None] ** 2
        return floor + (self.I[None] * r2 / (d2 + r2)).sum(1) * 3.0


class Preview:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.ctx = ctx = moderngl.create_context(standalone=True, backend="egl", require=430)
        sn = all_snippets()
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG_HEAD + sn["WG1"] + FRAG_MAIN)
        self.prog_fx = ctx.program(vertex_shader=VERT, fragment_shader=FX_HEAD + sn["WF1"] + FX_MAIN)
        self.prog_sky = ctx.program(vertex_shader=FS_VERT, fragment_shader=SKY_HEAD + sn["WS0"] + sn["WS1"] + (SKY_MAIN % sn["WS2"]))
        self.prog_vol = ctx.program(vertex_shader=FS_VERT, fragment_shader=VOL_HEAD + sn["WS0"] + sn["WV1"] + (VOL_MAIN % sn["WV2"]))
        self.vao_sky = ctx.vertex_array(self.prog_sky, [])
        self.vao_vol = ctx.vertex_array(self.prog_vol, [])
        self.tex = ctx.texture((W, H), 4, dtype="f4"); self.tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self.tex2 = ctx.texture((W, H), 4, dtype="f4")
        self.tex_mat = ctx.texture((W, H), 4, dtype="f4"); self.tex_mat.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self.depth = ctx.depth_renderbuffer((W, H))
        self.fbo = ctx.framebuffer(color_attachments=[self.tex, self.tex_mat], depth_attachment=self.depth)
        self.fbo2 = ctx.framebuffer(color_attachments=[self.tex2])
        self.vbo = ctx.buffer(reserve=1 << 23, dynamic=True)
        self.vao = _vao(ctx, self.prog, self.vbo)
        self.vao_fx = _vao(ctx, self.prog_fx, self.vbo)
        self.haze = (0.040, 0.036, 0.050)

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
            self.vao = _vao(self.ctx, self.prog, self.vbo); self.vao_fx = _vao(self.ctx, self.prog_fx, self.vbo)
        self.vbo.write(verts.tobytes())
        return len(verts)

    def _pad(self, arr, n):
        out = np.zeros((n, 4), np.float32); out[:len(arr)] = arr[:n]; return out.tobytes()

    def begin(self, viewport=None, clear=(0.004, 0.0045, 0.011)):
        self.fbo.use()
        self.ctx.viewport = viewport or (0, 0, self.W, self.H)
        self.ctx.scissor = viewport
        self.ctx.clear(*clear, 0.0, depth=1.0)
        self.ctx.scissor = None

    def sky(self, invVP, cam, time, lights, flash, far, cfg):
        ctx = self.ctx
        ctx.disable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND)
        p = self.prog_sky
        self._set(p, "u_invVP", data=invVP.T.astype(np.float32).tobytes())
        self._set(p, "u_cam", tuple(float(x) for x in cam)); self._set(p, "u_time", float(time)); self._set(p, "u_far", float(far))
        a = cfg["atmosphere"]
        self._set(p, "u_skyZenith", tuple(a["sky_zenith"])); self._set(p, "u_skyHorizon", tuple(a["sky_horizon"]))
        lp, lc = lights; m = min(len(lp), MAX_LIGHTS)
        self._set(p, "u_nLights", m)
        if m:
            self._set(p, "u_lightPos", data=self._pad(lp, MAX_LIGHTS)); self._set(p, "u_lightCol", data=self._pad(lc, MAX_LIGHTS))
        self._set(p, "u_sky_flash", float(flash)); self._set(p, "u_cloud_drift", float((time / 15.0) % 1.0))
        self.vao_sky.render(moderngl.TRIANGLES, vertices=3)

    def geometry(self, verts, view, proj, cam, time, lights, flash=0.0, ambient=1.0, haze_k=0.00008):
        if verts is None or len(verts) == 0:
            return
        ctx = self.ctx
        n = self._upload(verts)
        ctx.enable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND); ctx.disable(moderngl.CULL_FACE)
        p = self.prog
        v, pr = _wrap(view, proj)
        self._set(p, "u_view", data=v); self._set(p, "u_proj", data=pr)
        self._set(p, "u_time", float(time)); self._set(p, "u_cam", tuple(float(x) for x in cam)); self._set(p, "u_ambient", float(ambient))
        self._set(p, "u_sky_flash", float(flash)); self._set(p, "u_hazeCol", self.haze); self._set(p, "u_hazeK", float(haze_k))
        lp, lc = lights; m = min(len(lp), MAX_LIGHTS)
        self._set(p, "u_nLights", m)
        if m:
            self._set(p, "u_lightPos", data=self._pad(lp, MAX_LIGHTS)); self._set(p, "u_lightCol", data=self._pad(lc, MAX_LIGHTS))
        self._set(p, "u_nSpots", 0)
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
        v, pr = _wrap(view, proj)
        self._set(p, "u_view", data=v); self._set(p, "u_proj", data=pr); self._set(p, "u_time", float(time))
        self.vao_fx.render(moderngl.TRIANGLES, vertices=n)
        ctx.disable(moderngl.BLEND)
        self.fbo.depth_mask = True

    def curtain(self, time, flash, far, cfg, viewport=None):
        """[WV1]/[WV2] overlay: far rain curtains + cold haze flash (tex -> tex2)."""
        ctx = self.ctx
        self.fbo2.use()
        ctx.viewport = viewport or (0, 0, self.W, self.H)
        ctx.disable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND)
        p = self.prog_vol
        self.tex.use(0); self._set(p, "t_color", 0)
        a = cfg["atmosphere"]
        self._set(p, "u_time", float(time)); self._set(p, "u_far", float(far))
        self._set(p, "u_hazeDensity", float(a["haze_density"])); self._set(p, "u_hazeFalloff", float(a["haze_height_falloff"]))
        self._set(p, "u_hazeColor", tuple(a["haze_color"]))
        self._set(p, "u_sky_flash", float(flash)); self._set(p, "u_cloud_drift", float((time / 15.0) % 1.0))
        self.vao_vol.render(moderngl.TRIANGLES, vertices=3)

    def read(self, second=False):
        t = self.tex2 if second else self.tex
        return np.frombuffer(t.read(), np.float32).reshape(self.H, self.W, 4)[::-1].astype(np.float32)

    def read_mat(self):
        return np.rint(np.frombuffer(self.tex_mat.read(), np.float32).reshape(self.H, self.W, 4)[::-1, :, 0]).astype(np.int32)


# ----------------------------------------------------------------------------- checks
def closure_report(scene, cfg=None):
    """Max |vertex(t=15) - vertex(t=0)| per system (CPU side): all must be ~0."""
    cam, view, proj, fwd, right, up = film_camera(scene.cfg, 0.0)
    out = {}
    for name, fn in (("rain", lambda t: scene.rain.vertices(t, cam["pos"], right, fwd, up)),
                     ("leaflets", lambda t: scene.leaflets.vertices(t, right, fwd)),
                     ("bolt", lambda t: scene.lightning.bolt_vertices(t)),
                     ("lights", lambda t: np.concatenate(scene.lightning.lights(t), 1))):
        a, b = fn(0.0), fn(15.0)
        if a.shape != b.shape:
            out[name] = float("nan"); continue
        if not a.size:
            out[name] = 0.0; continue
        # geometry (pos / uv / mat / seed) must close exactly; the light channels follow the film's own fire
        # envelopes (barricade grows 2-5 s, blast decays 12-14.6 s), which the 42-frame loop dissolve covers
        geo = float(np.abs(a[:, :10] - b[:, :10]).max())
        out[name] = geo
        out[name + "_light"] = float(np.abs(a[:, 10:] - b[:, 10:]).max())
    out["sky_flash"] = abs(scene.lightning.sky_flash(0.0) - scene.lightning.sky_flash(15.0))
    print("[weather preview] loop closure max|t=15 - t=0|:", {k: round(v, 5) for k, v in out.items()})
    return out


# ----------------------------------------------------------------------------- scene
class WeatherScene:
    def __init__(self, cfg):
        self.cfg = cfg
        cam0, view, proj, fwd, right, up = film_camera(cfg, 0.0)
        self.cam0 = cam0
        self.flights = FlightSystem(cfg, cam0, fwd, right, up, 9 / 16)
        self.rain = Rain(cfg)
        self.lightning = Lightning(cfg)
        self.leaflets = Leaflets(cfg, self.flights)
        self.refs = _reference_geometry((311.5, -333.0), half=1100.0, step=22.0)

    def lights(self, t):
        fp, fc = _film_fire_lights(self.cfg, t)
        lp, lc = self.lightning.lights(t)
        return np.concatenate([lp, fp]), np.concatenate([lc, fc])


def render_film_frame(pv, scene, t, cfg, rain=True, leaflets=True, freeze=None):
    """freeze: time used for the film's own (non-periodic) fire flicker + the legacy sky drift, for closure checks."""
    cam, view, proj, fwd, right, up = film_camera(cfg, t)
    invVP = np.linalg.inv(proj @ view)
    flash = scene.lightning.sky_flash(t)
    tl = t if freeze is None else freeze
    lights = scene.lights(tl)
    pv.begin()
    pv.sky(invVP, cam["pos"], tl, lights, flash, cam["far"], cfg)
    geo = [scene.refs, scene.lightning.bolt_vertices(t, cam["pos"])]
    pv.geometry(np.concatenate(geo), view, proj, cam["pos"], t, lights, flash)
    fx = []
    if leaflets:
        fx.append(scene.leaflets.vertices(t, right, fwd))
    if rain:
        fx.append(scene.rain.vertices(t, cam["pos"], right, fwd, up))
    if fx:
        pv.fx(np.concatenate(fx), view, proj, t)
    pv.curtain(t, flash, cam["far"], cfg)
    return pv.read(second=True), pv.read_mat()


def render_film(out_path: Path, cfg, times=(2.0, 4.467, 7.5, 12.0)):
    W, H = 1080, 1920
    pv = Preview(W, H)
    scene = WeatherScene(cfg)
    tiles = []
    for t in times:
        t0 = _time.time()
        hdr, mat = render_film_frame(pv, scene, t, cfg)
        small, big = art_scale(hdr, cfg, up=1, mat=mat)       # 540x960 art px
        big = np.ascontiguousarray(big[..., ::-1])
        cv2.putText(big, f"film camera t={t:.3f}s frame {int(round(t*30))}  sky_flash={scene.lightning.sky_flash(t):.2f}  rain+leaflets+bolt",
                    (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1, cv2.LINE_AA)
        tiles.append(big)
        print(f"[weather preview] film t={t:.3f} in {_time.time()-t0:.2f}s")
    grid = np.concatenate([np.concatenate(tiles[:2], axis=1), np.concatenate(tiles[2:], axis=1)], axis=0)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), grid)
    print("[weather preview] wrote", out_path)
    return pv, scene


def render_motion(out_path: Path, cfg, frames=(225, 226, 227), zoom=6, crop=(150, 110)):
    pv = Preview(1080, 1920)
    scene = WeatherScene(cfg)
    strips = []
    centre = np.array([[300.0, -340.0, float(ground_height(300.0, -340.0)) + 60.0]])
    for f in frames:
        t = f / 30.0
        hdr, mat = render_film_frame(pv, scene, t, cfg)
        small, _ = art_scale(hdr, cfg, up=1, mat=mat)
        s = project(cfg, t, centre)[0]
        cx, cy = int(s[0] * small.shape[1]), int(s[1] * small.shape[0])
        cw, ch = crop
        x0 = int(np.clip(cx - cw // 2, 0, small.shape[1] - cw)); y0 = int(np.clip(cy - ch // 2, 0, small.shape[0] - ch))
        c = small[y0:y0 + ch, x0:x0 + cw]
        big = cv2.resize(c, (cw * zoom, ch * zoom), interpolation=cv2.INTER_NEAREST)
        big = np.ascontiguousarray(big[..., ::-1])
        cv2.putText(big, f"frame {f} t={t:.3f}s  ({cw}x{ch} art px x{zoom}) over the Champ de Mars crowd", (10, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
        strips.append(big)
    diff = np.clip(np.abs(strips[2].astype(np.int16) - strips[0].astype(np.int16)) * 4, 0, 255).astype(np.uint8)
    diff[:40] = 0
    cv2.putText(diff, f"|frame {frames[2]} - frame {frames[0]}| x4: rain streaks fall, leaflets tumble / drift", (10, 26),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
    strips.append(diff)
    sep = np.full((strips[0].shape[0], 8, 3), 40, np.uint8)
    img = np.concatenate([strips[0], sep, strips[1], sep, strips[2], sep, strips[3]], axis=1)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), img)
    print("[weather preview] wrote", out_path)


def render_sheet(out_path: Path, cfg, W=1080, H=1920):
    cols, rows = 2, 3
    tw, th = W // cols, H // rows
    pv = Preview(W, H)
    pv.begin()
    scene = WeatherScene(cfg)
    aspect = tw / th
    labels = []

    def tile(i):
        cx, cy = i % cols, i // cols
        return (cx * tw, H - (cy + 1) * th, tw, th)

    def warm(pos, r=12.0, I=2.0):
        return (np.array([[*pos, r]], np.float32), np.array([[1.0 * I, 0.55 * I, 0.2 * I, 0.0]], np.float32))

    # --- 1 rain parallax: a low camera over a wet street, one warm light 35 m ahead
    vp = tile(0); pv.begin(vp)
    C = np.array([300.0, -300.0, float(ground_height(300.0, -300.0))])
    eye = C + np.array([0.0, -40.0, 4.0]); tgt = C + np.array([0.0, 20.0, 6.0])
    view, proj, fwd, right = _look_at(eye, tgt, math.radians(40), aspect, near=0.3, far=400.0)
    up = np.cross(right, fwd)
    lamp = C + np.array([3.0, 0.0, 9.0])
    rain1 = Rain(cfg); rain1.probe = PointProbe([lamp], [14.0], [1.6]); rain1.rain_light = 0.05
    L = warm(lamp, 14.0, 2.5)
    pv.geometry(_ground(C, 120), view, proj, eye, 0.0, L)
    pole = np.zeros((0, 12), np.float32)
    pv.fx(rain1.streak_vertices(0.0, eye, right, fwd, up), view, proj, 0.0)
    labels.append((f"43 rain parallax: {rain1.n} streaks 10-120 m, bright only near the lamp (CPU light factor), wet ground", vp))
    # --- 2/3 bolt + deck flash at t = 4.467 (frame 134) and the cooling frame 135, zoomed on the strike
    for k, (fr, lab) in enumerate(((134, "strike frame: bolt (mat 86) + u_sky_flash 1.0 on the deck"), (135, "next frame: channel cooling, flash 0.42"))):
        vp = tile(1 + k); pv.begin(vp)
        t = fr / 30.0
        ev = scene.lightning.events[0]
        cam = camera_state(cfg, t / 15.0)
        tgt = np.array([ev["xy"][0], ev["xy"][1], 430.0])
        d = tgt - cam["pos"]; yaw = math.atan2(d[1], d[0]); pitch = math.atan2(d[2], math.hypot(d[0], d[1]))
        view, proj, fwd, right, up = look_matrices(cam["pos"], yaw, pitch, math.radians(14), aspect, 2.0, 14000.0)
        invVP = np.linalg.inv(proj @ view)
        flash = scene.lightning.sky_flash(t); lights = scene.lights(t)
        pv.sky(invVP, cam["pos"], t, lights, flash, 14000.0, cfg)
        pv.geometry(np.concatenate([scene.refs, scene.lightning.bolt_vertices(t, cam["pos"])]), view, proj, cam["pos"], t, lights, flash)
        labels.append((f"t={t:.3f}s  {lab}  (14 deg lens towards the strike, 3.2 km)", vp))
    # --- 4 leaflet cloud close: the Champ de Mars field from 90 m, warm light
    vp = tile(3); pv.begin(vp)
    t4 = 7.5
    eye = np.array([300.0, -340.0 - 95.0, 40.0]); tgt = np.array([300.0, -340.0, 55.0])
    view, proj, fwd, right = _look_at(eye, tgt, math.radians(45), aspect, near=0.5, far=2000.0)
    lf = Leaflets(cfg, None)
    lf.probe = PointProbe([[300.0, -300.0, 20.0], [250.0, -360.0, 12.0]], [40.0, 30.0], [1.2, 0.8])
    L = (np.array([[300.0, -300.0, 20.0, 40.0], [250.0, -360.0, 12.0, 30.0]], np.float32), np.array([[2.4, 1.3, 0.5, 0.0], [1.6, 0.9, 0.35, 0.0]], np.float32))
    pv.geometry(np.concatenate([_ground(np.array([300.0, -340.0, float(ground_height(300.0, -340.0))]), 200)]), view, proj, eye, t4, L)
    pv.fx(lf.vertices(t4, right, fwd), view, proj, t4)
    labels.append(("46 leaflets: close field over the crowd (2200, EAST bone / WEST off-white, tumble by p0), fire-lit", vp))
    # --- 5 landed leaflets: low view along an allee near the barricade fire
    vp = tile(4); pv.begin(vp)
    C = np.array([330.0, -330.0, float(ground_height(330.0, -330.0))])
    eye = C + np.array([-30.0, -40.0, 12.0]); tgt = C + np.array([0.0, 10.0, 0.0])
    view, proj, fwd, right = _look_at(eye, tgt, math.radians(42), aspect, near=0.5, far=1500.0)
    lf.probe = PointProbe([[310.0, -290.0, 12.0]], [42.0], [1.3])
    L = warm([310.0, -290.0, 12.0], 42.0, 2.0)
    pv.geometry(_ground(C, 200), view, proj, eye, 0.0, L)
    pv.fx(np.concatenate([lf.landed_vertices(0.0), scene.rain.splash_vertices(0.0)]), view, proj, 0.0)
    labels.append(("47 landed leaflets (2000, 15 % skidding in gusts) + 44 splash rings, lit by the barricade fire", vp))
    img = tonemap(pv.read(), cfg["grading"])
    img = np.ascontiguousarray(img[..., ::-1])
    # --- 6 loop closure: |frame(t=15) - frame(t=0)| of the film view (should be black)
    vp = tile(5)
    pv2 = pv
    a, _ = render_film_frame(pv2, scene, 0.0, cfg, freeze=0.0); b, _ = render_film_frame(pv2, scene, 15.0, cfg, freeze=0.0)
    closure_report(scene)
    sa = art_scale(a, cfg, up=1)[0].astype(np.int16); sb = art_scale(b, cfg, up=1)[0].astype(np.int16)
    dmax = int(np.abs(sa - sb).max())
    diff = np.clip(np.abs(sa - sb) * 8, 0, 255).astype(np.uint8)
    diff = cv2.resize(diff, (tw, th), interpolation=cv2.INTER_AREA)
    x0, y0 = vp[0], H - vp[1] - vp[3]
    img[y0:y0 + th, x0:x0 + tw] = diff[..., ::-1]
    labels.append((f"loop closure: |t=15 - t=0| x8 of the film view (max abs diff {dmax}/255)", vp))
    for label, vp in labels:
        x0, y0 = vp[0], H - vp[1] - vp[3]
        cv2.rectangle(img, (x0, y0), (x0 + tw - 1, y0 + th - 1), (40, 40, 44), 1)
        cv2.putText(img, label, (x0 + 8, y0 + th - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (200, 195, 185), 1, cv2.LINE_AA)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), img)
    print("[weather preview] wrote", out_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--film", action="store_true")
    ap.add_argument("--motion", action="store_true")
    ap.add_argument("--t", type=float, default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    cfg = load_config()
    all_ = not (args.sheet or args.film or args.motion)
    if args.sheet or all_:
        render_sheet(Path(args.out) if (args.out and args.sheet) else PREVIEWS / "weather_sheet.png", cfg)
    if args.film or all_:
        times = (args.t,) * 4 if args.t is not None else (2.0, 4.467, 7.5, 12.0)
        pv, scene = render_film(Path(args.out) if (args.out and args.film) else PREVIEWS / "weather_film.png", cfg, times)
        scene.rain.describe(); scene.lightning.describe(); scene.leaflets.describe()
    if args.motion or all_:
        render_motion(Path(args.out) if (args.out and args.motion) else PREVIEWS / "weather_motion.png", cfg)


if __name__ == "__main__":
    main()
