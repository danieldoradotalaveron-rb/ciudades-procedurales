"""Run-time shim that lets the current engine draw kits, WITHOUT editing the engine (A's files are not ours).

The two hooks the engine needs are small and are requested in BLOQUE_FINAL.md (G->A); until A routes them, a process that wants
to render kits calls ``install()`` first. It wraps two functions in memory and changes nothing on disk:

* ``src.architecture.landmarks.procgen_mesh``: ``type: "kit"`` with ``preset: "<kit>/<preset>"`` -> ``kits.adapter.landmark_mesh``
* ``src.architecture.instancer._generator`` and ``PRESETS``: ``generator: "kit:<name>"`` -> ``kits.adapter.instancer_generate`` and the
  kit's preset file (the instancer reads ``PRESETS / generator / <preset>.json``; a temp directory maps ``kit:<name>`` to presets/kits/<name>).

* ``src.weather.common.LightProbe.lights``: with no light in the scene (no large fire, flare or explosion) it returns arrays of shape
  (0,) and the rain layer raises a broadcasting error, so the frame fails; the shim reshapes the positions to (0, 3) (G->A: fix there).

Idempotent. ``uninstall()`` restores the originals (tests).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .catalogue import PRESETS

_orig: dict = {}
_tmp: tempfile.TemporaryDirectory | None = None


def _preset_view() -> Path:
    global _tmp
    if _tmp is None:
        _tmp = tempfile.TemporaryDirectory(prefix="pac-kit-presets-")
        root = Path(_tmp.name)
        for d in (PRESETS / "details").iterdir():
            os.symlink(d, root / d.name)
        for d in (PRESETS / "kits").iterdir():
            os.symlink(d, root / f"kit:{d.name}")
    return Path(_tmp.name)


def installed() -> bool:
    return bool(_orig)


def needed() -> dict[str, bool]:
    """Which hooks the running engine still lacks (False = the engine already does it natively)."""
    out = {}
    from src.architecture import instancer, landmarks
    try:
        landmarks.procgen_mesh("kit", "tower/stone_keep_round", None)
        out["landmark"] = False
    except Exception:
        out["landmark"] = True
    try:
        instancer._generator("kit:tower")
        out["instancer"] = False
    except Exception:
        out["instancer"] = True
    import numpy as np
    from src.weather.common import LightProbe
    try:
        LightProbe({"fires": {"large": []}, "smoke": {"wind": [0.0, 0.0]}}).factor(np.zeros((2, 3)), 1.0)
        out["weather"] = False
    except Exception:
        out["weather"] = True
    return out


def install(force: bool = False) -> None:
    """Patch only what the running engine still lacks (``needed()``); with ``force`` patch all three (tests)."""
    if _orig:
        return
    need = {k: True for k in ("landmark", "instancer", "weather")} if force else needed()
    if not any(need.values()):
        return
    from src.architecture import instancer, landmarks
    from src.kits import adapter
    from src.weather import common as weather_common
    _orig.update(procgen_mesh=landmarks.procgen_mesh, _generator=instancer._generator, PRESETS=instancer.PRESETS,
                 lights=weather_common.LightProbe.lights)

    def procgen_mesh(kind, preset, params, lod=None):
        if kind == "kit":
            if not preset or "/" not in preset:
                raise ValueError("landmark type 'kit' needs preset '<kit>/<preset>'")
            k, p = preset.split("/", 1)
            return adapter.landmark_mesh(k, p, params, lod)
        return _orig["procgen_mesh"](kind, preset, params, lod)

    def _generator(name):
        if str(name).startswith("kit:"):
            return lambda params, seed: adapter.instancer_generate(name, params, seed)
        return _orig["_generator"](name)

    def lights(self, t):
        pos, rad, inten = _orig["lights"](self, t)
        return pos.reshape(-1, 3), rad, inten

    if need["landmark"]:
        landmarks.procgen_mesh = procgen_mesh
    if need["instancer"]:
        instancer._generator = _generator
        instancer.PRESETS = _preset_view()
    if need["weather"]:
        weather_common.LightProbe.lights = lights


def uninstall() -> None:
    if not _orig:
        return
    from src.architecture import instancer, landmarks
    landmarks.procgen_mesh = _orig["procgen_mesh"]
    instancer._generator = _orig["_generator"]
    instancer.PRESETS = _orig["PRESETS"]
    from src.weather import common as weather_common
    weather_common.LightProbe.lights = _orig["lights"]
    _orig.clear()
