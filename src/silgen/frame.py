"""One keyframe: the three camera phases (Establish, Approach, Reveal) and the layer order of a frame."""
from __future__ import annotations

import random

from PIL import Image, ImageDraw

from .buildings import draw_landmark
from .draw import H, W, WHITE, DrawWorld
from .families import horizon_world_y
from .labels import Recorder
from .world import foreground, ground, overlay_scene, sky, skyline

PHASES = [
    {'zoom': 0.73, 'cam_dx': -136, 'cam_y': 465, 't': 0.0, 'label': 'ESTABLISH', 'shot': 'establishing_wide'},
    {'zoom': 0.97, 'cam_dx': 16, 'cam_y': 468, 't': 0.5, 'label': 'APPROACH', 'shot': 'medium_reveal'},
    {'zoom': 1.23, 'cam_dx': 137, 'cam_y': 430, 't': 1.0, 'label': 'REVEAL', 'shot': 'close_climax'},
]


def render(scene: dict, idx: int, rec: Recorder | None = None, phase: dict | None = None) -> tuple[Image.Image, dict]:
    """Binary 'L' image (0 = figure, 255 = ground) of keyframe `idx` (0..2) and its phase. With a Recorder the label
    canvases (instances, classes, layers) are drawn too; call `rec.start_frame()` before each keyframe."""
    ph = phase or PHASES[idx]
    seed = scene['seed']
    r = random.Random(seed + 55)
    im = Image.new('L', (W, H), WHITE)
    d = ImageDraw.Draw(im)
    g = DrawWorld(d, scene['hero_x'] + ph['cam_dx'] * (1 if scene['flip'] == 1 else -1), ph['cam_y'], ph['zoom'], rec)
    sky(g, scene, ph['t'])
    skyline(g, scene, seed)
    g.obj('hero', 'landmark', 'hero')
    draw_landmark(g, scene['hero'], scene['hero_x'], 790, scene['hero_width'], scene['hero_height'], r)
    overlay_scene(g, scene, ph['t'])
    ground(g, scene, r, ph['t'])
    foreground(g, scene, seed, ph['t'])
    if scene['family'] == 'cavern':
        hx = scene['hero_x']
        g.obj('scenery/rock', 'ground', 'scenery')
        g.poly([(-1600, 950), (-1600, 1300), (2000, 1300), (2000, 915), (hx + 390, 950), (hx + 110, 858),
                (hx - 120, 935), (hx - 360, 870)])
    im = im.point(lambda p: 255 if p >= 128 else 0, mode='L')
    return im, ph


def camera_params(scene: dict, idx: int, view: str = 'elevation', phase: dict | None = None) -> dict:
    """Exact camera of keyframe `idx`: the 2D elevation camera, or the perspective one."""
    if view == 'perspective':
        from . import persp
        return persp.camera(phase or persp.PHASES[idx])
    ph = phase or PHASES[idx]
    cam_x = scene['hero_x'] + ph['cam_dx'] * (1 if scene['flip'] == 1 else -1)
    return {'model': 'elevation_2d', 'zoom': ph['zoom'], 'cam_x': cam_x, 'cam_y': ph['cam_y'], 'width': W, 'height': H,
            'world_to_px': 'px = (x - cam_x) * zoom + width / 2; py = (y - cam_y) * zoom + height / 2',
            'horizon_y_px': round((horizon_world_y(scene['family']) - ph['cam_y']) * ph['zoom'] + H / 2, 1)}


def render_view(scene: dict, idx: int, view: str = 'elevation', rec: Recorder | None = None, phase: dict | None = None):
    if view == 'perspective':
        from . import persp
        return persp.render(scene, idx, rec, phase)
    if view != 'elevation':
        raise ValueError(f"view must be 'elevation' or 'perspective', got {view!r}")
    return render(scene, idx, rec, phase)
