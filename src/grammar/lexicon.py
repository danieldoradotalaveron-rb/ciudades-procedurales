"""The artistic lexicon: user words -> parameter effects over several dimensions (presets/grammar/lexicon.json).

``find_terms`` reads a text; ``resolve`` merges the effects of several terms (with a strength each) into one
deterministic bundle that src/grammar/compose.py applies. The lexicon is data: extend it, never rewrite it.
"""
from __future__ import annotations

import functools
import json
import re
import unicodedata
from pathlib import Path

from .catalogue import ROOT
from .textutil import phrase_regex

LEXICON_PATH = ROOT / "presets" / "grammar" / "lexicon.json"
MUL_RANGE = (0.2, 4.0)
ADD_RANGE = (-0.3, 0.3)


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"\s+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip()


@functools.lru_cache(maxsize=1)
def load_lexicon(path: str | None = None) -> dict:
    return json.loads(Path(path or LEXICON_PATH).read_text(encoding="utf-8"))


def terms() -> dict[str, dict]:
    return {t["id"]: t for t in load_lexicon()["terms"]}


@functools.lru_cache(maxsize=1)
def _patterns() -> list[tuple[re.Pattern, str, str]]:
    out = []
    for t in load_lexicon()["terms"]:
        for lang in ("es", "en"):
            for w in t[lang]:
                out.append((phrase_regex(w), t["id"], w))
    out.sort(key=lambda p: -len(p[2]))          # longest phrase first: «hora dorada» before «dorado»
    return out


def find_terms(text: str) -> list[dict]:
    """Terms mentioned in ``text``: [{"id", "word", "start"}], in order of appearance, one per term."""
    s = norm(text)
    taken: list[tuple[int, int]] = []
    hits: dict[str, dict] = {}
    for pat, tid, word in _patterns():
        for m in pat.finditer(s):
            if any(m.start() < b and m.end() > a for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            if tid not in hits or m.start() < hits[tid]["start"]:
                hits[tid] = {"id": tid, "word": word, "start": m.start()}
    return sorted(hits.values(), key=lambda h: (h["start"], h["id"]))


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def resolve(term_ids, strengths: dict[str, float] | None = None) -> dict:
    """Merge the effects of ``term_ids`` (strength 0..1 each, default 1) into
    ``{"intent": {path: [(value, score)]}, "scene": {path: {"mul"|"add"|"set": v}}, "events": {"prefer": [], "avoid": []},
    "props": [...], "conflicts": [(a, b)], "used": [ids]}``. Order-independent (sorted by weight then id)."""
    lex = terms()
    strengths = strengths or {}
    ids = sorted({i for i in term_ids if i in lex}, key=lambda i: (-lex[i]["weight"], i))
    intent: dict[str, dict] = {}
    scene: dict[str, dict] = {}
    ev_pref: dict[str, float] = {}
    ev_avoid: set[str] = set()
    props: list[dict] = []
    for tid in ids:
        t = lex[tid]
        s = float(strengths.get(tid, 1.0)) * t["weight"]
        for path, val in t["effects"]["intent"].items():
            cands = val["prefer"] if isinstance(val, dict) and "prefer" in val else [val]
            n = len(cands)
            vote = load_lexicon().get("vote_by_kind", {}).get(t["kind"], 1.0) if path in ("style.look", "style.atmosphere") else 1.0
            for k, c in enumerate(cands):
                key = json.dumps(c, sort_keys=True)
                slot = intent.setdefault(path, {})
                slot.setdefault(key, [c, 0.0])[1] += s * vote * (n - k) / n
        for path, op in t["effects"]["scene"].items():
            cur = scene.setdefault(path, {})
            if "mul" in op:
                cur["mul"] = _clamp(cur.get("mul", 1.0) * (1.0 + (op["mul"] - 1.0) * s), *MUL_RANGE)
            if "add" in op:
                cur["add"] = _clamp(cur.get("add", 0.0) + op["add"] * s, *ADD_RANGE)
            if "set" in op and "set" not in cur:       # strongest term wins (ids are sorted by weight)
                cur["set"] = op["set"]
        e = t["effects"].get("events", {})
        for k, name in enumerate(e.get("prefer", [])):
            ev_pref[name] = ev_pref.get(name, 0.0) + s
        ev_avoid.update(e.get("avoid", []))
        for p in t["effects"].get("props", []):
            if p not in props:
                props.append(p)
    conflicts = sorted({tuple(sorted((a, b))) for a in ids for b in lex[a]["conflicts"] if b in ids})
    return {
        "intent": {p: [(v[0], round(v[1], 6)) for v in sorted(d.values(), key=lambda v: (-v[1], json.dumps(v[0])))]
                   for p, d in sorted(intent.items())},
        "scene": {p: scene[p] for p in sorted(scene)},
        "events": {"prefer": sorted((n for n in ev_pref if n not in ev_avoid), key=lambda n: (-ev_pref[n], n)),
                   "avoid": sorted(ev_avoid)},
        "props": props, "conflicts": [list(c) for c in conflicts], "used": ids,
    }


def render_doc() -> str:
    """docs/LEXICO.md, generated from the data so it never drifts (a test keeps it in sync)."""
    lex = load_lexicon()
    kinds: dict[str, list[dict]] = {}
    for t in lex["terms"]:
        kinds.setdefault(t["kind"], []).append(t)
    out = ["# Léxico artístico", "",
           "Generado desde `presets/grammar/lexicon.json` con `python -m src.grammar lexicon-doc` (no se edita a mano; el test "
           "`tests/grammar/test_lexicon.py` falla si se desincroniza). Cada término traduce una palabra del usuario a "
           "efectos en varias dimensiones a la vez. Se amplía, nunca se reescribe.", "",
           f"**{len(lex['terms'])} términos.** Palabras en español primero; entre paréntesis, las inglesas.", "",
           "## Cómo se lee un término", "",
           "- **Intención (suave):** rellena lo que el usuario dejó abierto (`style.look`, `style.atmosphere`, `motion.pace`, "
           "`world.damage`, `axes.*`, `composition.*`). Una lista es un orden de preferencia. Un candado o un valor explícito del "
           "usuario siempre gana.",
           "- **Escena (numérico):** operaciones `×factor`, `+suma` o `=valor` sobre claves de `scene.json` "
           "(`grading.*`, `atmosphere.*`, `smoke.density`, `fires.global_intensity`, `weather.rain_strength`, "
           "`camera.drama.*`, `pixel_art.palette_size`) y `planes.density` (multiplica la densidad de todos los planos). "
           "Varios términos se combinan multiplicando y sumando, con tope.",
           "- **Eventos y objetos:** recetas que se favorecen o se evitan, y objetos que se añaden.",
           "- **Choca con:** términos que se anulan; la validación avisa si el usuario pide ambos.", ""]
    names = {"mood": "Ánimo", "light": "Luz", "rhythm": "Ritmo", "scale": "Escala y espacio", "material": "Materia",
             "state": "Estado", "weather": "Tiempo atmosférico", "style": "Estilo", "narrative": "Narrativa", "motion": "Movimiento"}
    for kind in names:
        if kind not in kinds:
            continue
        out += [f"## {names[kind]}", ""]
        for t in kinds[kind]:
            ef = t["effects"]
            out.append(f"### {t['es'][0]} (`{t['id']}`)")
            out.append(f"{t['desc']}")
            out.append(f"- Sinónimos: {', '.join(t['es'][1:]) or '—'}; ({', '.join(t['en'])})")
            out.append(f"- Ejes: {', '.join(t['axes']) or '—'}")
            if ef["intent"]:
                parts = []
                for p, v in ef["intent"].items():
                    parts.append(f"`{p}` ← " + (" > ".join(f"`{x}`" for x in v["prefer"]) if isinstance(v, dict) else f"`{json.dumps(v, ensure_ascii=False)}`"))
                out.append("- Intención: " + "; ".join(parts))
            if ef["scene"]:
                parts = []
                for p, op in ef["scene"].items():
                    k, v = next(iter(op.items()))
                    parts.append(f"`{p}` {'×' if k == 'mul' else '+' if k == 'add' else '='}{v}")
                out.append("- Escena: " + "; ".join(parts))
            ev = ef.get("events")
            if ev:
                out.append("- Eventos: " + "; ".join(f"{k} {', '.join(f'`{x}`' for x in ev[k])}" for k in ("prefer", "avoid") if ev.get(k)))
            if ef.get("props"):
                out.append("- Objetos: " + ", ".join(f"`{p['id']}`" + (f"/`{p['preset']}`" if p.get("preset") else "") for p in ef["props"]))
            if t["conflicts"]:
                out.append("- Choca con: " + ", ".join(f"`{c}`" for c in t["conflicts"]))
            out.append("")
    return "\n".join(out).rstrip() + "\n"
