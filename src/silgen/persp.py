"""Perspective variant: an elevated camera over an avenue that converges to a vanishing point.

The elevation recipes are reused as billboards standing on a ground plane: an object at lateral X and depth Z is drawn
with scale f / (Z - cam_z) at the ground row y_h + f * cam_h / (Z - cam_z), where y_h is the horizon row. The kerbs of
the avenue and the rows of buildings along it converge to the vanishing point (W/2, y_h); the hero closes
the avenue. Sky events stay in screen space. Every object has a fixed world position, so its id is stable across keys.
"""
from __future__ import annotations

import random

from PIL import Image, ImageDraw

from .buildings import building, draw_landmark
from .draw import H, W, WHITE, DrawWorld
from .families import FAMILIES
from .labels import Recorder
from .world import sky

F_PX = 560.0
STREET_HALF = 150.0
Z_HERO = 1500.0
Z_NEAR_CUT = 120.0
PHASES = [
    {'cam_z': 0.0, 'cam_h': 520.0, 'horizon_y': 310, 'cam_x': -60.0, 't': 0.0, 'label': 'ESTABLISH', 'shot': 'elevated_wide'},
    {'cam_z': 450.0, 'cam_h': 420.0, 'horizon_y': 300, 'cam_x': 0.0, 't': 0.5, 'label': 'APPROACH', 'shot': 'descending'},
    {'cam_z': 900.0, 'cam_h': 330.0, 'horizon_y': 285, 'cam_x': 80.0, 't': 1.0, 'label': 'REVEAL', 'shot': 'street_level_asym'},
]


class PerspWorld(DrawWorld):
    """A DrawWorld whose mapping is a per-object billboard: local (x, y) with the base at (0, 0) -> pixels."""

    def __init__(self, d, rec=None):
        super().__init__(d, W / 2, H / 2, 1.0, rec)
        self.sx = self.sy = 0.0

    def place(self, sx, sy, s):
        self.sx, self.sy, self.z = sx, sy, s

    def p(self, x, y):
        return (int(round(self.sx + x * self.z)), int(round(self.sy + y * self.z)))


def _layer(z: float) -> str:
    return 'skyline_back' if z > 3000 else 'skyline_mid' if z > 1700 else 'skyline_front'


def layout(scene: dict) -> list[dict]:
    """Fixed 3D objects (lateral X, depth Z, size) of a scene, far to near, deterministic in the scene seed."""
    r = random.Random(scene['seed'] + 201)
    types = FAMILIES[scene['family']]['types']
    items = []
    for side in (-1, 1):
        z = 330.0
        while z < 4400:
            w, h = r.uniform(90, 170), r.uniform(150, 420)
            items.append({'kind': 'b', 'type': r.choice(types), 'X': side * (STREET_HALF + w / 2 + r.uniform(0, 60)),
                          'Z': z, 'w': w, 'h': h})
            z += r.uniform(150, 260)
    x = -1800.0
    while x < 1800:
        w, h = r.uniform(70, 140), r.uniform(120, 300)
        items.append({'kind': 'b', 'type': r.choice(types), 'X': x, 'Z': 5200.0 + r.uniform(-150, 150), 'w': w, 'h': h})
        x += w * r.uniform(0.8, 1.1)
    items.append({'kind': 'hero', 'type': scene['hero'], 'X': scene['flip'] * 40.0, 'Z': Z_HERO,
                  'w': float(scene['hero_width']), 'h': float(scene['hero_height'])})
    if scene['event'] == 'crowd_march' or scene['family'] == 'crowd_square':
        items.append({'kind': 'crowd', 'type': 'crowd', 'X': 0.0, 'Z': 700.0, 'w': 520.0, 'h': 95.0})
    if scene['event'] == 'collapse':
        items.append({'kind': 'b', 'type': 'collapsed', 'X': -scene['flip'] * 330.0, 'Z': 1100.0, 'w': 150.0, 'h': 340.0})
        items.append({'kind': 'dust', 'type': 'smoke_column', 'X': -scene['flip'] * 330.0, 'Z': 1100.0, 'w': 90.0, 'h': 300.0})
    items.sort(key=lambda it: (-it['Z'], it['X']))
    return items


def camera(ph: dict) -> dict:
    return {'model': 'pinhole_billboard', 'f_px': F_PX, 'cam_height': ph['cam_h'], 'horizon_y_px': ph['horizon_y'],
            'cam_x': ph['cam_x'], 'cam_z': ph['cam_z'], 'vanishing_point_px': [W / 2, ph['horizon_y']], 'width': W,
            'height': H, 'street_half_width': STREET_HALF}


def render(scene: dict, idx: int, rec: Recorder | None = None, phase: dict | None = None) -> tuple[Image.Image, dict]:
    ph = phase or PHASES[idx]
    cx = ph['cam_x'] * scene['flip']
    y_h = ph['horizon_y']
    im = Image.new('L', (W, H), WHITE)
    d = ImageDraw.Draw(im)
    screen = DrawWorld(d, W / 2, H / 2, 1.0, rec)                      # identity: sky, horizon and kerbs
    g = PerspWorld(d, rec)
    items = layout(scene)

    def sx_of(X, zc):
        return W / 2 + F_PX * (X - cx) / zc

    hero = next(it for it in items if it['kind'] == 'hero')
    sky(screen, dict(scene, hero_x=int(sx_of(hero['X'], hero['Z'] - ph['cam_z']))), ph['t'])
    k = (H - y_h) / ph['cam_h']
    screen.obj('ground/horizon', 'ground', 'ground')
    screen.rect((-10, y_h, W + 10, y_h + 3))
    for side in (-1, 1):                                                # kerbs converging to the vanishing point
        screen.obj('ground/kerb', 'ground', 'ground')
        screen.poly([(W / 2, y_h), (W / 2 + (side * STREET_HALF - cx) * k, H),
                     (W / 2 + (side * (STREET_HALF + 16) - cx) * k, H)])
    for n, it in enumerate(items):
        zc = it['Z'] - ph['cam_z']
        cls = {'hero': 'landmark', 'crowd': 'people', 'dust': 'smoke'}.get(it['kind'], 'building')
        layer = 'hero' if it['kind'] == 'hero' else 'foreground' if it['kind'] == 'crowd' else _layer(it['Z'])
        g.obj(f"obj/{it['kind']}", cls, layer)
        if rec is not None:
            rec.table[rec.last]['world'] = {k_: round(v, 1) if isinstance(v, float) else v
                                            for k_, v in it.items() if k_ in ('type', 'X', 'Z', 'w', 'h')}
        if zc <= Z_NEAR_CUT:
            continue
        s = F_PX / zc
        g.place(sx_of(it['X'], zc), y_h + F_PX * ph['cam_h'] / zc, s)
        r = random.Random(scene['seed'] * 31 + n)
        if it['kind'] == 'hero':
            draw_landmark(g, it['type'], 0, 0, it['w'], it['h'], r)
        elif it['kind'] == 'dust':
            building(g, 'smoke_column', 0, 0, it['w'], it['h'] * (0.4 + 0.6 * ph['t']), r)
        else:
            building(g, it['type'], 0, 0, it['w'], it['h'], r)
    im = im.point(lambda p: 255 if p >= 128 else 0, mode='L')
    return im, ph
