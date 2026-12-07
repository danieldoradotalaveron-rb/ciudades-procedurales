"""Prompt -> intent with a small local model, validated by code (G5, second step of the ladder).

The model only proposes which library pieces the text names (``capabilities/intent_parse.toml``); every id is checked against
the catalogue and the lexicon before it becomes an ``Intent`` (the router retries on a rejected answer). The model is used
only when it has been approved by the harness (presets/grammar/parser.json) and the rules left a clause unrecognised. Claude is
never called from here.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.infer.capabilities import SEMANTIC_VALIDATORS, CapabilityRegistry
from src.infer.router import InferenceError, Router
from src.infer.schema import SchemaError

from .catalogue import PRESETS, catalogue
from .intent import Intent, Prop
from .lexicon import terms
from .parse import Parsed, load_nouns, parse

CAP_DIR = Path(__file__).with_name("capabilities")
POLICY = PRESETS / "grammar" / "parser.json"
WATER = ("none", "shore", "partial", "flooded")


def vocabulary() -> dict:
    cat = catalogue()
    nouns = load_nouns()["entries"]
    return {
        "landmarks": sorted(cat["landmark"] - {"eiffel"}),
        "props": {"detail": sorted(cat["detail"]), "people": sorted(cat["people"]), "kit": sorted(cat["kit"]), "layer": sorted(cat["layer"])},
        "events": sorted(cat["event"]),
        "behaviours": sorted({e["behaviour"] for e in nouns if e["role"] == "behaviour"} | {"inspect"}),
        "terms": sorted(terms()),
    }


def _check(value: dict) -> None:
    v = vocabulary()
    bad = []
    if value.get("landmark") and value["landmark"] not in v["landmarks"]:
        bad.append(f"landmark {value['landmark']!r}")
    for p in value.get("props", []):
        if p.get("kind") not in v["props"] or p.get("id") not in v["props"].get(p.get("kind"), []):
            bad.append(f"prop {p.get('kind')}:{p.get('id')}")
    bad += [f"event {e!r}" for e in value.get("events", []) if e not in v["events"]]
    bad += [f"behaviour {b!r}" for b in value.get("behaviours", []) if b not in v["behaviours"]]
    bad += [f"term {t!r}" for t in value.get("terms", []) if t not in v["terms"]]
    if value.get("water", "none") not in WATER:
        bad.append(f"water {value.get('water')!r}")
    if bad:
        raise SchemaError("$: not in the vocabulary: " + ", ".join(bad[:8]))


def _semantic(request, response) -> None:
    _check(response)


SEMANTIC_VALIDATORS["intent_items_valid"] = _semantic


def policy() -> dict:
    return json.loads(POLICY.read_text(encoding="utf-8"))


def model_approved(model: str) -> bool:
    return model in policy()["model"]["approved"]


def router(clients=None, telemetry=None) -> Router:
    """A router over this package's capabilities. Tests pass ``telemetry=Telemetry(tmp)`` (or set XDG_CACHE_HOME) so their calls never
    land in the real telemetry file."""
    return Router(registry=CapabilityRegistry(CAP_DIR), clients=clients, telemetry=telemetry)


def to_intent(prompt: str, value: dict, seed: int = 1) -> Intent:
    lex = terms()
    data = {"prompt": prompt, "seed": seed, "adjectives": [lex[t]["es"][0] for t in value.get("terms", [])],
            "must_not": list(value.get("must_not", [])),
            "world": {"landmark": {"family": value.get("landmark"), "traits": list(value.get("traits", []))}, "water": value.get("water", "none")},
            "props": [Prop(kind=p["kind"], id=p["id"], preset=p.get("preset")).model_dump() for p in value.get("props", [])],
            "events": [{"recipe": e} for e in value.get("events", [])], "motion": {"behaviours": list(value.get("behaviours", []))}}
    if value.get("place"):
        data["world"]["place"] = value["place"]
    return Intent.model_validate(data)


def parse_with_model(prompt: str, rt: Router | None = None, model: str | None = None, seed: int = 1) -> Intent:
    """One call to the local model; raises ``InferenceError`` if it cannot answer inside the vocabulary and budget."""
    rt = rt or router()
    res = rt.run("intent_parse", {"prompt": prompt, "vocabulary": vocabulary()}, model=model)
    return to_intent(prompt, res.value, seed)


def merge(a: Intent, b: Intent) -> Intent:
    """Union of two readings of the same text (rules first: their values win where both speak)."""
    out = a.model_copy(deep=True)
    for w in b.adjectives:
        if w not in out.adjectives:
            out.adjectives.append(w)
    if out.world.landmark.family is None:
        out.world.landmark.family = b.world.landmark.family
    out.world.landmark.traits = list(dict.fromkeys(out.world.landmark.traits + b.world.landmark.traits))
    if out.world.water == "none":
        out.world.water = b.world.water
    have = {(p.kind, p.id) for p in out.props}
    out.props += [p for p in b.props if (p.kind, p.id) not in have]
    have_e = {e.recipe for e in out.events}
    out.events += [e for e in b.events if e.recipe not in have_e]
    out.motion.behaviours = list(dict.fromkeys(out.motion.behaviours + b.motion.behaviours))
    out.must_not = list(dict.fromkeys(out.must_not + b.must_not))
    out.world.place = out.world.place or b.world.place
    return out


def parse_prompt(text: str, seed: int = 1, rt: Router | None = None, use_model: str = "auto") -> tuple[Parsed, dict]:
    """The ladder. Returns (parsed, info): info says which steps ran. ``use_model``: auto | never | force.

    auto: the model runs only if some model is approved AND the rules left a clause unrecognised."""
    parsed = parse(text, seed)
    info = {"rules": True, "model": None, "reason": "solo reglas"}
    pol = policy()
    approved = pol["model"]["approved"]
    wants = use_model == "force" or (use_model == "auto" and approved and len(parsed.leftovers) >= pol["use_model_when"]["leftover_clauses_at_least"])
    if wants:
        name = (approved[0] if approved else None) if use_model == "auto" else None
        try:
            model_it = parse_with_model(text, rt, name, seed)
            parsed.intent = merge(parsed.intent, model_it)
            info.update(model=name or "default", reason="las reglas dejaron frases sin reconocer: " + "; ".join(parsed.leftovers[:3]))
        except InferenceError as e:
            info.update(model=None, reason=f"el modelo no pudo responder dentro del vocabulario: {e}")
    elif use_model == "auto" and parsed.leftovers and not approved:
        info["reason"] = "las reglas dejaron frases sin reconocer, pero ningún modelo local ha pasado todavía el arnés (parser.json)"
    return parsed, info


def eval_model(model: str | None = None, rt: Router | None = None, cases=None) -> dict:
    """Score the model on the held-out + dev cases (needs the model server: announce before running)."""
    from .eval import load_cases, score_split
    rt = rt or router()
    return score_split(lambda t: parse_with_model(t, rt, model), cases or load_cases())
