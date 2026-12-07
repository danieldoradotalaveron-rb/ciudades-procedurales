"""City style: how the OSM city is dressed (facade, roofs, typical heights), from `scene.json::city_style` or, when a
scene does not author one, derived from its regional profile (`cfg["region"]`, `extends: ["regions/<name>"]`).

    "city_style": {
      "facade": {"colour_a": [r, g, b], "colour_b": [r, g, b], "ground_floor_m": 4.6, "floor_m": 3.25,
                 "window_pitch_m": [2.55, 0.5], "band_floors": [2, 5], "band_every": 0},
      "roof": {"style": "mansard" | "flat" | "pitched", "max_m": 4.5, "height_frac": 0.22, "pitch_deg": 30},
      "heights": {"mode": "choice", "values": [...], "p": [...], "jitter_m": 0.8}
               | {"mode": "by_use", "by_use": {"residential": 22, ...}, "default": 20, "jitter_frac": 0.12},
      "levels": {"floor_m": 3.2, "extra_m": 1.5},           # OSM building:levels -> height
      "damage": {"collapsed_share": 0.08, "lost_floors_share": 0.2, "max_lost_floors": 3, "gutted_share": 0.15}
    }

`damage` (optional; none = intact city, as Paris): a share of buildings collapsed to a low broken stump, a share
missing their top floors (broken concrete instead of a roof), a share gutted (facades blown, darkened). Decided per
building with its own seed stream, so it never shifts the other random draws of the city.

Facade colours come from the profile's first facade material through the generic material table below.
"""
from __future__ import annotations

import copy

# linear-ish albedo pairs (darker, lighter) per generic facade material
MATERIAL_COLOURS = {
    "limestone": ((0.52, 0.47, 0.39), (0.64, 0.60, 0.52)),
    "lioz_limestone": ((0.60, 0.57, 0.50), (0.72, 0.69, 0.62)),
    "warm_stone": ((0.50, 0.42, 0.32), (0.62, 0.53, 0.41)),
    "buff_stucco": ((0.58, 0.49, 0.36), (0.70, 0.60, 0.46)),
    "ochre_render": ((0.60, 0.44, 0.26), (0.70, 0.54, 0.34)),
    "ochre_stucco": ((0.60, 0.46, 0.28), (0.70, 0.56, 0.36)),
    "whitewashed_stucco": ((0.72, 0.70, 0.66), (0.84, 0.83, 0.80)),
    "red_brick": ((0.36, 0.19, 0.14), (0.48, 0.28, 0.20)),
    "concrete": ((0.44, 0.44, 0.42), (0.56, 0.56, 0.54)),
    "tile_cladding": ((0.52, 0.50, 0.46), (0.64, 0.62, 0.58)),
    "metal_panel": ((0.30, 0.32, 0.34), (0.42, 0.44, 0.46)),
}
NEUTRAL = ((0.48, 0.46, 0.42), (0.60, 0.58, 0.54))

GENERIC = {
    "facade": {"colour_a": list(NEUTRAL[0]), "colour_b": list(NEUTRAL[1]), "alt_colour_a": list(NEUTRAL[0]),
               "alt_colour_b": list(NEUTRAL[1]), "alt_share": 0.0, "variation": 0.0, "ground_floor_m": 4.2, "floor_m": 3.2,
               "window_pitch_m": [2.6, 0.5], "band_floors": [1, -1], "band_every": 0},
    "roof": {"style": "flat", "max_m": 4.5, "height_frac": 0.22, "pitch_deg": 30.0},
    "heights": {"mode": "by_use", "by_use": {}, "default": 18.0, "jitter_frac": 0.12},
    "levels": {"floor_m": 3.2, "extra_m": 1.0},
}


def _merge(a, b):
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def from_region(profile: dict) -> dict:
    a = profile.get("architecture", {})
    mats = [m for m in a.get("facade_materials", []) if m in MATERIAL_COLOURS]
    ca, cb = MATERIAL_COLOURS[mats[0]] if mats else NEUTRAL
    da, db = MATERIAL_COLOURS[mats[1]] if len(mats) > 1 else (ca, cb)
    floor = float(a.get("floor_height_m", 3.2))
    ground = float(a.get("block_geometry", {}).get("floors", {}).get("ground_floor_height_m", round(floor * 1.3, 2)))
    roof_kind = str(a.get("preferred_roof_style", "flat"))
    roof = "mansard" if "mansard" in roof_kind else ("pitched" if "pitch" in roof_kind or "gable" in roof_kind or "hip" in roof_kind
                                                     else "flat")
    by_use = dict(profile.get("building_heights", {}).get("typical_height_m_by_osm_use", {}))
    by_use.pop("_sources", None)
    default = float(by_use.pop("default", GENERIC["heights"]["default"]))
    return _merge(GENERIC, {
        "facade": {"colour_a": list(ca), "colour_b": list(cb), "alt_colour_a": list(da), "alt_colour_b": list(db),
                   "alt_share": 0.35 if len(mats) > 1 else 0.0, "variation": 0.7, "ground_floor_m": ground, "floor_m": floor,
                   "band_floors": [1, -1], "band_every": 1 if roof == "flat" else 0},
        "roof": {"style": roof, "pitch_deg": float(a.get("roof_pitch_deg", 30.0))},
        "heights": {"mode": "by_use", "by_use": by_use, "default": default},
        "levels": {"floor_m": floor, "extra_m": round(ground - floor, 2)},
    })


def city_style(cfg: dict) -> dict:
    if cfg.get("city_style"):
        return _merge(GENERIC, cfg["city_style"])
    if cfg.get("region"):
        return from_region(cfg["region"])
    return copy.deepcopy(GENERIC)


def facade_uniforms(style: dict) -> dict:
    f = style["facade"]
    return {"u_facA": tuple(float(v) for v in f["colour_a"]), "u_facB": tuple(float(v) for v in f["colour_b"]),
            "u_facC": tuple(float(v) for v in f["alt_colour_a"]), "u_facD": tuple(float(v) for v in f["alt_colour_b"]),
            "u_facAlt": float(f["alt_share"]), "u_facVar": float(f.get("variation", 0.0)),
            "u_facFloors": (float(f["ground_floor_m"]), float(f["floor_m"])),
            "u_facPitch": tuple(float(v) for v in f["window_pitch_m"]),
            "u_facBands": tuple(float(v) for v in f["band_floors"]), "u_facBandEvery": float(f["band_every"])}


def building_damage(style: dict, seed: int, index: int, h: float):
    """(height, damage floor 0..1, broken top) of building `index` under style["damage"]; identity without it."""
    d = style.get("damage")
    if not d:
        return h, 0.0, False
    from src.core.common import rng
    u = rng(int(seed), 12, int(index)).random(4)
    collapsed, lost = float(d.get("collapsed_share", 0.0)), float(d.get("lost_floors_share", 0.0))
    floor_m = float(style["facade"]["floor_m"])
    dmg, broken = 0.0, False
    if u[0] < collapsed:
        h, dmg, broken = max(2.5, h * (0.12 + 0.2 * u[1])), 1.0, True
    elif u[0] < collapsed + lost:
        n = 1 + int(u[1] * max(1, int(d.get("max_lost_floors", 3))))
        h, dmg, broken = max(floor_m * 1.5, h - n * floor_m), 0.75, True
    if u[2] < float(d.get("gutted_share", 0.0)):
        dmg = max(dmg, 0.92)
    return h, dmg, broken
