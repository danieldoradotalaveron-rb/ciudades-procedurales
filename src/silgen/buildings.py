"""Building and landmark silhouettes, drawn on a DrawWorld in world units (y grows downwards)."""
from __future__ import annotations

import math

from .draw import WHITE


def person(g, x, yb, s, arm=False):
    """A standing figure of height ~s with its feet at (x, yb)."""
    g.ellipse((x - s * 0.12, yb - s, x + s * 0.12, yb - s * 0.78))
    g.poly([(x - s * 0.2, yb), (x - s * 0.15, yb - s * 0.78), (x + s * 0.15, yb - s * 0.78), (x + s * 0.2, yb)])
    if arm:
        g.line([(x + s * 0.12, yb - s * 0.7), (x + s * 0.3, yb - s * 1.15)], max(2, s * 0.08))


def building(g, typ, x, y, w, h, r):
    l = x - w / 2
    rr = x + w / 2
    top = y - h
    if typ == 'tower':
        g.poly([(l, y), (l, top + h * 0.27), (x - w * 0.36, top + h * 0.27), (x - w * 0.36, top + h * 0.14), (x - w * 0.25, top + h * 0.14), (x - w * 0.25, top), (x + w * 0.23, top), (x + w * 0.23, top + h * 0.11), (x + w * 0.36, top + h * 0.11), (x + w * 0.36, y)])
        if r.random() < 0.75:
            g.line([(x, top), (x, top - r.uniform(30, 92))], max(3, w * 0.035))
            g.ellipse((x - 5, top - 60, x + 5, top - 50))
    elif typ == 'brutalist':
        g.poly([(l, y), (l, top + h * 0.26), (x - w * 0.39, top + h * 0.26), (x - w * 0.39, top + h * 0.08), (x - w * 0.14, top + h * 0.08), (x - w * 0.14, top), (x + w * 0.31, top), (x + w * 0.31, top + h * 0.12), (rr, top + h * 0.12), (rr, y)])
        if r.random() < 0.7:
            g.rect((x - w * 0.47, top + h * 0.4, rr + w * 0.09, top + h * 0.52))
    elif typ == 'monolith':
        g.poly([(l, y), (l, top + h * 0.14), (x - w * 0.34, top), (x + w * 0.36, top - h * 0.04), (rr, top + h * 0.2), (rr, y)])
    elif typ == 'ruin':
        n = 8
        pts = [(l, y), (l, top + h * 0.31)]
        for j in range(n):
            xx = l + (j + 1) * w / n
            yy = top + h * r.uniform(0.08, 0.39)
            pts += [(xx - w / n * 0.4, yy + h * 0.09), (xx, yy)]
        pts += [(rr, y)]
        g.poly(pts)
        if w > 50 and r.random() < 0.75:
            for off in [-0.19, 0.19]:
                g.rect((x + w * off - w * 0.065, top + h * 0.58, x + w * off + w * 0.065, top + h * 0.81), WHITE)
    elif typ in ['gothic', 'church', 'cathedral']:
        g.rect((l, top + h * 0.36, rr, y))
        roof = top + h * 0.31
        g.poly([(l - 7, roof + h * 0.08), (x, top + h * 0.16), (rr + 8, roof + h * 0.08)])
        for xx in [x - w * 0.32, x + w * 0.31]:
            tw = w * 0.17
            g.rect((xx - tw, top + h * 0.12, xx + tw, y))
            g.poly([(xx - tw * 1.2, top + h * 0.12), (xx, top - h * 0.28), (xx + tw * 1.2, top + h * 0.12)])
        g.poly([(x - w * 0.075, top + h * 0.42), (x, top + h * 0.27), (x + w * 0.075, top + h * 0.42)])
        if w > 80:
            g.ellipse((x - w * 0.13, top + h * 0.56, x + w * 0.13, top + h * 0.71), WHITE)
    elif typ in ['industrial', 'sawtooth']:
        n = r.randint(3, 5)
        g.rect((l, top + h * 0.3, rr, y))
        if typ == 'sawtooth':
            pts = [(l, top + h * 0.3)]
            for j in range(n):
                bx = l + j * w / n
                pts.extend([(bx + w / n * 0.1, top + h * 0.3), (bx + w / n * 0.33, top + h * 0.04), (bx + w / n * 0.9, top + h * 0.3)])
            pts.append((rr, top + h * 0.3))
            g.poly(pts)
        else:
            g.poly([(l - 10, top + h * 0.31), (x, top + h * 0.1), (rr + 10, top + h * 0.31)])
        for j in range(r.randint(1, 3)):
            xx = l + w * (0.13 + j * 0.31)
            g.rect((xx - w * 0.055, top - h * (0.05 + j * 0.17), xx + w * 0.055, top + h * 0.34))
    elif typ == 'chimney':
        for xx, scale in [(x - w * 0.25, 0.95), (x + w * 0.25, 0.75)]:
            ww = w * 0.18
            g.poly([(xx - ww, y), (xx - ww * 0.82, top + h * (1 - scale)), (xx + ww * 0.72, top + h * (1 - scale)), (xx + ww, y)])
        g.rect((l, top + h * 0.7, rr, y))
    elif typ == 'tank':
        g.rect((l, top + h * 0.37, rr, y))
        g.ellipse((l, top + h * 0.1, rr, top + h * 0.64))
        g.rect((l, top + h * 0.38, rr, y))
    elif typ == 'pagoda':
        g.rect((x - w * 0.33, top + h * 0.18, x + w * 0.33, y))
        n = r.randint(3, 5)
        for j in range(n):
            yy = top + j * h * 0.19
            wid = w * (0.58 - 0.06 * j)
            g.poly([(x - wid, yy + h * 0.09), (x - wid * 0.65, yy), (x + wid * 0.65, yy), (x + wid, yy + h * 0.09), (x, yy + h * 0.16)])
        g.line([(x, top), (x, top - h * 0.17)], 3)
    elif typ == 'dome':
        g.rect((l, top + h * 0.55, rr, y))
        g.ellipse((l, top + h * 0.03, rr, top + h * 1.07))
        g.rect((l, top + h * 0.55, rr, y))
        if r.random() < 0.65:
            g.rect((x - w * 0.06, top - h * 0.13, x + w * 0.06, top + h * 0.3))
    elif typ == 'lighthouse':
        g.poly([(x - w * 0.25, y), (x - w * 0.18, top + h * 0.15), (x + w * 0.18, top + h * 0.15), (x + w * 0.25, y)])
        g.rect((x - w * 0.37, top + h * 0.13, x + w * 0.37, top + h * 0.23))
        g.rect((x - w * 0.22, top - h * 0.05, x + w * 0.22, top + h * 0.14))
        g.poly([(x - w * 0.28, top - h * 0.05), (x, top - h * 0.25), (x + w * 0.28, top - h * 0.05)])
    elif typ == 'house':
        g.rect((l, top + h * 0.3, rr, y))
        g.poly([(l - w * 0.11, top + h * 0.3), (x, top), (rr + w * 0.11, top + h * 0.3)])
        if r.random() < 0.55:
            g.rect((x + w * 0.26, top - h * 0.1, x + w * 0.36, top + h * 0.17))
    elif typ in ['stack', 'terrace']:
        levels = r.randint(3, 6)
        widths = []
        for j in range(levels):
            ww = w * r.uniform(0.48, 0.95)
            shift = r.uniform(-w * 0.14, w * 0.14)
            yy = y - h * j / levels
            g.rect((x + shift - ww / 2, yy - h / levels * 0.9, x + shift + ww / 2, yy))
            if typ == 'stack' and j > 0 and (r.random() < 0.8):
                g.rect((x + shift - ww * 0.6, yy - h / levels * 0.9, x + shift + ww * 0.6, yy - h / levels * 0.79))
    elif typ in ['citadel', 'arcology']:
        g.poly([(l, y), (l, top + h * 0.52), (x - w * 0.4, top + h * 0.52), (x - w * 0.4, top + h * 0.22), (x - w * 0.21, top + h * 0.22), (x - w * 0.21, top + h * 0.07), (x + w * 0.22, top + h * 0.07), (x + w * 0.22, top + h * 0.19), (x + w * 0.41, top + h * 0.19), (x + w * 0.41, top + h * 0.48), (rr, top + h * 0.48), (rr, y)])
        for xx in [x - w * 0.39, x, x + w * 0.39]:
            if typ == 'citadel':
                g.poly([(xx - w * 0.075, top + h * 0.2), (xx, top - h * 0.13), (xx + w * 0.075, top + h * 0.2)])
        if typ == 'arcology':
            g.rect((l - w * 0.12, top + h * 0.52, rr + w * 0.12, top + h * 0.61))
    elif typ in ['antenna', 'pylon']:
        g.poly([(x - w * 0.5, y), (x - w * 0.075, top), (x + w * 0.075, top), (x + w * 0.5, y), (x + w * 0.28, y), (x, y - h * 0.67), (x - w * 0.28, y)])
        for yy in [top + h * 0.26, top + h * 0.52, top + h * 0.72]:
            xx = w * (yy - top) / h * 0.33
            g.line([(x - xx, yy), (x + xx, yy)], max(3, w * 0.06))
        for yy in [top + h * 0.3, top + h * 0.57]:
            g.line([(x - w * 0.34, yy + h * 0.17), (x + w * 0.34, yy - h * 0.17)], max(2, w * 0.035))
        if typ == 'antenna':
            g.line([(x, top), (x, top - h * 0.4)], max(2, w * 0.03))
    elif typ in ['spire', 'crystal']:
        if typ == 'spire':
            g.poly([(l, y), (x - w * 0.19, top + h * 0.42), (x, top - h * 0.29), (x + w * 0.13, top + h * 0.31), (rr, y)])
        else:
            g.poly([(l, y), (x - w * 0.43, top + h * 0.4), (x - w * 0.09, top - h * 0.17), (x + w * 0.21, top + h * 0.08), (rr, top + h * 0.49), (rr, y)])
    elif typ == 'mushroom':
        g.poly([(x - w * 0.21, y), (x - w * 0.12, top + h * 0.37), (x + w * 0.12, top + h * 0.37), (x + w * 0.2, y)])
        g.ellipse((l, top, rr, top + h * 0.66))
        g.rect((l, top + h * 0.36, rr, top + h * 0.5))
    elif typ == 'organic':
        g.poly([(l, y), (x - w * 0.41, top + h * 0.44), (x - w * 0.34, top + h * 0.16), (x, top - h * 0.07), (x + w * 0.34, top + h * 0.2), (rr, top + h * 0.58), (rr, y)])
        for i in range(3):
            xx = x + w * r.uniform(-0.35, 0.35)
            g.line([(xx, top + h * 0.38), (xx + w * r.uniform(-0.3, 0.3), top - h * r.uniform(0.1, 0.35))], max(2, w * 0.07))
    elif typ == 'windmill':
        g.poly([(x - w * 0.19, y), (x - w * 0.12, top + h * 0.17), (x + w * 0.12, top + h * 0.17), (x + w * 0.19, y)])
        ox, oy = (x, top + h * 0.13)
        for a in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
            dx, dy = (math.cos(a), math.sin(a))
            vx, vy = (-dy, dx)
            g.poly([(ox + dx * w * 0.05, oy + dy * w * 0.05), (ox + dx * w * 0.75 + vx * w * 0.07, oy + dy * w * 0.75 + vy * w * 0.07), (ox + dx * w * 0.87 - vx * w * 0.16, oy + dy * w * 0.87 - vy * w * 0.16), (ox, oy)])
    elif typ == 'watchtower':
        g.rect((x - w * 0.19, top + h * 0.26, x + w * 0.19, y))
        g.rect((l, top + h * 0.18, rr, top + h * 0.42))
        g.poly([(l - w * 0.12, top + h * 0.18), (x, top - h * 0.1), (rr + w * 0.12, top + h * 0.18)])
    elif typ == 'saucer':
        g.ellipse((l, top + h * 0.19, rr, top + h * 0.58))
        g.ellipse((x - w * 0.29, top, x + w * 0.29, top + h * 0.55))
        g.rect((x - w * 0.08, top + h * 0.55, x + w * 0.08, y))
    elif typ == 'crane':
        g.poly([(x - w * 0.19, y), (x - w * 0.09, top + h * 0.12), (x + w * 0.09, top + h * 0.12), (x + w * 0.19, y)])
        g.rect((x - w * 0.5, top + h * 0.05, x + w * 0.9, top + h * 0.12))
        g.line([(x, top), (x + w * 0.8, top + h * 0.07)], max(2, w * 0.04))
        g.line([(x, top), (x - w * 0.39, top + h * 0.07)], max(2, w * 0.04))
        g.line([(x + w * 0.65, top + h * 0.1), (x + w * 0.65, top + h * 0.62)], 2)
    elif typ == 'wheel':
        R = w * 0.48
        yc = top + h * 0.5
        g.ellipse((x - R, yc - R, x + R, yc + R))
        g.ellipse((x - R + w * 0.08, yc - R + w * 0.08, x + R - w * 0.08, yc + R - w * 0.08), WHITE)
        for j in range(10):
            a = j * math.pi / 5
            g.line([(x, yc), (x + R * math.cos(a), yc + R * math.sin(a))], max(2, w * 0.026))
        g.line([(x, yc), (x - w * 0.27, y)], max(3, w * 0.045))
        g.line([(x, yc), (x + w * 0.27, y)], max(3, w * 0.045))
    elif typ == 'ship':
        g.poly([(l, y - h * 0.3), (rr, y - h * 0.3), (x + w * 0.32, y), (x - w * 0.35, y)])
        g.rect((x - w * 0.15, top + h * 0.38, x + w * 0.22, y - h * 0.28))
        g.line([(x - w * 0.25, top + h * 0.39), (x - w * 0.25, top - h * 0.28)], 4)
        g.line([(x + w * 0.14, top + h * 0.38), (x + w * 0.14, top - h * 0.03)], 3)
    elif typ == 'collapsed':
        n = 6
        pts = [(l, y), (l, top + h * 0.45)]
        for j in range(n):
            xx = l + (j + 1) * w / n
            yy = top + h * (0.42 + r.uniform(0, 0.3))
            pts += [(xx - w / n * 0.5, yy + h * 0.08), (xx, yy)]
        pts += [(rr, y)]
        g.poly(pts)
        g.poly([(rr - w * 0.1, top + h * 0.5), (rr + w * 0.55, y - h * 0.12), (rr + w * 0.7, y - h * 0.04),
                (rr + w * 0.05, top + h * 0.46)])
        g.poly([(rr, y), (rr + w * 0.25, y - h * 0.1), (rr + w * 0.5, y - h * 0.04), (rr + w * 0.8, y)])
        if w > 50 and r.random() < 0.75:
            for off in [-0.19, 0.19]:
                g.rect((x + w * off - w * 0.065, top + h * 0.7, x + w * off + w * 0.065, top + h * 0.88), WHITE)
    elif typ == 'rubble':
        pts = [(l, y)]
        for j in range(7):
            pts.append((l + (j + 0.5) * w / 7, y - h * r.uniform(0.12, 0.38)))
            pts.append((l + (j + 1) * w / 7, y - h * r.uniform(0.02, 0.15)))
        pts.append((rr, y))
        g.poly(pts)
        for j in range(2):
            xx = x + w * r.uniform(-0.3, 0.3)
            g.line([(xx, y - h * 0.25), (xx + w * r.uniform(-0.15, 0.15), y - h * r.uniform(0.5, 0.7))], max(2, w * 0.025))
    elif typ == 'barricade':
        n = max(3, int(w / 28))
        for j in range(n):
            bw = w / n
            g.rect((l + j * bw + 1, y - h * r.uniform(0.35, 1.0), l + (j + 1) * bw - 1, y))
        g.line([(l, y), (x, y - h * 1.15)], max(2, w * 0.03))
        g.line([(rr, y), (x, y - h * 1.15)], max(2, w * 0.03))
    elif typ == 'crowd':
        for k in range(3):
            s = h * 0.55 * (1 - 0.18 * k)
            yb = y - k * h * 0.28
            for i in range(max(2, int(w / (s * 0.5)))):
                px = l + (i + 0.5 + 0.35 * (k % 2)) * s * 0.5 + r.uniform(-s * 0.08, s * 0.08)
                person(g, px, yb + r.uniform(-s * 0.05, s * 0.05), s * r.uniform(0.85, 1.1), r.random() < 0.15)
    elif typ == 'smoke_column':
        n = max(4, int(h / 55))
        for j in range(n):
            rr_ = w * (0.22 + 0.5 * j / n)
            yy = y - h * j / n
            xx = x + math.sin(j * 0.8 + w) * w * 0.12 * j / n
            g.ellipse((xx - rr_, yy - rr_ * 0.8, xx + rr_, yy + rr_ * 0.8))
    else:
        g.rect((l, top, rr, y))


def draw_landmark(g, typ, x, y, w, h, r):
    if typ == 'tower':
        g.poly([(x - w * 0.25, y), (x - w * 0.06, y - h * 0.9), (x - w * 0.14, y - h * 0.9), (x, y - h * 1.1), (x + w * 0.14, y - h * 0.9), (x + w * 0.06, y - h * 0.9), (x + w * 0.25, y)])
        for yy in [y - h * 0.68, y - h * 0.4]:
            ww = w * (0.15 + 0.12 * (1 - (y - yy) / h))
            g.rect((x - ww * 1.6, yy, x + ww * 1.6, yy + h * 0.035))
        g.line([(x, y - h * 1.1), (x, y - h * 1.23)], 3)
    elif typ == 'cathedral':
        building(g, 'cathedral', x, y, w, h, r)
        g.poly([(x - w * 0.12, y - h * 0.9), (x, y - h * 1.22), (x + w * 0.12, y - h * 0.9)])
    elif typ == 'refinery':
        building(g, 'industrial', x, y, w, h * 0.77, r)
        for dx, sc in [(-0.31, 1.18), (0.05, 1.39), (0.34, 1.04)]:
            xx = x + w * dx
            ww = w * 0.07
            g.poly([(xx - ww, y), (xx - ww * 0.75, y - h * sc), (xx + ww * 0.75, y - h * sc), (xx + ww, y)])
        for yy in [y - h * 0.36, y - h * 0.61]:
            g.line([(x - w * 0.55, yy), (x + w * 0.55, yy)], 8)
    elif typ == 'viaduct' or typ == 'bridge':
        y2 = y - h * 0.42
        g.poly([(x - w * 0.85, y2), (x + w * 0.85, y2 - h * 0.15), (x + w * 0.85, y2 + h * 0.08), (x - w * 0.85, y2 + h * 0.17)])
        for dx in [-0.65, -0.22, 0.25, 0.69]:
            xx = x + w * dx
            g.poly([(xx - w * 0.075, y2), (xx + w * 0.075, y2), (xx + w * 0.13, y), (xx - w * 0.13, y)])
        if typ == 'bridge':
            for xx in [x - w * 0.39, x + w * 0.39]:
                g.rect((xx - w * 0.035, y2 - h * 0.74, xx + w * 0.035, y2))
            for i in range(-5, 6):
                xx = x + i * w * 0.115
                g.line([(xx, y2), (xx, y2 - h * (0.29 + 0.32 * (1 - abs(i) / 6)))], max(2, w * 0.012))
    elif typ == 'orbital':
        building(g, 'dome', x, y, w * 0.55, h * 0.75, r)
        g.ellipse((x - w * 0.85, y - h * 0.98, x + w * 0.85, y - h * 0.14))
        g.ellipse((x - w * 0.74, y - h * 0.88, x + w * 0.74, y - h * 0.24), WHITE)
        g.ellipse((x - w * 0.11, y - h * 0.92, x + w * 0.11, y - h * 0.78))
    elif typ == 'cavegate':
        g.ellipse((x - w * 0.8, y - h * 0.8, x + w * 0.8, y + h * 0.65))
        g.ellipse((x - w * 0.49, y - h * 0.46, x + w * 0.49, y + h * 0.38), WHITE)
        g.rect((x - w * 0.49, y - h * 0.01, x + w * 0.49, y + h * 0.6), WHITE)
        building(g, 'gothic', x, y, w * 0.35, h * 0.6, r)
    elif typ == 'floating':
        for dx, dy, scale in [(-0.35, -0.09, 1.0), (0.31, -0.45, 0.8), (0.04, 0.24, 0.6)]:
            xx = x + w * dx
            yy = y + h * dy
            ww = w * 0.57 * scale
            g.poly([(xx - ww * 0.6, yy - h * 0.3), (xx + ww * 0.6, yy - h * 0.3), (xx + ww * 0.37, yy + h * 0.04), (xx, yy + h * 0.3), (xx - ww * 0.32, yy + h * 0.04)])
            building(g, 'dome', xx, yy - h * 0.29, ww * 0.48, h * 0.5 * scale, r)
    elif typ == 'fallen_bridge':
        y2 = y - h * 0.42
        g.poly([(x - w * 0.85, y2), (x - w * 0.12, y2 - h * 0.02), (x - w * 0.12, y2 + h * 0.1), (x - w * 0.85, y2 + h * 0.15)])
        g.poly([(x + w * 0.85, y2 - h * 0.02), (x + w * 0.1, y - h * 0.08), (x + w * 0.12, y), (x + w * 0.85, y2 + h * 0.12)])
        for dx in [-0.65, -0.3, 0.5, 0.75]:
            xx = x + w * dx
            g.poly([(xx - w * 0.075, y2), (xx + w * 0.075, y2), (xx + w * 0.13, y), (xx - w * 0.13, y)])
        g.rect((x - w * 0.425, y2 - h * 0.74, x - w * 0.355, y2))
        g.poly([(x + w * 0.355, y2), (x + w * 0.355, y2 - h * 0.45), (x + w * 0.42, y2 - h * 0.52), (x + w * 0.425, y2)])
        for i in range(-5, 0):
            xx = x + i * w * 0.115
            g.line([(xx, y2), (xx, y2 - h * (0.29 + 0.32 * (1 - abs(i) / 6)))], max(2, w * 0.012))
        g.line([(x + w * 0.39, y2 - h * 0.5), (x + w * 0.1, y - h * 0.02)], max(2, w * 0.012))
    elif typ in ['collapsed', 'rubble', 'barricade', 'crowd']:
        building(g, typ, x, y, w, h, r)
    elif typ in ['crystal', 'spire', 'dome', 'citadel', 'arcology', 'monolith', 'antenna', 'pylon', 'pagoda', 'stack', 'lighthouse', 'terrace', 'ship', 'mushroom', 'windmill', 'watchtower', 'wheel', 'crane']:
        building(g, typ, x, y, w, h, r)
    else:
        building(g, 'tower', x, y, w, h, r)
