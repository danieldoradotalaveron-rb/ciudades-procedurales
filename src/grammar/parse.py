"""Prompt -> intent by rules (G5, first step of the ladder: code, then a small local model, then Claude).

Reads the lexicon (moods, light, weather...) and the nouns (structures, objects, events, behaviours) as data, finds them in
the text longest-phrase-first, and writes an ``Intent`` of EXPLICIT things only: what the user named. What they left open
(look, atmosphere, pace, damage...) is filled later by ``compose.complete`` from the lexicon. Deterministic. Also returns the
evidence (which words became what) for the "what was understood" view.
"""
from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass, field

from .catalogue import PRESETS
from .intent import Intent, Prop
from .lexicon import load_lexicon

NOUNS_PATH = PRESETS / "grammar" / "nouns.json"
STOP_AFTER_NEGATION = {"un", "una", "unos", "unas", "el", "la", "los", "las", "de", "del", "nada", "ningun", "ninguna", "a", "any", "a"}
NEG_SKIP_WORDS = {"apenas", "mucho", "mucha", "mas", "casi", "nada", "color", "colores"}      # "sin color" is a phrase of the lexicon


from .textutil import fold, phrase_regex  # noqa: E402


@functools.lru_cache(maxsize=1)
def load_nouns() -> dict:
    return json.loads(NOUNS_PATH.read_text(encoding="utf-8"))


_pattern = phrase_regex


@functools.lru_cache(maxsize=1)
def _matchers() -> list[tuple[re.Pattern, str, str, str]]:
    """(pattern, source, id, phrase) for every lexicon word and noun phrase, longest phrase first."""
    out = []
    for t in load_lexicon()["terms"]:
        for w in t["es"] + t["en"]:
            out.append((_pattern(w), "term", t["id"], w))
    for e in load_nouns()["entries"]:
        for w in e["es"] + e["en"]:
            out.append((_pattern(w), "noun", e["id"], w))
    out.sort(key=lambda m: (-len(fold(m[3])), m[1] != "noun", m[2], m[3]))
    return out


@dataclass
class Hit:
    start: int
    end: int
    source: str          # term | noun
    id: str
    text: str


@dataclass
class Parsed:
    intent: Intent
    evidence: list[dict] = field(default_factory=list)
    leftovers: list[str] = field(default_factory=list)       # clauses where nothing was recognised


def find_hits(text: str) -> list[Hit]:
    s = fold(text)
    taken: list[tuple[int, int]] = []
    hits: list[Hit] = []
    for pat, source, hid, phrase in _matchers():
        for m in pat.finditer(s):
            if any(m.start() < b and m.end() > a for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            hits.append(Hit(m.start(), m.end(), source, hid, text[m.start():m.end()]))
    return sorted(hits, key=lambda h: h.start)


def _negations(text: str, hits: list[Hit]) -> list[tuple[str, int, int]]:
    s = fold(text)
    neg = "|".join(re.escape(w) for w in load_nouns()["negation"]["words"])
    out = []
    for m in re.finditer(rf"(?<![a-z])(?:{neg})\s+((?:[a-z]+\s+){{0,2}}?)([a-z]{{4,}})", s):
        word = m.group(2)
        if word in STOP_AFTER_NEGATION or word in NEG_SKIP_WORDS or any(h.start < m.end() and h.end > m.start() for h in hits):
            continue
        out.append((word, m.start(), m.end()))
    return out


def _place(text: str, hits: list[Hit]) -> str | None:
    preps = "|".join(re.escape(p) for p in load_nouns()["place_prepositions"])
    for m in re.finditer(rf"(?<!\w)(?:{preps})\s+((?:[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+)(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+)*)", text):
        if m.start(1) == 0:
            continue
        if any(h.start <= m.start(1) < h.end for h in hits):
            continue
        before = text[:m.start()].rstrip()
        if not before or before[-1] in ".!?":            # a capital after a full stop is just a sentence start
            continue
        return m.group(1)
    return None


def parse(text: str, seed: int = 1) -> Parsed:
    nouns = {e["id"]: e for e in load_nouns()["entries"]}
    lex = {t["id"]: t for t in load_lexicon()["terms"]}
    hits = find_hits(text)
    evidence: list[dict] = []
    adjectives, must_have = [], []
    family, traits, preset = None, [], None
    props: list[Prop] = []
    events, behaviours = [], []
    axes: dict = {}
    water = None
    seen_props = set()
    structure_hits = [h for h in hits if h.source == "noun" and nouns[h.id]["role"] in ("landmark", "kit")]
    present_families = {nouns[h.id].get("family") for h in structure_hits}
    for h in hits:
        if h.source == "term":
            adjectives.append(h.text.strip())
            evidence.append({"text": h.text, "as": f"término «{lex[h.id]['es'][0]}»", "kind": "term"})
            if h.id == "flooded":
                water = "flooded" if any(w in fold(text) for w in load_nouns()["water_modifiers"]["flooded"]) else "partial"
            continue
        e = nouns[h.id]
        role = e["role"]
        if role in ("landmark", "kit"):
            if family is None:
                family = e["family"]
                traits += e.get("traits", [])
                evidence.append({"text": h.text, "as": f"landmark {family}", "kind": "landmark"})
            elif e["family"] == family:
                traits += e.get("traits", [])
            elif role == "kit" and (e["family"] in present_families and e["family"] != family):
                key = ("kit", e["family"])
                if key not in seen_props:
                    seen_props.add(key)
                    props.append(Prop(kind="kit", id=e["family"]))
                    evidence.append({"text": h.text, "as": f"objeto kit {e['family']}", "kind": "prop"})
            else:
                must_have.append(h.text.lower())
                evidence.append({"text": h.text, "as": "segundo elemento (no hay más de un héroe)", "kind": "extra"})
        elif role == "trait":
            if "only_with" in e and not (present_families & {"cathedral"}):
                continue
            traits += e["traits"]
            evidence.append({"text": h.text, "as": f"rasgo {', '.join(e['traits'])}", "kind": "trait"})
        elif role == "prop":
            for t_id in e.get("implies_terms", []):
                adjectives.append(lex[t_id]["en"][0])
            p = e["prop"]
            key = (p["kind"], p["id"])
            if key not in seen_props:
                seen_props.add(key)
                props.append(Prop(kind=p["kind"], id=p["id"], preset=p.get("preset")))
                evidence.append({"text": h.text, "as": f"objeto {p['kind']}:{p['id']}", "kind": "prop"})
            if p["kind"] == "detail" and p["id"] == "street_furniture_down":
                props[[(q.kind, q.id) for q in props].index(key)].preset = "lamp_post_bent" if "farola" in fold(h.text) else (
                    props[[(q.kind, q.id) for q in props].index(key)].preset)
        elif role == "event":
            if e["recipe"] not in events:
                events.append(e["recipe"])
                evidence.append({"text": h.text, "as": f"evento {e['recipe']}", "kind": "event"})
        elif role == "behaviour":
            if e["behaviour"] not in behaviours:
                behaviours.append(e["behaviour"])
                evidence.append({"text": h.text, "as": f"comportamiento {e['behaviour']}", "kind": "behaviour"})
        elif role == "axis":
            axes.update(e["axis"])
            evidence.append({"text": h.text, "as": f"eje estructural {e['axis']['structural']}", "kind": "axis"})
        elif role == "water":
            if water is None:
                water = e["water"]
                evidence.append({"text": h.text, "as": f"agua {water}", "kind": "water"})
        elif role == "note":
            traits += e.get("traits", [])
            must_have.append(h.text.lower())
            evidence.append({"text": h.text, "as": "pieza pedida (se comprobará que alguna la represente)", "kind": "note"})
        if role in ("landmark", "kit") and e.get("axis"):
            axes.update(e["axis"])
    if family == "ruin_field":
        axes.setdefault("structural", "monument_field")
    must_not = []
    for word, a, b in _negations(text, hits):
        must_not.append(word)
        evidence.append({"text": text[a:b], "as": f"no debe aparecer «{word}»", "kind": "negation"})
    data = {"prompt": text.strip() or "sin texto", "seed": int(seed), "adjectives": adjectives, "must_have": must_have, "must_not": must_not,
            "world": {"landmark": {"family": family, "traits": list(dict.fromkeys(traits))}},
            "props": [p.model_dump() for p in props], "events": [{"recipe": r} for r in events],
            "motion": {"behaviours": behaviours}, "axes": axes}
    if water:
        data["world"]["water"] = water
    place = _place(text, hits)
    if place:
        data["world"]["place"] = place
        evidence.append({"text": place, "as": "lugar (se geocodifica al crear la escena)", "kind": "place"})
    intent = Intent.model_validate(data)
    covered = [(h.start, h.end) for h in hits]
    left = []
    for m in re.finditer(r"[^.;,:\n]+", text):
        clause = m.group(0)
        if len(clause.split()) >= 3 and not any(a < m.end() and b > m.start() for a, b in covered):
            left.append(clause.strip())
    return Parsed(intent, evidence, left)


def parse_text(text: str, seed: int = 1) -> Intent:
    return parse(text, seed).intent
