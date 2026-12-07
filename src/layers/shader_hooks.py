"""Splice the plugin layers' GLSL into the engine shaders at compile time.

gbuffer.frag carries the marker `//@LIB_MATERIAL` (before main) and calls `lib_material(...)` for material ids 100-199;
billboard.frag carries `//@LIB_FX` and calls `lib_fx(...)` for every FX kind first. Each plugin folder
src/layers/library/<name>/ may provide:

    material.glsl   int lib_<name>_material(int mat, vec3 P, vec3 N, vec2 uv, float seed, float p0, float p1,
                                            float time, inout vec3 albedo, inout vec3 emis, inout float rough,
                                            inout float thin, inout float wet, inout float ao)
    fx.glsl         int lib_<name>_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color)

returning 0 (not mine), 1 (shaded) or 2 (discard the fragment). The engine's own helpers (hash11, fbm, ...) are in
scope. Without plugins the dispatchers return 0 and the shaders behave exactly as before.
"""
from __future__ import annotations

from src.layers import LIBRARY_DIR


def _plugins(fname, root=None):
    root = LIBRARY_DIR if root is None else root
    if not root.is_dir():
        return []
    return [(d.name, (d / fname).read_text()) for d in sorted(root.iterdir())
            if d.is_dir() and not d.name.startswith("_") and (d / fname).exists()]


def material_code(root=None) -> str:
    plugs = _plugins("material.glsl", root)
    calls = "".join(f"    r = lib_{n}_material(mat, P, N, uv, seed, p0, p1, time, albedo, emis, rough, thin, wet, ao);"
                    f" if (r != 0) return r;\n" for n, _ in plugs)
    return ("// ---- library materials (src/layers/library/*/material.glsl)\n" + "\n".join(src for _, src in plugs) +
            "\nint lib_material(int mat, vec3 P, vec3 N, vec2 uv, float seed, float p0, float p1, float time,\n"
            "                 inout vec3 albedo, inout vec3 emis, inout float rough, inout float thin, inout float wet,\n"
            "                 inout float ao) {\n    int r = 0;\n" + calls + "    return 0;\n}\n")


def fx_code(root=None) -> str:
    plugs = _plugins("fx.glsl", root)
    calls = "".join(f"    r = lib_{n}_fx(kind, uv, seed, p0, p1, time, color); if (r != 0) return r;\n" for n, _ in plugs)
    return ("// ---- library FX (src/layers/library/*/fx.glsl)\n" + "\n".join(src for _, src in plugs) +
            "\nint lib_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {\n"
            "    color = vec4(0.0);\n    if (kind < 100 || kind > 199) return 0;\n    int r = 0;\n" + calls + "    return 0;\n}\n")


def people_palette_code() -> str:
    """Clothing colours of the people library (presets/people/palettes.json) as a GLSL constant (A15, material 98)."""
    from src.crowds.library_people import palette_table
    _, rows = palette_table()
    rows = list(rows[:128]) or [[0.1, 0.1, 0.1, 1.0]]
    body = ",\n    ".join(f"vec3({r[0]:.5f}, {r[1]:.5f}, {r[2]:.5f})" for r in rows)
    pad = 128 - len(rows)
    tail = (",\n    " + ", ".join(["vec3(0.1)"] * pad)) if pad else ""
    return f"const vec3 PPL_PAL[128] = vec3[](\n    {body}{tail});\n"


def splice(name: str, text: str) -> str:
    if "//@LIB_MATERIAL" in text:
        text = text.replace("//@LIB_MATERIAL", material_code())
    if "//@LIB_FX" in text:
        text = text.replace("//@LIB_FX", fx_code())
    if "//@PEOPLE_PALETTE" in text:
        text = text.replace("//@PEOPLE_PALETTE", people_palette_code())
    if "//@EFFECT_VERTEX" in text or "//@EFFECT_SURFACE" in text:
        from src.rendering.effects_runtime import surface_code, vertex_code
        text = text.replace("//@EFFECT_VERTEX", vertex_code()).replace("//@EFFECT_SURFACE", surface_code())
    return text
