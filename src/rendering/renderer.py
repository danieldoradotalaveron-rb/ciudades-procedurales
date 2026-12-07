"""moderngl (OpenGL 4.3 / EGL headless) renderer: G-buffer, deferred lighting,
volumetrics, billboard fire, planar reflections. Deterministic per frame."""
from __future__ import annotations

from pathlib import Path

import moderngl
import numpy as np

from src.core.common import ROOT

SHADERS = ROOT / "src" / "shaders"


def _src(name):
    from src.layers.shader_hooks import splice
    return splice(name, (SHADERS / name).read_text())    # plugin layers' GLSL at the //@LIB_* markers


def _pad(arr, n, comps=4):
    out = np.zeros((n, comps), np.float32)
    out[:len(arr)] = arr
    return out.tobytes()


def _vao(ctx, prog, vbo):
    """VAO for the shared 12-float vertex layout, padding attributes the compiler dropped."""
    names = ["in_pos", "in_nrm", "in_uv", "in_mat", "in_seed", "in_p0", "in_p1"]
    sizes = [3, 3, 2, 1, 1, 1, 1]
    fmt, used = [], []
    for n, k in zip(names, sizes):
        if n in prog:
            fmt.append(f"{k}f"); used.append(n)
        else:
            fmt.append(f"{k}x4")
    return ctx.vertex_array(prog, [(vbo, " ".join(fmt), *used)])


def _set(prog, name, value=None, data=None):
    """Set a uniform if the compiler kept it."""
    if name not in prog:
        return
    if data is not None:
        prog[name].write(data)
    elif isinstance(value, np.ndarray):                 # uniform arrays (effects): raw bytes in declaration order
        prog[name].write(np.ascontiguousarray(value).tobytes())
    else:
        prog[name].value = value


class Renderer:
    def __init__(self, W: int, H: int, vol_scale: float = 0.5):
        self.W, self.H = W, H
        # buffers drawn without back-face culling: billboards, open beam boxes, ribbons, the hero bay seen from
        # inside, lattice / generated landmarks (FrameContext adds the scene's landmark ids)
        self.style_uniforms = {}                          # city_style facade uniforms (FrameContext sets them)
        self.no_cull = {"drones", "crowd", "chimneys", "props", "convoy", "armour", "flights", "banners", "press_statue",
                        "press_barricades", "press_props", "press_crowd", "rave", "rave_stage", "dressing", "bolt", "hero"}
        self.ctx = moderngl.create_context(standalone=True, backend="egl", require=430)
        ctx = self.ctx
        ctx.gc_mode = "auto"
        self.prog_g = ctx.program(vertex_shader=_src("gbuffer.vert"), fragment_shader=_src("gbuffer.frag"))
        self.prog_l = ctx.program(vertex_shader=_src("fullscreen.vert"), fragment_shader=_src("lighting.frag"))
        self.prog_v = None
        self.atmo_stack = {}
        self.prog_f = None
        self.vao_fs = ctx.vertex_array(self.prog_l, [])
        self.gb = self._make_gbuffer(W, H)
        self.hdr = self._make_hdr(W, H)
        rw, rh = W // 2, H // 2
        self.gb_r = self._make_gbuffer(rw, rh)
        self.hdr_r = self._make_hdr(rw, rh)
        self.vol = None
        self.vol_scale = vol_scale
        self.vaos = {}
        self.vbos = {}
        self._init_layer_textures()

    # ------------------------------------------------------- layer textures
    # Texture units: 0-3 G-buffer / volumetric inputs, 4 reflection (lighting pass).
    # 5/6 dieselpunk insignia (east/west), 7/8 press (vest / graffiti atlas) -- all G-buffer samplers.
    UNIT_INSIGNIA = {"east": 5, "west": 6}
    UNIT_PRESS = {"t_vest": 7, "t_graffiti": 8}

    def _init_layer_textures(self):
        ctx = self.ctx
        self.layer_tex = []                                   # [(texture, unit, uniform name)]
        try:
            from src.dieselpunk.insignia import insignia_texture
            for key, unit in self.UNIT_INSIGNIA.items():
                img = insignia_texture(0 if key == "east" else 1, 256)[::-1].copy()     # GL row 0 = bottom
                t = ctx.texture((img.shape[1], img.shape[0]), 4, img.tobytes())         # uint8 RGBA, straight alpha
                t.build_mipmaps(); t.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
                t.repeat_x = t.repeat_y = False
                self.layer_tex.append((t, unit, f"t_insignia_{key}"))
        except Exception as e:                                # layer absent: samplers stay unbound (branch unused)
            print("[renderer] insignia textures unavailable:", e)
        try:
            from src.press.textures import load_vest, load_graffiti_atlas
            for name, img in (("t_vest", load_vest()), ("t_graffiti", load_graffiti_atlas())):
                img = np.ascontiguousarray(np.flipud(img))                              # image row 0 = top
                t = ctx.texture((img.shape[1], img.shape[0]), 4, img.tobytes())
                t.filter = (moderngl.LINEAR, moderngl.LINEAR)
                t.repeat_x = t.repeat_y = False
                self.layer_tex.append((t, self.UNIT_PRESS[name], name))
        except Exception as e:
            print("[renderer] press textures unavailable:", e)

    def bind_layer_textures(self, prog):
        for t, unit, name in self.layer_tex:
            t.use(unit); _set(prog, name, unit)

    # ------------------------------------------------------- ground raster (src/core/ground.py)
    UNIT_GROUND_G = 9                # G-buffer pass
    UNIT_GROUND_V = 4                # volumetric pass (0-3 are its own inputs)

    def set_ground_map(self, rgba: np.ndarray, rect, fog_density=0.03, fog_wind=(-0.5, 0.85)):
        """Upload the (h, w, 4) float32 ground raster (d_road, class+width/64, z, trample) as RGBA16F."""
        h, w = rgba.shape[:2]
        if getattr(self, "tex_ground", None) is not None:
            self.tex_ground.release()
        self.tex_ground = self.ctx.texture((w, h), 4, np.ascontiguousarray(rgba, np.float16).tobytes(), dtype="f2")
        self.tex_ground.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.tex_ground.repeat_x = self.tex_ground.repeat_y = False
        self.ground_rect = tuple(float(v) for v in rect)
        self.fog_density = float(fog_density)
        wn = np.asarray(fog_wind, np.float64); wn = wn / (np.linalg.norm(wn) + 1e-9)
        self.fog_wind = (float(wn[0]), float(wn[1]))

    def _bind_ground(self, prog, unit):
        if getattr(self, "tex_ground", None) is None:
            _set(prog, "u_groundRect", (0.0, 0.0, 0.0, 0.0))
            return
        self.tex_ground.use(unit)
        _set(prog, "t_ground", unit)
        _set(prog, "u_groundRect", self.ground_rect)
        _set(prog, "u_fogDensity", self.fog_density)
        _set(prog, "u_fogWind", self.fog_wind)

    # ------------------------------------------------------------------ fbos
    def _make_gbuffer(self, w, h):
        ctx = self.ctx
        tex = [ctx.texture((w, h), 4, dtype="f2") for _ in range(4)]
        for t in tex:
            t.filter = (moderngl.NEAREST, moderngl.NEAREST)
        depth = ctx.depth_texture((w, h))
        fbo = ctx.framebuffer(color_attachments=tex, depth_attachment=depth)
        return {"fbo": fbo, "tex": tex, "depth": depth, "size": (w, h)}

    def _make_hdr(self, w, h):
        t = self.ctx.texture((w, h), 4, dtype="f4")
        t.filter = (moderngl.LINEAR, moderngl.LINEAR)
        return {"fbo": self.ctx.framebuffer(color_attachments=[t]), "tex": t, "size": (w, h)}

    # -------------------------------------------------------------- geometry
    def upload(self, name: str, verts: np.ndarray, dynamic=False):
        verts = np.ascontiguousarray(verts, dtype=np.float32)
        if name in self.vbos:
            vbo = self.vbos[name]
            if vbo.size >= verts.nbytes and dynamic:
                vbo.write(verts.tobytes())
                self.vaos[name] = (self.vaos[name][0], len(verts))
                return
            vbo.release()
        vbo = self.ctx.buffer(verts.tobytes() if len(verts) else b"\0" * 48, dynamic=dynamic)
        self.vbos[name] = vbo
        vao = _vao(self.ctx, self.prog_g, vbo)
        self.vaos[name] = (vao, len(verts))

    # ----------------------------------------------------------------- passes
    def gbuffer_pass(self, gb, view, proj, time, tower_light, cam, names=None, extra=None):
        ctx = self.ctx
        fbo = gb["fbo"]
        fbo.use()
        ctx.viewport = (0, 0, *gb["size"])
        ctx.clear(0.0, 0.0, 0.0, 0.0, depth=1.0)
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.BLEND)
        ctx.enable(moderngl.CULL_FACE)
        ctx.cull_face = "back"
        p = self.prog_g
        _set(p, "u_view", data=view.T.astype(np.float32).tobytes())
        _set(p, "u_proj", data=proj.T.astype(np.float32).tobytes())
        _set(p, "u_time", float(time))
        _set(p, "u_tower_light", float(tower_light))
        _set(p, "u_cam", tuple(float(x) for x in cam))
        for k, v in {**self.style_uniforms, **(extra or {})}.items():
            _set(p, k, v)
        self.bind_layer_textures(p)
        self._bind_ground(p, self.UNIT_GROUND_G)
        for name, (vao, n) in self.vaos.items():
            if names is not None and name not in names:
                continue
            if n == 0:
                continue
            if name in self.no_cull:
                ctx.disable(moderngl.CULL_FACE)
            else:
                ctx.enable(moderngl.CULL_FACE)
            vao.render(moderngl.TRIANGLES, vertices=n)
        ctx.disable(moderngl.CULL_FACE)

    # ------------------------------------------------------------ layer uniforms (weather sky / horizon flash)
    _WEATHER_OFF = {"u_sky_flash": 0.0, "u_cloud_drift": 0.0}
    _HORIZON_OFF = {"u_nuke_flash": (1.0, 0.0, 0.0, 0.0), "u_nNukeGlow": 0, "u_nuke_glow": np.zeros((3, 4), np.float32)}

    def _set_layer_uniforms(self, p, weather=None, horizon=None):
        for k, v in (weather or self._WEATHER_OFF).items():
            _set(p, k, float(v))
        for k, v in (horizon or self._HORIZON_OFF).items():
            if isinstance(v, np.ndarray):
                _set(p, k, data=np.ascontiguousarray(v, np.float32).tobytes())
            else:
                _set(p, k, v)

    def lighting_pass(self, hdr, gb, invVP, cam, fwd, lights, spots, sky, time, far, ambient=1.0,
                      flash=0.0, reflect=None, reflVP=None, ssao=1.0, weather=None, horizon=None):
        ctx = self.ctx
        hdr["fbo"].use()
        ctx.viewport = (0, 0, *hdr["size"])
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.BLEND)
        p = self.prog_l
        for i, t in enumerate(gb["tex"]):
            t.use(i)
        _set(p, "t_albedo", 0); _set(p, "t_normal", 1); _set(p, "t_emis", 2); _set(p, "t_misc", 3)
        if reflect is not None:
            reflect["tex"].use(4)
            _set(p, "t_reflect", 4)
            _set(p, "u_hasReflect", 1)
            _set(p, "u_reflVP", data=reflVP.T.astype(np.float32).tobytes())
        else:
            _set(p, "u_hasReflect", 0)
        _set(p, "u_invVP", data=invVP.T.astype(np.float32).tobytes())
        _set(p, "u_VP", data=np.linalg.inv(invVP).T.astype(np.float32).tobytes())     # SSAO re-projection
        _set(p, "u_ssao", float(ssao))
        _set(p, "u_cam", tuple(float(x) for x in cam))
        _set(p, "u_fwd", tuple(float(x) for x in fwd))
        _set(p, "u_time", float(time))
        _set(p, "u_far", float(far))
        _set(p, "u_ambient", float(ambient))
        _set(p, "u_flash", float(flash))
        self._set_layer_uniforms(p, weather, horizon)
        lp, lc = lights
        n = min(len(lp), 192)
        _set(p, "u_nLights", n)
        if n:
            _set(p, "u_lightPos", data=_pad(lp[:n], 192))
            _set(p, "u_lightCol", data=_pad(lc[:n], 192))
        sp, sd, sc = spots
        m = min(len(sp), 4)
        _set(p, "u_nSpots", m)
        if m:
            _set(p, "u_spotPos", data=_pad(sp[:m], 4))
            _set(p, "u_spotDir", data=_pad(sd[:m], 4))
            _set(p, "u_spotCol", data=_pad(sc[:m], 4))
        _set(p, "u_skyZenith", tuple(sky[0]))
        _set(p, "u_skyHorizon", tuple(sky[1]))
        self.vao_fs.render(moderngl.TRIANGLES, vertices=3)

    # ------------------------------------------------- workbench viewport (story)
    def init_viewport(self):
        ctx = self.ctx
        self.prog_vp = ctx.program(vertex_shader=_src("fullscreen.vert"), fragment_shader=_src("viewport.frag"))
        self.vao_vp = ctx.vertex_array(self.prog_vp, [])

    def viewport_pass(self, hdr, gb, invVP, cam, fwd):
        """Clay + thin geometric wire + faint ground grid. One fullscreen pass over the G-buffer."""
        ctx = self.ctx
        hdr["fbo"].use()
        ctx.viewport = (0, 0, *hdr["size"])
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.BLEND)
        p = self.prog_vp
        gb["tex"][1].use(1)
        gb["tex"][2].use(2)
        _set(p, "t_normal", 1)
        _set(p, "t_emis", 2)
        _set(p, "u_invVP", data=invVP.T.astype(np.float32).tobytes())
        _set(p, "u_cam", tuple(float(x) for x in cam))
        _set(p, "u_fwd", tuple(float(x) for x in fwd))
        self.vao_vp.render(moderngl.TRIANGLES, vertices=3)

    # ------------------------------------------------------------------- fx
    def init_fx(self):
        ctx = self.ctx
        self.prog_fx = ctx.program(vertex_shader=_src("gbuffer.vert"), fragment_shader=_src("billboard.frag"))
        self.fx_fbo = ctx.framebuffer(color_attachments=[self.hdr["tex"]], depth_attachment=self.gb["depth"])
        self.fx_vbo = None

    def fx_pass(self, view, proj, time, verts):
        if verts is None or len(verts) == 0:
            return
        ctx = self.ctx
        verts = np.ascontiguousarray(verts, np.float32)
        if self.fx_vbo is None or self.fx_vbo.size < verts.nbytes:
            if self.fx_vbo is not None:
                self.fx_vbo.release()
            self.fx_vbo = ctx.buffer(reserve=max(verts.nbytes, 1 << 20), dynamic=True)
            self.fx_vao = _vao(ctx, self.prog_fx, self.fx_vbo)
        self.fx_vbo.write(verts.tobytes())
        self.fx_fbo.use()
        ctx.viewport = (0, 0, self.W, self.H)
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.depth_func = "<"
        self.fx_fbo.depth_mask = False
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ZERO, moderngl.ONE)
        ctx.disable(moderngl.CULL_FACE)
        p = self.prog_fx
        _set(p, "u_view", data=view.T.astype(np.float32).tobytes())
        _set(p, "u_proj", data=proj.T.astype(np.float32).tobytes())
        _set(p, "u_time", float(time))
        self.fx_vao.render(moderngl.TRIANGLES, vertices=len(verts))
        ctx.disable(moderngl.BLEND)
        self.fx_fbo.depth_mask = True

    # ------------------------------------------------------------ volumetrics
    def init_volumetrics(self, noise3d, blue, profile_sdf):
        ctx = self.ctx
        self.prog_v = ctx.program(vertex_shader=_src("fullscreen.vert"), fragment_shader=_src("volumetric.frag"))
        self.vao_v = ctx.vertex_array(self.prog_v, [])
        n = noise3d.shape[0]
        self.tex_noise = ctx.texture3d((n, n, n), 2, np.ascontiguousarray(noise3d, np.float16).tobytes(), dtype="f2")
        self.tex_noise.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.tex_noise.repeat_x = self.tex_noise.repeat_y = self.tex_noise.repeat_z = True
        self.tex_blue = ctx.texture(blue.shape[::-1], 1, np.ascontiguousarray(blue, np.float32).tobytes(), dtype="f4")
        self.tex_blue.repeat_x = self.tex_blue.repeat_y = True
        self.tex_blue.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self.tex_profile = ctx.texture(profile_sdf.shape[::-1], 1, np.ascontiguousarray(profile_sdf, np.float32).tobytes(), dtype="f4")
        self.tex_profile.filter = (moderngl.LINEAR, moderngl.LINEAR)
        vw, vh = int(self.W * self.vol_scale), int(self.H * self.vol_scale)
        self.vol = self._make_hdr(vw, vh)

    def volumetric_pass(self, hdr_in, invVP, cam, fwd, time, plumes, lights, spots, atmos, flash, density,
                        rave_beams=None, weather=None, horizon=None):
        ctx = self.ctx
        self.vol["fbo"].use()
        ctx.viewport = (0, 0, *self.vol["size"])
        ctx.disable(moderngl.DEPTH_TEST); ctx.disable(moderngl.BLEND)
        p = self.prog_v
        hdr_in["tex"].use(0); self.tex_noise.use(1); self.tex_profile.use(2); self.tex_blue.use(3)
        _set(p, "t_depth", 0); _set(p, "t_noise", 1); _set(p, "t_profile", 2); _set(p, "t_blue", 3)
        self._bind_ground(p, self.UNIT_GROUND_V)
        _set(p, "u_invVP", data=invVP.T.astype(np.float32).tobytes())
        _set(p, "u_cam", tuple(float(x) for x in cam))
        _set(p, "u_fwd", tuple(float(x) for x in fwd))
        _set(p, "u_time", float(time))
        _set(p, "u_res", tuple(float(x) for x in self.vol["size"]))
        pos, par, prof, fire, wind = plumes
        n = min(len(pos), 6)
        _set(p, "u_nPlumes", n)
        if n:
            _set(p, "u_plumePos", data=_pad(pos[:n], 6)); _set(p, "u_plumeParam", data=_pad(par[:n], 6))
            _set(p, "u_plumeProfile", data=_pad(prof[:n], 6)); _set(p, "u_plumeFire", data=_pad(fire[:n], 6))
        _set(p, "u_wind", tuple(float(x) for x in wind))
        _set(p, "u_density", float(density))
        lp, lc = lights
        m = min(len(lp), 16)
        _set(p, "u_nLights", m)
        if m:
            _set(p, "u_lightPos", data=_pad(lp[:m], 16)); _set(p, "u_lightCol", data=_pad(lc[:m], 16))
        sp, sd, sc = spots
        k = min(len(sp), 4)
        _set(p, "u_nSpots", k)
        if k:
            _set(p, "u_spotPos", data=_pad(sp[:k], 4)); _set(p, "u_spotDir", data=_pad(sd[:k], 4)); _set(p, "u_spotCol", data=_pad(sc[:k], 4))
        # rave laser beams: analytic green in-scatter along the ray (src/rave/shader_snippets.glsl [V2])
        if rave_beams is not None:
            a, b, nb = rave_beams
            _set(p, "u_nRaveBeams", int(nb))
            if nb:
                _set(p, "u_raveBeamA", data=np.ascontiguousarray(a, np.float32).tobytes())
                _set(p, "u_raveBeamB", data=np.ascontiguousarray(b, np.float32).tobytes())
            _set(p, "u_raveCol", (0.10, 1.00, 0.25)); _set(p, "u_raveScatter", 1.0)
        else:
            _set(p, "u_nRaveBeams", 0)
        _set(p, "u_hazeDensity", float(atmos["haze_density"]))
        _set(p, "u_hazeFalloff", float(atmos["haze_height_falloff"]))
        _set(p, "u_hazeColor", tuple(atmos["haze_color"]))
        _set(p, "u_flash", float(flash))
        for k_, v_ in self.atmo_stack.items():            # atmosphere.stack (A13); empty: u_nAtm stays 0
            _set(p, k_, v_)
        self._set_layer_uniforms(p, weather, horizon)
        self.vao_v.render(moderngl.TRIANGLES, vertices=3)

    def read_vol(self):
        w, h = self.vol["size"]
        return self.read_tex(self.vol["tex"], w, h, 4, "f4")

    # --------------------------------------------------------------- readback
    def read_tex(self, tex, w, h, comps=4, dtype="f4"):
        data = tex.read()
        arr = np.frombuffer(data, dtype=np.float16 if dtype == "f2" else np.float32)
        arr = arr.reshape(h, w, comps)[::-1]
        return arr.astype(np.float32)

    def read_gbuffer(self, gb):
        w, h = gb["size"]
        return [self.read_tex(t, w, h, 4, "f2") for t in gb["tex"]]

    def read_hdr(self, hdr):
        w, h = hdr["size"]
        return self.read_tex(hdr["tex"], w, h, 4, "f4")
