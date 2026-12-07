"""Layer registry: what a film is made of, beyond the city and the landmark.

A layer is a class with a fixed contract (formalising what the INTEGRATION.md files document):

    name            "rave", "armour", ...  (also the scene.json block holding its parameters)
    materials       G-buffer material ids it owns (exclusive)
    fx_kinds        billboard FX kinds it owns (exclusive; shared core kinds such as flames are not claimed)
    static()        {buffer: verts} uploaded once
    lights(t)       {group: (pos (n,4), col (n,4))}
    spots(t)        {group: (pos, dir, col)}            not drawn in the blocking stage
    dynamic(t, v)   {buffer: verts} re-uploaded every frame (v: FrameView with the camera of that frame)
    fx(t, v)        {group: billboard verts}            not drawn in the blocking stage
    uniforms(t)     {"weather" | "horizon" | "plumes" | "rave_beams": ...} for the lighting / volumetric passes
    reflect         buffers drawn into the water reflection

Every buffer / group carries a priority (the *_ORDER class dicts). FrameContext sorts all contributions by priority,
which fixes the draw order, the light order and what the light / spot budgets drop first, independently of the
order the layers are listed in. `register` rejects two layers that claim the same material or FX id.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

REGISTRY: dict[str, type] = {}
CORE_MATERIALS = frozenset(range(1, 30)) | frozenset(range(90, 99))   # city, ground, people, vehicles (1-24); landmarks 25-29; details 90-97; library people 98
CORE_FX = frozenset(range(30, 36))                 # flame, wisp, ember, ash, flare, flare trail (fx/billboards.py)
# ids reserved for plugin layers of src/layers/library (material ids and billboard FX kinds alike)
LIBRARY_IDS = frozenset(range(100, 200))
LIBRARY_DIR = __import__("pathlib").Path(__file__).resolve().parent / "library"


@dataclass
class FrameView:
    """Camera of the frame being drawn."""
    pos: np.ndarray
    fwd: np.ndarray
    right: np.ndarray
    up: np.ndarray
    viewport: bool = False


class Layer:
    name = ""
    materials: frozenset = frozenset()
    fx_kinds: frozenset = frozenset()
    LIGHTS: dict = {}          # group -> priority
    TRIM: dict = {}            # group -> rank in the light budget (lowest rank is dropped first)
    SPOTS: dict = {}
    STATIC: dict = {}
    DYNAMIC: dict = {}
    FX: dict = {}
    reflect: frozenset = frozenset()

    def __init__(self, fc):
        self.fc = fc
        self.cfg = fc.cfg

    @classmethod
    def enabled(cls, cfg) -> bool:
        return bool(cfg.get(cls.name, {}).get("enabled", True))

    def static(self):
        return {}

    def lights(self, t):
        return {}

    def spots(self, t):
        return {}

    def dynamic(self, t, v: FrameView):
        return {}

    def fx(self, t, v: FrameView):
        return {}

    def uniforms(self, t):
        return {}


class LibraryLayer(Layer):
    """Base of the plugin layers in src/layers/library/<name>/layer.py (discovered, never imported by hand).

    A plugin layer is built only when the scene has its block (scene.json::<name>), so adding one to the library
    changes no existing scene. Its material / FX ids must lie in LIBRARY_IDS (100-199); its shading lives in
    src/layers/library/<name>/material.glsl (`int lib_<name>_material(...)`) and fx.glsl (`int lib_<name>_fx(...)`),
    spliced into the engine shaders (src/layers/shader_hooks.py). pixel_classes maps its material ids to the pixel-art
    classes "thin" (1-px silhouettes win) or "arch" (masses)."""
    pixel_classes: dict = {}

    @classmethod
    def enabled(cls, cfg):
        block = cfg.get(cls.name)
        return isinstance(block, dict) and bool(block.get("enabled", True))


def _ids(v):
    return frozenset(v)


def register(cls):
    """Class decorator. Rejects duplicate names and material / FX id collisions (with other layers and the core)."""
    if not cls.name or cls.name in REGISTRY:
        raise ValueError(f"layer {cls.name!r}: missing or duplicate name")
    cls.materials, cls.fx_kinds = _ids(cls.materials), _ids(cls.fx_kinds)
    is_lib = issubclass(cls, LibraryLayer)
    for kind, ids in (("material", cls.materials), ("FX kind", cls.fx_kinds)):
        if is_lib and not ids <= LIBRARY_IDS:
            raise ValueError(f"library layer {cls.name!r}: {kind} ids {sorted(ids - LIBRARY_IDS)} outside 100-199")
        if not is_lib and ids & LIBRARY_IDS:
            raise ValueError(f"layer {cls.name!r}: {kind} ids {sorted(ids & LIBRARY_IDS)} are reserved for the library")
    for kind, mine, core in (("material", cls.materials, CORE_MATERIALS), ("FX kind", cls.fx_kinds, CORE_FX)):
        if mine & core:
            raise ValueError(f"layer {cls.name!r}: {kind} ids {sorted(mine & core)} belong to the core")
        for other in REGISTRY.values():
            theirs = other.materials if kind == "material" else other.fx_kinds
            if mine & theirs:
                raise ValueError(f"layer {cls.name!r}: {kind} ids {sorted(mine & theirs)} already claimed by "
                                 f"{other.name!r}")
    REGISTRY[cls.name] = cls
    return cls


def layer_names(cfg) -> list[str]:
    """Layers of a scene in build order: `scene.json::layers` ([{"use": name}, ...]) if present, else every
    registered layer; either way filtered by the layer's own `enabled` rule."""
    import src.layers.builtin  # noqa: F401  (registers the built-in layers)
    discover_library()
    if "layers" in cfg:
        names = [e["use"] if isinstance(e, dict) else e for e in cfg["layers"]]
        unknown = [n for n in names if n not in REGISTRY]
        if unknown:
            raise ValueError(f"scene.json::layers: unknown layers {unknown}; registered: {sorted(REGISTRY)}")
        if "people" not in names and REGISTRY["people"].enabled(cfg):
            names.append("people")          # people groups / planes' people opt in by their block (A15)
    else:
        names = list(REGISTRY)
    return [n for n in names if REGISTRY[n].enabled(cfg)]


def ordered(layers, method, order_attr, *args):
    """[(name, value)] of every layer's contribution, sorted by priority (stable: ties keep layer order)."""
    items = []
    for i, L in enumerate(layers):
        prio = getattr(L, order_attr)
        for k, v in getattr(L, method)(*args).items():
            if k not in prio:
                raise KeyError(f"layer {L.name!r}: {method}() returned {k!r}, not declared in {order_attr}")
            items.append((prio[k], i, k, v))
    items.sort(key=lambda x: (x[0], x[1]))
    return [(k, v) for _, _, k, v in items]


_DISCOVERED: set = set()


def discover_library(root=None):
    """Import every src/layers/library/<name>/layer.py once (each registers its LibraryLayer)."""
    import importlib
    import importlib.util
    root = LIBRARY_DIR if root is None else root
    if not root.is_dir():
        return
    for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "layer.py").exists() and not p.name.startswith("_")):
        if str(d) in _DISCOVERED:
            continue
        _DISCOVERED.add(str(d))
        if root == LIBRARY_DIR:
            importlib.import_module(f"src.layers.library.{d.name}.layer")
        else:                                              # tests: a library folder elsewhere
            spec = importlib.util.spec_from_file_location(f"_pac_lib_{d.name}", d / "layer.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
