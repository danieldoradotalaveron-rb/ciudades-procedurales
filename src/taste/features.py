"""Features of a proposal: the transparent vocabulary the taste memory learns over (look:x, term:y, param:grading.saturation=low...).

A feature is a plain string ``<family>:<value>`` so a person can read, delete or edit it. ``AXIS_OF`` says which of the three
variation axes (structural, aesthetic, narrative) each family belongs to, so a round that varied only one axis teaches only that axis.
"""
from __future__ import annotations

from typing import Any

AXIS_OF = {
    "landmark": "structural", "kit": "structural", "structure": "structural", "water": "structural", "damage": "structural",
    "prop": "structural", "plane": "structural",
    "look": "aesthetic", "atmosphere": "aesthetic", "render": "aesthetic", "light": "aesthetic", "param": "aesthetic",
    "term": "aesthetic", "framing": "aesthetic",
    "narrative": "narrative", "event": "narrative", "pace": "narrative", "move": "narrative", "behaviour": "narrative",
}
BINS = {"grading.saturation": (0.7, 1.0), "grading.contrast": (1.0, 1.15), "grading.exposure": (0.9, 1.0), "grading.vignette": (0.25, 0.4),
        "atmosphere.haze_density": (0.0002, 0.0006), "smoke.density": (0.8, 1.3), "fires.global_intensity": (0.6, 1.0),
        "planes.density": (0.5, 0.8)}


def axis_of(feature: str) -> str:
    return AXIS_OF.get(feature.split(":", 1)[0], "aesthetic")


def _bin(path: str, v: float) -> str:
    lo, hi = BINS[path]
    return "low" if v < lo else "mid" if v < hi else "high"


def features_of(intent: Any, patch: dict | None = None, term_ids: list[str] | None = None) -> list[str]:
    """Sorted unique features of a completed ``Intent`` (and, if given, the scene patch built from it)."""
    out: set[str] = set()
    it = intent
    if it.style.look:
        out.add(f"look:{it.style.look}")
    if it.style.atmosphere:
        out.add(f"atmosphere:{it.style.atmosphere}")
    out.add(f"render:{it.style.render}")
    out |= {f"light:{x}" for x in it.style.light}
    out.add(f"pace:{it.motion.pace}")
    out |= {f"move:{m}" for m in it.motion.camera_moves}
    out |= {f"behaviour:{b}" for b in it.motion.behaviours}
    out |= {f"framing:{f}" for f in it.composition.framing}
    if it.world.landmark.family:
        out.add(f"landmark:{it.world.landmark.family}")
    if it.world.water != "none":
        out.add(f"water:{it.world.water}")
    if it.world.damage is not None:
        out.add(f"damage:{'low' if it.world.damage < 0.35 else 'mid' if it.world.damage < 0.65 else 'high'}")
    for ax, v in it.axes.model_dump().items():
        if v:
            out.add(f"{'structure' if ax == 'structural' else 'narrative' if ax == 'narrative' else 'render'}:{v}" if ax != "aesthetic" else f"look:{v}")
    out |= {f"prop:{p.kind}:{p.id}" for p in it.props}
    out |= {f"event:{e.recipe}" for e in it.events}
    out |= {f"term:{t}" for t in (term_ids or [])}
    if patch:
        for path, (lo, hi) in BINS.items():
            cur = patch
            for part in path.split("."):
                cur = cur.get(part) if isinstance(cur, dict) else None
            if isinstance(cur, (int, float)):
                out.add(f"param:{path}={_bin(path, float(cur))}")
        out |= {f"plane:{spec['recipe']}" for spec in (patch.get("planes") or {}).values()}
    return sorted(out)
