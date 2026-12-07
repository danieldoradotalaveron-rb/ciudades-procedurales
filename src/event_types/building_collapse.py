"""building_collapse: the buildings nearest a point come down (reference registered event type, A14).

    {"id": "fall_1", "type": "building_collapse", "t_s": 6.0, "at": {"xy": [x, y]},
     "max": 1, "radius_m": 60, "dur_s": 4.0, "chunk_m": 6.0, "toward": [x, y], "shake": 1.0, "flash": 0.15}

Expands to the `collapse` effect on the buildings (geometry, roar), a `tremor` around them (shake, dust, camera
tremble, rumble) and, with flash > 0, a short sky flash.
"""
from __future__ import annotations

from pydantic import Field

from src.modules import Params as _P

DESCRIPTION = "the nearest buildings to a point fall into a rubble mound, with tremor, dust, roar and a faint flash"


class Params(_P):
    max: int = Field(1, ge=1, le=8)
    radius_m: float = Field(60.0, gt=0)
    dur_s: float = Field(4.0, gt=0)
    chunk_m: float = Field(6.0, gt=0)
    toward: list[float] | None = None
    shake: float = Field(1.0, ge=0)
    flash: float = Field(0.15, ge=0)


def expand(ev):
    p = Params(**{k: v for k, v in ev.items() if k in Params.model_fields})
    at = ev["at"] if "xy" in ev.get("at", {}) else {"xy": [ev.get("x", 0.0), ev.get("y", 0.0)]}
    near = list(at["xy"])
    t0 = float(ev["t_s"])
    params = {"chunk_m": p.chunk_m}
    if p.toward is not None:
        params["toward"] = p.toward
    fx = [{"id": "fall", "use": "collapse", "target": {"buildings": {"near": near, "radius_m": p.radius_m, "max": p.max}},
           "window": {"t_s": t0, "dur_s": p.dur_s}, "params": params, "seed": int(ev.get("seed", 0))}]
    if p.shake > 0:
        fx.append({"id": "shake", "use": "tremor", "target": {"region": {"center": near, "radius_m": p.radius_m * 1.6}},
                   "window": {"t_s": t0, "dur_s": min(2.5, p.dur_s)}, "envelope": "decay",
                   "params": {"amp_m": 0.6 * p.shake, "hz": 5.0, "dust": 0.6}, "camera_kick": p.shake})
    events = [{"type": "flash", "t_s": t0 + 0.05, "dur_s": 0.35, "amp": p.flash}] if p.flash > 0 else []
    return {"effects": fx, "events": events}
