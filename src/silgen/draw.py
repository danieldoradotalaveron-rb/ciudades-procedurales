"""Pixel-space drawing surface of the 2D silhouette generator (elevation view, no perspective)."""
from __future__ import annotations

W, H = 540, 960
BLACK, WHITE = 0, 255
BASE = 776


class DrawWorld:
    """Elevation camera: world (x, y) -> pixels with zoom around (camx, camy). With a Recorder every primitive is also
    painted, with the same rasteriser, on its label canvases."""

    def __init__(self, d, camx, camy, zoom, rec=None):
        self.d = d
        self.cx = camx
        self.cy = camy
        self.z = zoom
        self.rec = rec

    def obj(self, prefix, cls, layer):
        """Starts a new labelled object (no-op without a Recorder)."""
        if self.rec is not None:
            self.rec.begin(prefix, cls, layer)

    def _each(self, c):
        yield self.d, c
        if self.rec is not None:
            yield from self.rec.targets(c)

    def p(self, x, y):
        return (int(round((x - self.cx) * self.z + W / 2)), int(round((y - self.cy) * self.z + H / 2)))

    def poly(self, pts, c=BLACK):
        pts = [self.p(*v) for v in pts]
        for d, fill in self._each(c):
            d.polygon(pts, fill=fill)

    def rect(self, bb, c=BLACK):
        x1, y1, x2, y2 = bb
        x1, y1 = self.p(x1, y1)
        x2, y2 = self.p(x2, y2)
        if x2 >= x1 and y2 >= y1:
            for d, fill in self._each(c):
                d.rectangle((x1, y1, x2, y2), fill=fill)

    def ellipse(self, bb, c=BLACK):
        a, b = self.p(bb[0], bb[1])
        c1, d_ = self.p(bb[2], bb[3])
        if c1 >= a and d_ >= b:
            for d, fill in self._each(c):
                d.ellipse((a, b, c1, d_), fill=fill)

    def line(self, pts, w=3, c=BLACK):
        pts = [self.p(*v) for v in pts]
        width = max(1, int(w * self.z))
        for d, fill in self._each(c):
            d.line(pts, fill=fill, width=width, joint='curve')

    def arc(self, bb, a, b, w=3, c=BLACK):
        p1 = self.p(bb[0], bb[1])
        p2 = self.p(bb[2], bb[3])
        width = max(1, int(w * self.z))
        for d, fill in self._each(c):
            d.arc((*p1, *p2), a, b, fill=fill, width=width)
