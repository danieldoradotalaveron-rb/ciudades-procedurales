"""World layers of one frame: sky and events, skyline, hero, scenery, ground and foreground."""
from __future__ import annotations

import math
import random

from .buildings import building
from .draw import BASE, WHITE
from .families import FAMILIES
from .labels import LAYERS


def ground(g, scene, r, t):
    family = scene['family']
    horizon = BASE
    if family in ['coastal', 'port', 'fallen_bridges']:
        g.obj('ground/water', 'water', 'ground')
        g.poly([(-1200, 829), (1800, 824), (1800, 1600), (-1200, 1600)])
        for i in range(16):
            xx = r.uniform(-400, 1300)
            yy = r.uniform(800, 900)
            g.line([(xx, yy), (xx + r.uniform(18, 85), yy)], r.randint(1, 5), WHITE)
    elif family == 'floating':
        g.obj('ground/land', 'ground', 'ground')
        for j in range(6):
            xx = j * 260 - 440
            yy = 850 + math.sin(j * 1.9) * 32
            g.poly([(xx - 185, yy), (xx + 150, yy - 45), (xx + 90, yy + 44), (xx - 88, yy + 67)])
    elif family == 'cavern':
        g.obj('ground/land', 'ground', 'ground')
        g.rect((-1800, 886, 1800, 1600))
    elif family == 'ice':
        g.obj('ground/land', 'ground', 'ground')
        pts = [(-1800, 820)]
        xx = -1800
        while xx < 2000:
            pts.append((xx, r.uniform(766, 840)))
            xx += r.uniform(47, 100)
        pts += [(2000, 1600), (-1800, 1600)]
        g.poly(pts)
    elif family in ['cliff', 'ancient', 'volcanic']:
        g.obj('ground/land', 'ground', 'ground')
        pts = [(-1800, 815)]
        xx = -1800
        while xx < 2000:
            pts.append((xx, r.uniform(730, 830)))
            xx += r.randint(90, 170)
        pts.extend([(2000, 1600), (-1800, 1600)])
        g.poly(pts)
    else:
        g.obj('ground/land', 'ground', 'ground')
        g.rect((-1800, 808, 1800, 1600))


def skyline(g, scene, seed):
    r = random.Random(seed)
    fam = scene['family']
    types = FAMILIES[fam]["types"]
    for layer in range(3):
        base = 710 + layer * 53
        x = -1700
        while x < 2000:
            width = r.uniform(46, 155) * (1 if layer == 0 else 1.12 if layer == 1 else 1.27)
            height = r.uniform(80, 280) * (0.69 if layer == 0 else 1.1 if layer == 1 else 1.43)
            typ = r.choice(types)
            if abs(x - scene['hero_x']) < scene['hero_width'] * 0.7 and layer >= 1:
                x += width * 0.85
                continue
            g.obj(f'skyline{layer}/b', 'building', LAYERS[1 + layer])
            building(g, typ, x, base, width, height, r)
            x += width * r.uniform(0.71, 1.18)


def sky(g, scene, t):
    r = random.Random(scene['seed'] + 77)
    fam = scene['family']
    event = scene['event']
    hx = scene['hero_x']
    if event == 'moon_rise':
        mx = hx - 230 + t * 45
        my = 194 - t * 70
        R = 77
        g.obj('sky/moon', 'detail', 'sky')
        g.ellipse((mx - R, my - R, mx + R, my + R))
        g.ellipse((mx - R * 0.75 + 31, my - R * 0.8 - 9, mx + R * 0.85 + 31, my + R * 0.73 - 9), WHITE)
    if event in ['smoke_rise', 'flood_rise', 'dust_storm']:
        for i in range(4 if event == 'smoke_rise' else 6):
            bx = hx + [-235, 120, 385, -490, 40, 580][i]
            by = 395 - i * 40 - t * (80 + i * 12)
            if event == 'smoke_rise':
                g.obj('sky/plume', 'smoke', 'sky')
                for j in range(5):
                    xx = bx + math.sin(j * 0.9 + i * 1.1 + t * 2) * 27
                    yy = by - j * 44
                    rr = 22 + j * 9 + t * 7
                    g.ellipse((xx - rr, yy - rr, xx + rr, yy + rr))
            if event == 'dust_storm':
                g.obj('sky/dust', 'smoke', 'sky')
                for j in range(3):
                    yy = 220 + i * 48 + j * 9 + t * 35
                    xx = bx - 140 + t * 90
                    g.poly([(xx, yy), (xx + 35, yy - 5), (xx + 118, yy + 3), (xx + 145, yy + 8), (xx + 65, yy + 10)])
            if event == 'flood_rise':
                pass
    if event == 'smoke_columns':
        for i in range(3):
            g.obj('sky/column', 'smoke', 'sky')
            building(g, 'smoke_column', hx + (i - 1) * 330 + r.randint(-40, 40), 740, 110 + i % 2 * 40, 400 + t * 180, r)
    if event == 'searchlights':
        for j in range(3):
            xx = hx + (j - 1) * 290
            g.obj('sky/beam', 'detail', 'sky')
            g.poly([(xx, 350), (xx + (j - 1) * 60 + t * 80, 100), (xx + (j - 1) * 60 + t * 80 + 5, 100), (xx + 8, 350)])
    if event == 'drone_swarm':
        for j in range(8):
            xx = hx - 380 + j * 115 + (t - 0.5) * 230
            yy = 220 + j * 73 % 165 + int(math.sin(j + t * 4) * 20)
            s = r.randint(9, 16)
            g.obj('sky/drone', 'vehicle', 'sky')
            g.poly([(xx - s * 1.8, yy), (xx - s * 0.48, yy - s * 0.54), (xx, yy - s * 0.22), (xx + s * 0.48, yy - s * 0.54), (xx + s * 1.8, yy), (xx, yy + s * 0.5)])


def overlay_scene(g, scene, t):
    r = random.Random(scene['seed'] + 99)
    fam = scene['family']
    hx = scene['hero_x']
    if fam in ['industrial', 'port', 'electrical', 'modular', 'highway']:
        for j in range(3):
            xx = hx + j * 290 - 480
            yy = 498 + j * 33
            g.obj('scenery/cable', 'detail', 'scenery')
            g.line([(xx - 280, yy + 10), (xx + 250, yy - 40)], max(3, 9 - j * 2))
    if fam in ['highway', 'vertical_slums', 'surveillance']:
        for j in range(2):
            x0 = hx - 750
            x1 = hx + 880
            yy = 620 + j * 85
            g.obj('scenery/deck', 'building', 'scenery')
            g.poly([(x0, yy), (x1, yy - 18), (x1, yy + 22), (x0, yy + 35)])
            for i in range(14):
                xx = x0 + i * 130
                g.line([(xx, yy + 20), (xx + 25, yy + 170)], max(5, 9 - j * 2))
    if fam == 'cavern':
        g.obj('scenery/ceiling', 'ground', 'scenery')
        g.poly([(-1800, -700), (2100, -700), (2100, 90), (1450, 210), (1230, 45), (1030, 190), (830, 110), (610, 230), (440, 80), (300, 205), (100, 50), (-100, 185), (-340, 75), (-590, 240), (-780, 45), (-1800, 120)])
        for i in range(7):
            xx = hx + (i - 3) * 160
            g.poly([(xx - 70, -100), (xx + 64, -100), (xx, 210 + r.randint(-30, 90))])
    if fam == 'volcanic':
        g.obj('scenery/mountain', 'ground', 'scenery')
        g.poly([(hx - 1040, 735), (hx - 710, 380), (hx - 370, 745)])
        g.obj('scenery/mountain', 'ground', 'scenery')
        g.poly([(hx + 500, 735), (hx + 920, 330), (hx + 1210, 745)])
    if fam == 'cliff':
        g.obj('scenery/cliff', 'ground', 'scenery')
        g.poly([(hx - 1100, 725), (hx - 890, 350), (hx - 690, 445), (hx - 510, 800)])
        g.obj('scenery/cliff', 'ground', 'scenery')
        g.poly([(hx + 560, 780), (hx + 800, 430), (hx + 1040, 510), (hx + 1370, 840)])
    if fam == 'alien':
        for j in range(12):
            xx = hx + (j - 5) * 95
            g.obj('scenery/spike', 'building', 'scenery')
            g.poly([(xx - 23, 840), (xx + 4, 490 - j * 53 % 220), (xx + 27, 840)])
    if fam == 'organic':
        for j in range(9):
            xx = hx - 680 + j * 185
            yy = 710
            rj = 25 + j * 7 % 43
            g.obj('scenery/mushroom', 'building', 'scenery')
            building(g, 'mushroom', xx, yy, 70 + rj, 110 + rj * 2, r)
    if scene['event'] == 'collapse':
        px, py = hx - 340, 760
        a = math.radians(t * 70)
        ca, sa = math.cos(a), math.sin(a)
        g.obj('scenery/slab', 'building', 'scenery')
        g.poly([(px + u * ca - v * sa, py + u * sa + v * ca) for u, v in [(0, 0), (150, 0), (150, -560), (0, -560)]])
        g.obj('scenery/dust', 'smoke', 'scenery')
        for j in range(5):
            rr = 25 + 14 * j + 40 * t
            g.ellipse((px + 60 + j * 55 - rr, py - 20 - rr, px + 60 + j * 55 + rr, py - 20 + rr))
    if fam == 'coastal' and scene['event'] == 'flood_rise':
        for j in range(6):
            xx = hx - 700 + j * 230
            yy = 760 - t * 36 + j % 2 * 9
            g.obj('scenery/flood', 'water', 'scenery')
            g.line([(xx, yy), (xx + 150, yy - 7)], max(3, int(7 + t * 5)))


def foreground(g, scene, seed, t):
    r = random.Random(seed + 412)
    fam = scene['family']
    for side in (-1, 1):
        bx = scene['hero_x'] + side * 650
        for j in range(3):
            x = bx + side * j * 105
            typ = r.choice(FAMILIES[fam]["types"])
            w = r.uniform(100, 190)
            h = r.uniform(180, 420)
            g.obj('foreground/b', 'building', 'foreground')
            building(g, typ, x, 900, w, h, r)
    if fam in ['industrial', 'ruined_europe', 'gothic', 'vertical_slums', 'surveillance', 'cavern']:
        for j in range(3):
            xx = scene['hero_x'] + (j - 1) * 540
            g.obj('foreground/pole', 'detail', 'foreground')
            g.line([(xx, 20), (xx + 80, 940)], r.randint(3, 5))
    if fam in ['coastal', 'port', 'floating']:
        for j in range(4):
            xx = scene['hero_x'] - 700 + j * 440
            g.obj('foreground/rock', 'ground', 'foreground')
            g.poly([(xx - 70, 933), (xx - 5, 832), (xx + 19, 940)])
    if scene['event'] == 'crowd_march' or fam == 'crowd_square':
        g.obj('foreground/crowd', 'people', 'foreground')
        building(g, 'crowd', scene['hero_x'] - 420 + t * 260, 850, 900, 170, r)
