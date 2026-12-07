"""Plain TF-IDF ranking over catalog entries (no ML, no dependencies)."""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

_TOKEN = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list[str]:
    """Lower-case, accent-free word tokens of at least two characters."""
    flat = unicodedata.normalize("NFKD", text.lower())
    flat = "".join(c for c in flat if not unicodedata.combining(c))
    return [t for t in _TOKEN.findall(flat) if len(t) > 1]


def entry_text(entry: dict) -> str:
    return " ".join(str(entry.get(k, "")) for k in ("id", "title", "kind", "summary", "text"))


def rank(entries: list[dict], query: str, top: int = 10) -> list[dict]:
    """Entries ordered by cosine similarity of sublinear-tf * idf vectors; zero-score entries are dropped.

    Each result is the entry plus a ``score``. Ties break on kind and id, so the order is deterministic.
    """
    q = tokens(query)
    if not q or not entries:
        return []
    docs = [Counter(tokens(entry_text(e))) for e in entries]
    n = len(docs)
    df = Counter(t for d in docs for t in d)
    idf = {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items()}

    def vec(counts: Counter) -> dict[str, float]:
        return {t: (1 + math.log(c)) * idf[t] for t, c in counts.items() if t in idf}

    qv = vec(Counter(q))
    qn = math.sqrt(sum(v * v for v in qv.values())) or 1.0
    scored = []
    for e, d in zip(entries, docs):
        dv = vec(d)
        dn = math.sqrt(sum(v * v for v in dv.values())) or 1.0
        s = sum(w * dv.get(t, 0.0) for t, w in qv.items()) / (qn * dn)
        if s > 0:
            scored.append((-s, e["kind"], e["id"], e))
    scored.sort(key=lambda x: x[:3])
    return [{**e, "score": round(-s, 4)} for s, _, _, e in scored[:top]]


WEAK_MATCH = 0.25          # below this the text match is filler words ("city", "sky"): concept words decide instead
SYNONYM_SCORE = 0.3        # a synonym match is a fallback, not a measurement: constant, above the hero threshold (0.25)


def load_synonyms(path=None) -> dict:
    import json
    from pathlib import Path
    f = Path(path) if path else Path(__file__).resolve().parents[2] / "presets" / "catalog_synonyms.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("concepts", {})
    except (OSError, ValueError):
        return {}


def _flat(text: str) -> str:
    flat = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in flat if not unicodedata.combining(c))


def concepts_in(query: str, concepts: dict) -> list[str]:
    """Concepts whose labels occur in ``query``: ASCII labels as whole words, other scripts as substrings."""
    flat = _flat(query)
    words = set(_TOKEN.findall(flat)) | set(re.findall(r"[^\W_]+", flat))
    hit = []
    for name, c in sorted(concepts.items()):
        for label in c.get("labels", []):
            lab = _flat(label)
            if (lab.isascii() and lab.replace("-", "").isalnum() and lab in words) or \
                    (not lab.isascii() and lab in flat):
                hit.append(name)
                break
    return hit


def rank_with_synonyms(entries: list[dict], query: str, top: int = 10, concepts: dict | None = None) -> list[dict]:
    """``rank``; when it finds nothing or only a weak match (best score < ``WEAK_MATCH``), entries whose id is in a family implied by the query's concept words.

    Fallback results carry ``match: "synonym"``, ``concepts`` and the constant ``SYNONYM_SCORE``; ``prefer_ids``
    fragments of the concepts order first, then id. Regular results are returned untouched."""
    hits = rank(entries, query, top)
    if hits and hits[0]["score"] >= WEAK_MATCH:
        return hits
    concepts = load_synonyms() if concepts is None else concepts
    found = concepts_in(query, concepts)
    if not found:
        return []
    out = []
    for e in entries:
        fam = str(e["id"]).split("/")[0]
        via = [n for n in found if fam in concepts[n].get("families", [])]
        if not via:
            continue
        pref = any(frag in str(e["id"]) for n in via for frag in concepts[n].get("prefer_ids", []))
        out.append((0 if pref else 1, -len(via), e["kind"], str(e["id"]), {**e, "score": SYNONYM_SCORE, "match": "synonym",
                                                                          "concepts": via}))
    out.sort(key=lambda x: x[:4])
    return [x[4] for x in out[:top]] or hits
