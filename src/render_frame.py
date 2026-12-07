"""Render one frame of the active scene (PARIS, AFTER THE COLLAPSE by default).

Usage:
  python -m src.render_frame --frame 0 --out previews/f0.png [--stage blocking|lit|final]
"""
from __future__ import annotations

import argparse
import time as _time

import cv2
import numpy as np

from src.core.common import load_config, camera_state, look_matrices
from src.core.scene import add_scene_arg, paths, use_scene_arg
from src.scene.build import static_geometry
from src.architecture.city import load_features
from src.core.ground import ground_map
from src.rendering.renderer import Renderer
from src.smoke.textures import noise3d, blue_noise, profile_sdf
from src.layers import FrameView, layer_names, ordered, REGISTRY
from src.compositor.post import PostPipeline
from src.events import flash_amount, tower_light_level, blackout, flare_light

# light budget (lighting pass cap 192): 65 fires + 1 horizon flash (57 frames) + 1 lightning (7 frames)
# + <= 66 torch cells (the grouped crowd uses 12-48) + 1 flare + 6 convoy + 28 armour + 13 Molotov + 5 press
# + <= 16 rave (8 pool + centre + <= 4 beam hits + tower-link hit + 2 strobes on 6 frames) + <= 6 dieselpunk
# engine lights + <= 4 hero bomber. Over the cap, `_budget_lights` drops the lowest-value sources first, in the
# order of the layers' TRIM ranks (src/layers/builtin.py): hero bomber, dieselpunk engine glows, then torch cells.
MAX_LIGHTS = 192
# spot budget (cap 4), in priority order (layers' SPOTS): drone B searchlight (1), airship (1, the second beam is
# optional), the rave's green cone (1, `rave.spot_mode`), then the tank turret searchlights take whatever is left.
MAX_SPOTS = 4
# the flare is a timeline event, not a layer: its light group sits first
FLARE_PRIORITY = 10
# the effects' lights (scene.json::effects, A22): after the flare, before the layers
EFFECTS_LIGHT_PRIORITY = 15
# the city and the landmark (static_geometry) drawn into the water reflection; layers add their own (Layer.reflect)
REFLECT_CORE = frozenset({"buildings", "far", "glass", "bridges", "terrain", "roads", "parks"})   # + every landmark
_EMPTY4 = np.zeros((0, 4), np.float32)


def _budget_lights(parts, trim_order, cap=MAX_LIGHTS):
    """parts: {name: (pos, col)} in draw order (dict order). If the total exceeds `cap`, lights are removed from
    the tail of the sources named in `trim_order` (first name first) until it fits."""
    total = sum(len(p) for p, _ in parts.values())
    for name in trim_order:
        if total <= cap:
            break
        if name not in parts:
            continue
        p, c = parts[name]
        k = min(len(p), total - cap)
        if k:
            parts[name] = (p[:len(p) - k], c[:len(c) - k])
            total -= k
    return (np.concatenate([p for p, _ in parts.values()]), np.concatenate([c for _, c in parts.values()]))


def composite_volume(hdr, vol, depth_full):
    """Depth-aware upsampling of the half-res volumetric buffer, then composite."""
    H, W = hdr.shape[:2]
    h, w = vol.shape[:2]
    fy, fx = H // h, W // w
    up = np.repeat(np.repeat(vol, fy, axis=0), fx, axis=1)[:H, :W]
    smooth = cv2.resize(vol, (W, H), interpolation=cv2.INTER_LINEAR)
    d_low = cv2.resize(depth_full, (w, h), interpolation=cv2.INTER_NEAREST)
    d_up = cv2.resize(d_low, (W, H), interpolation=cv2.INTER_LINEAR)
    disc = (np.abs(d_up - depth_full) / np.maximum(depth_full, 1.0)) > 0.04
    out = np.where(disc[..., None], up, smooth)
    rgb = hdr[..., :3] * out[..., 3:4] + out[..., :3]
    return rgb, out[..., 3]


def tonemap_preview(hdr, exposure=1.0):
    x = np.clip(hdr[..., :3] * exposure, 0, None)
    a, b, c, d, e = 0.22, 0.30, 0.10, 0.20, 0.01
    f = 0.30
    def H(v):
        return ((v * (a * v + c * b) + d * e) / (v * (a * v + b) + d * f)) - e / f
    y = H(x * 1.6) / H(np.array(6.0))
    y = np.clip(y, 0, 1) ** (1 / 2.2)
    return (y * 255).astype(np.uint8)


class FrameContext:
    """Holds the GL renderer, static geometry and all simulation systems."""

    def __init__(self, cfg: dict, stage="final", res_scale=1.0):
        """res_scale < 1 renders smaller buffers (viewport / class maps for optimisers, e.g. 0.25 -> 270x480)."""
        self.cfg = cfg
        o = cfg["output"]
        self.ss = o["supersample"]
        self.px = int(o.get("pixel_scale", 1))          # output pixels per art pixel
        self.W, self.H = o["width"] // self.px * self.ss, o["height"] // self.px * self.ss
        if res_scale != 1.0:
            self.W, self.H = max(16, int(self.W * res_scale)), max(16, int(self.H * res_scale))
        self.aspect = o["width"] / o["height"]
        self.stage = stage
        t0 = _time.time()
        self.geo = static_geometry(cfg)
        self.feats = load_features()
        cam0, view, proj, fwd, right, up = self.camera(0.0)
        self.cam0, self.fwd0, self.right0, self.up0 = cam0, fwd, right, up
        self._proxies = None
        from src.rendering.effects_runtime import EffectsRuntime
        from src.event_types import has_effects
        self.fx_rt = EffectsRuntime(cfg, self.feats) if has_effects(cfg) else None
        # the layers of the scene (src/layers), built in dependency order
        self.layers = []
        self._by_name = {}
        for name in layer_names(cfg):
            L = REGISTRY[name](self)
            self.layers.append(L)
            self._by_name[name] = L
        self.trim_order = [g for _, g in sorted((rank, g) for L in self.layers for g, rank in L.TRIM.items())]
        from src.architecture.landmarks import buffer_name
        landmark_ids = {buffer_name(lm) for lm in cfg.get("landmarks", [])}
        self.reflect = REFLECT_CORE.union(landmark_ids, {"fx_geometry"}, *(L.reflect for L in self.layers))
        self.r = Renderer(self.W, self.H, o["volumetric_scale"])
        self.r.no_cull |= landmark_ids | {"details", "proxies", "fx_geometry"}
        from src.architecture.city_style import city_style, facade_uniforms
        self.r.style_uniforms = facade_uniforms(city_style(cfg))
        hero = next((lm for lm in cfg.get("landmarks", []) if lm.get("role") == "hero"), {})
        self.r.style_uniforms["u_lmFlood"] = float(hero.get("floodlight", 0.0))
        for k, v in self.geo.items():
            self.r.upload(k, v)
        # the shared ground raster (src/core/ground.py): kerbs / puddles / allees in the G-buffer, the ground
        # fog in the volumetric pass; crowd positions mark the trampled, muddy lawn
        gc = cfg.get("ground", {})
        self.gmap = ground_map(self.feats, cfg["seed"])
        crowds = self.layer("crowds")
        if crowds is not None:
            try:
                self.gmap.set_trample(np.stack([crowds.sys.x0, crowds.sys.y0], 1), radius_m=float(gc.get("trample_radius_m", 6.0)),
                                      strength=float(gc.get("trample_strength", 1.0)))
            except Exception as e:
                print("[ground] trample mask skipped:", e)
        self.r.set_ground_map(self.gmap.texture_rgba(), self.gmap.rect_uniform(),
                              fog_density=float(gc.get("fog_density", 0.03)), fog_wind=cfg["smoke"]["wind"])
        for k, v in ordered(self.layers, "static", "STATIC"):
            self.r.upload(k, v)
        if stage == "viewport":
            # clay / wire / grid only — skip volumetrics, grade, text
            self.r.init_viewport()
            self.postp = self.pix = self.text = None
            self.bake_text = False
        else:
            if stage != "blocking":
                self.r.init_volumetrics(noise3d(), blue_noise(), profile_sdf())
                if cfg.get("atmosphere", {}).get("stack"):
                    from src.rendering.atmosphere_stack import stack_uniforms
                    self.r.atmo_stack = stack_uniforms(cfg)
                self.r.init_fx()
            self.postp = PostPipeline(cfg)
            self.pix, self.text, self.bake_text = self.postp.pix, self.postp.text, self.postp.bake_text
        print(f"[ctx] ready in {_time.time()-t0:.1f}s  ({self.W}x{self.H})")

    def layer(self, name):
        """The built layer `name`, or None if the scene does not have it."""
        return self._by_name.get(name)

    def _uniforms(self, t):
        u = {}
        for L in self.layers:
            u.update(L.uniforms(t))
        return u

    def _upload_dynamic(self, t, view):
        for k, v in ordered(self.layers, "dynamic", "DYNAMIC", t, view):
            self.r.upload(k, v, dynamic=True)
        if self._proxies is not None:
            self.r.upload("proxies", self._proxies, dynamic=True)
        if self.fx_rt is not None and self.fx_rt.has_geometry:
            self.r.upload("fx_geometry", self.fx_rt.geometry(t), dynamic=True)     # A21: pieces of geometry effects

    def set_proxies(self, proxies):
        """Blocking proxies (src/pipeline/proxies.py) drawn from the next frame on; None removes them. Cheap: no
        static rebuild, so an optimiser can move them between renders (key-fit, K1)."""
        from src.pipeline.proxies import proxy_verts
        self._proxies = None if proxies is None else proxy_verts(proxies)
        if self._proxies is None and "proxies" in self.r.vaos:
            self.r.upload("proxies", np.zeros((0, 12), np.float32), dynamic=True)

    def render_classes(self, frame: int, landmark_materials=None):
        """(clay RGB, class map) of a frame in the viewport stage (src/pipeline/classes.py)."""
        from src.pipeline.classes import class_map
        from src.pipeline.masks import focus_materials
        rgb, mat = self.render_viewport(frame, with_material=True)
        return rgb, class_map(mat, focus_materials(self.cfg) if landmark_materials is None else landmark_materials)

    def camera(self, t_norm):
        cam = camera_state(self.cfg, t_norm)
        view, proj, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"],
                                                   self.aspect, cam["near"], cam["far"], roll=cam.get("roll", 0.0))
        return cam, view, proj, fwd, right, up

    def render_final(self, frame: int, with_text=True):
        """Full pipeline -> (1080x1920 RGB uint8, class map, info): `render_aov` (GPU) then `post` (CPU)."""
        aov = self.render_aov(frame)
        img, cls = self.post(aov, with_text=with_text)
        return img, cls, aov["info"]

    def render_aov(self, frame: int):
        """The GPU half: everything `post` needs, as one dict (src/rendering/aov.py stores it).

        Seamless loop: the first `loop_blend_frames` frames are a cross-dissolve (in HDR, before the
        pixel-art stage) between the continuation of the film past its last frame and the opening."""
        hdr, gbuf, info = self.render(frame)
        nb = int(self.cfg["output"].get("loop_blend_frames", 0))
        if 0 < nb and frame < nb:
            n = self.cfg["output"]["frames"]
            hdr2, gbuf2, info2 = self.render(frame + n)
            w = frame / nb
            w = w * w * (3 - 2 * w)
            hdr = hdr * w + hdr2 * (1 - w)
            if info.get("T") is not None:
                info["T"] = info["T"] * w + info2["T"] * (1 - w)
            # geometry classes: take whichever frame is more visible
            if w < 0.5:
                gbuf = gbuf2
        return {"hdr": hdr, "gbuf": gbuf, "T": info.get("T"), "t": info["t"], "frame": frame, "info": info}

    def post(self, aov, with_text=True):
        """The CPU half (src/compositor/post.py)."""
        return self.postp.process(aov, with_text=with_text)

    def render(self, frame: int):
        cfg = self.cfg
        fps = cfg["output"]["fps"]
        t = frame / fps
        t_norm = frame / cfg["output"]["frames"]          # frame N == frame 0 (closed camera path)
        cam, view, proj, fwd, right, up = self.camera(t_norm)
        VP = proj @ view
        invVP = np.linalg.inv(VP)
        tower_light = tower_light_level(t)
        flash = flash_amount(cfg, t)
        black_r, black_lvl = blackout(t)
        extra = {"u_blackR": float(black_r), "u_blackLvl": float(black_lvl)}
        if self.fx_rt is not None:
            extra.update(self.fx_rt.uniforms(t))
        # ---- lights: the flare (timeline), then every layer's groups by priority; the budget trims by TRIM rank
        fp, fc = flare_light(t, cfg["smoke"]["wind"])
        groups = [(FLARE_PRIORITY, -1, "flare", (fp, fc))]
        for i, L in enumerate(self.layers):
            groups += [(L.LIGHTS[k], i, k, v) for k, v in L.lights(t).items()]
        if self.fx_rt is not None:                        # effects' point lights (A22), trimmed after everything else
            groups.append((EFFECTS_LIGHT_PRIORITY, len(self.layers), "effects", self.fx_rt.lights(t)))
        groups.sort(key=lambda x: (x[0], x[1]))
        lights = _budget_lights({k: v for _, _, k, v in groups}, trim_order=self.trim_order + ["effects"])
        U = self._uniforms(t)
        weather, horizon = U.get("weather"), U.get("horizon")
        if self.stage != "blocking":
            sp = [v for _, v in ordered(self.layers, "spots", "SPOTS", t)]
            spots = tuple(np.concatenate(parts)[:MAX_SPOTS] for parts in zip(*sp)) if sp else (_EMPTY4,) * 3
        else:
            spots = (np.zeros((0, 4), np.float32),) * 3
        sky = (cfg["atmosphere"]["sky_zenith"], cfg["atmosphere"]["sky_horizon"])
        r = self.r
        ambient = 6.0 if self.stage == "blocking" else 1.0
        # ---- dynamic geometry
        self._upload_dynamic(t, FrameView(cam["pos"], fwd, right, up))
        # ---- reflection pass (mirrored camera at water level z=0)
        refl = None; reflVP = None
        if self.stage != "blocking":
            mpos = cam["pos"].copy(); mpos[2] = -mpos[2]
            mview, mproj, mfwd, _, _ = look_matrices(mpos, cam["yaw"], -cam["pitch"], cam["vfov"], self.aspect, cam["near"], cam["far"],
                                                     roll=cam.get("roll", 0.0))     # mirrored basis = M.right, M.up: same roll sign
            reflVP = mproj @ mview
            r.gbuffer_pass(r.gb_r, mview, mproj, t, tower_light, mpos,
                           names=self.reflect, extra=extra)
            r.lighting_pass(r.hdr_r, r.gb_r, np.linalg.inv(reflVP), mpos, mfwd, lights, spots, sky, t, cam["far"], ambient, flash=flash,
                            weather=weather, horizon=horizon)
            refl = r.hdr_r
        # ---- main pass
        r.gbuffer_pass(r.gb, view, proj, t, tower_light, cam["pos"], extra=extra)
        r.lighting_pass(r.hdr, r.gb, invVP, cam["pos"], fwd, lights, spots, sky, t, cam["far"], ambient,
                        flash=flash, reflect=refl, reflVP=reflVP, weather=weather, horizon=horizon)
        gbuf = r.read_gbuffer(r.gb)
        if self.stage == "blocking":
            hdr = r.read_hdr(r.hdr)
            return hdr, gbuf, {"cam": cam, "view": view, "proj": proj, "t": t}
        # ---- effect billboards by priority: horizon quads first (farthest, under everything), then flames / wisps /
        # embers / ash, clashes, press, rave glow, hero + weather leaflets, and the RAIN LAST (nearest, drawn on top)
        fx_parts = [v for _, v in ordered(self.layers, "fx", "FX", t, FrameView(cam["pos"], fwd, right, up))]
        r.fx_pass(view, proj, t, np.concatenate(fx_parts) if fx_parts else None)
        # ---- volumetrics (half resolution, depth-aware upsample)
        plumes = U.get("plumes")
        if plumes is None:                                # a scene without the fires layer: no smoke columns
            from types import SimpleNamespace
            from src.smoke.plumes import plume_uniforms
            plumes = plume_uniforms(cfg, SimpleNamespace(large=[]), t)
        lp_all, lc_all = lights
        order = np.argsort(-np.linalg.norm(lc_all[:, :3], axis=1) * lp_all[:, 3])[:16]
        r.volumetric_pass(r.hdr, invVP, cam["pos"], fwd, t, plumes, (lp_all[order], lc_all[order]), spots,
                          cfg["atmosphere"], flash, cfg["smoke"]["density"],
                          rave_beams=U.get("rave_beams"), weather=weather, horizon=horizon)
        hdr = r.read_hdr(r.hdr)
        vol = r.read_vol()
        rgb, T = composite_volume(hdr, vol, hdr[..., 3])
        hdr = np.concatenate([rgb, hdr[..., 3:4]], axis=-1)
        return hdr, gbuf, {"cam": cam, "view": view, "proj": proj, "t": t, "vol": vol, "T": T}

    def render_viewport(self, frame: int, with_material=False):
        """G-buffer of the film camera, shaded as a workbench viewport. Display RGB uint8, no grade.
        with_material: also return the material id per pixel (float32, the G-buffer normal.w) for cheap masks."""
        cfg = self.cfg
        t = frame / cfg["output"]["fps"]
        t_norm = frame / cfg["output"]["frames"]
        cam, view, proj, fwd, right, up = self.camera(t_norm)
        invVP = np.linalg.inv(proj @ view)
        r = self.r
        self._upload_dynamic(t, FrameView(cam["pos"], fwd, right, up, viewport=True))
        # full model: no blackout, no lightning ribbons, no volumetrics
        vextra = {"u_blackR": 1.0e9, "u_blackLvl": 1.0}
        if self.fx_rt is not None:
            vextra.update(self.fx_rt.uniforms(t))
        r.gbuffer_pass(r.gb, view, proj, t, 1.0, cam["pos"], extra=vextra)
        r.viewport_pass(r.hdr, r.gb, invVP, cam["pos"], fwd)
        rgb = np.clip(r.read_hdr(r.hdr)[..., :3], 0.0, 1.0)
        img = (rgb * 255.0 + 0.5).astype(np.uint8)
        if with_material:
            return img, r.read_gbuffer(r.gb)[1][..., 3]
        return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frame", type=int, default=0)
    ap.add_argument("--out", default="previews/frame.png")
    ap.add_argument("--stage", default="final")
    ap.add_argument("--exposure", type=float, default=1.0)
    ap.add_argument("--full", action="store_true", help="also write the supersampled image / class map")
    ap.add_argument("--no-text", action="store_true")
    add_scene_arg(ap)
    args = ap.parse_args()
    use_scene_arg(args)
    cfg = load_config()
    ctx = FrameContext(cfg, stage=args.stage)
    t0 = _time.time()
    o = cfg["output"]
    out = paths().resolve(args.out)                    # relative to scenes/<slug>/
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.stage == "viewport":
        img = ctx.render_viewport(args.frame)
        print(f"[frame] viewport in {_time.time()-t0:.2f}s")
        cv2.imwrite(str(out), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    elif args.stage == "final":
        img, cls, info = ctx.render_final(args.frame, with_text=not args.no_text)
        print(f"[frame] rendered+composited in {_time.time()-t0:.2f}s")
        cv2.imwrite(str(out), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        if args.full:
            cv2.imwrite(str(out.with_name(out.stem + "_classes.png")), (cls.astype(np.uint8) * 32))
    else:
        hdr, gbuf, info = ctx.render(args.frame)
        print(f"[frame] rendered in {_time.time()-t0:.2f}s")
        img = tonemap_preview(hdr, args.exposure)
        if args.full:
            cv2.imwrite(str(out.with_name(out.stem + "_2x.png")), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        img = cv2.resize(img, (o["width"], o["height"]), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(out), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    print("[frame] wrote", out)


if __name__ == "__main__":
    main()
