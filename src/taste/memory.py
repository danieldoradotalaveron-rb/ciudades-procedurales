"""Taste memory (G6): a small, transparent preference model over proposal features. Beta counts per feature, a decay so recent
choices weigh more, Thompson sampling for ranking, a diversity guard so variety never collapses, and the three things a
person must be able to do: see it (``explain``), correct it (``set_weight``), erase it (``forget``).

Pure and deterministic given (state, seed): no clock enters a ranking. Storage is one JSON file the user can open.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from .features import axis_of

VERSION = 1
DECAY = 0.97                  # every recorded choice shrinks the old evidence by this factor
PRIOR = (1.0, 1.0)
LOGIT_CLIP = 2.5
MIN_EVIDENCE = 1.5            # below this much evidence a feature does not bias anything


def default_path() -> Path:
    env = os.environ.get("PAC_TASTE")
    if env:
        return Path(env)
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "paris-after-collapse" / "taste.json"


@dataclass(frozen=True)
class Proposal:
    id: str
    features: tuple[str, ...]

    @classmethod
    def of(cls, pid: str, features: Iterable[str]) -> "Proposal":
        return cls(pid, tuple(sorted(set(features))))


def jaccard(a: Sequence[str], b: Sequence[str]) -> float:
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa | sb else 1.0


@dataclass
class TasteMemory:
    counts: dict[str, list[float]] = field(default_factory=dict)      # feature -> [chosen, passed-over]
    choices: int = 0
    enabled: bool = True
    log: list[dict] = field(default_factory=list)                       # the last choices, for the explanation view
    path: Path | None = None

    # ------------------------------------------------------------------ persistence
    @classmethod
    def load(cls, path: str | Path | None = None) -> "TasteMemory":
        p = Path(path) if path else default_path()
        if not p.exists():
            return cls(path=p)
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls(path=p)                      # a damaged file never blocks a session: start empty (the file is kept until saved)
        return cls(counts={k: [float(v[0]), float(v[1])] for k, v in d.get("counts", {}).items()}, choices=int(d.get("choices", 0)),
                   enabled=bool(d.get("enabled", True)), log=list(d.get("log", []))[-50:], path=p)

    def save(self, path: str | Path | None = None) -> Path:
        p = Path(path) if path else (self.path or default_path())
        p.parent.mkdir(parents=True, exist_ok=True)
        doc = {"version": VERSION, "choices": self.choices, "enabled": self.enabled,
               "counts": {k: [round(v[0], 6), round(v[1], 6)] for k, v in sorted(self.counts.items())}, "log": self.log[-50:]}
        fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".taste-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
        self.path = p
        return p

    # ------------------------------------------------------------------ learning
    def record(self, chosen: Proposal, shown: Sequence[Proposal], axis: str | None = None, round_id: str | None = None) -> None:
        """The user picked ``chosen`` among ``shown`` (which includes it). Features shared by everything shown teach nothing;
        the rest of the chosen one gains, the features only the passed-over ones had lose. With ``axis`` only that axis learns."""
        if not self.enabled:
            return
        if chosen.id not in {p.id for p in shown}:
            raise ValueError("the chosen proposal must be one of the shown ones")
        for v in self.counts.values():
            v[0] *= DECAY
            v[1] *= DECAY
        others = [p for p in shown if p.id != chosen.id]
        common = set(chosen.features)
        for p in others:
            common &= set(p.features)
        keep = lambda f: f not in common and (axis is None or axis_of(f) == axis)
        won = [f for f in chosen.features if keep(f)]
        lost = {f for p in others for f in p.features if f not in chosen.features and keep(f)}
        for f in won:
            self.counts.setdefault(f, [0.0, 0.0])[0] += 1.0
        for f in lost:
            self.counts.setdefault(f, [0.0, 0.0])[1] += 1.0 / max(1, len(others)) ** 0.5
        self.choices += 1
        self.log.append({"round": round_id, "axis": axis, "chosen": chosen.id, "won": won, "lost": sorted(lost)})
        self.log = self.log[-50:]

    # ------------------------------------------------------------------ reading
    def beta(self, feature: str) -> tuple[float, float]:
        a, b = self.counts.get(feature, (0.0, 0.0))
        return PRIOR[0] + a, PRIOR[1] + b

    def weight(self, feature: str) -> float:
        a, b = self.beta(feature)
        return a / (a + b)

    def evidence(self, feature: str) -> float:
        a, b = self.counts.get(feature, (0.0, 0.0))
        return a + b

    def logit(self, feature: str) -> float:
        """Signed preference of one feature, 0 when unknown or too thin: what other code adds to a score."""
        if not self.enabled or self.evidence(feature) < MIN_EVIDENCE:
            return 0.0
        w = self.weight(feature)
        return float(np.clip(math.log(w / (1.0 - w)), -LOGIT_CLIP, LOGIT_CLIP))

    def score(self, p: Proposal, axis: str | None = None) -> float:
        fs = [f for f in p.features if axis is None or axis_of(f) == axis]
        return sum(self.logit(f) for f in fs) / math.sqrt(len(fs)) if fs else 0.0

    # ------------------------------------------------------------------ biasing proposals
    def rank(self, proposals: Sequence[Proposal], k: int | None = None, seed: int = 0, axis: str | None = None,
             explore: float = 0.34, diversity: float = 0.6) -> list[Proposal]:
        """Pick ``k`` of ``proposals``: Thompson-sampled preference, then greedy diversity (MMR). At least ``explore`` of the picks
        ignore taste altogether (most different from what is already picked), so variety is never taken away."""
        props = list(proposals)
        k = len(props) if k is None else min(k, len(props))
        if not self.enabled or not self.counts:
            return props[:k] if k == len(props) else self._diverse(props, k)
        rng = np.random.default_rng(seed)
        sampled = {}
        for p in props:
            fs = [f for f in p.features if axis is None or axis_of(f) == axis]
            s = 0.0
            for f in fs:
                if self.evidence(f) >= MIN_EVIDENCE:
                    a, b = self.beta(f)
                    th = float(np.clip(rng.beta(a, b), 1e-3, 1 - 1e-3))
                    s += float(np.clip(math.log(th / (1 - th)), -LOGIT_CLIP, LOGIT_CLIP))
            sampled[p.id] = s / math.sqrt(len(fs)) if fs else 0.0
        n_free = int(math.ceil(k * explore))
        chosen: list[Proposal] = []
        pool = list(props)
        while len(chosen) < k:
            free = len(chosen) >= k - n_free
            best, best_v = None, -1e18
            for p in pool:
                sim = max((jaccard(p.features, q.features) for q in chosen), default=0.0)
                v = (-sim + 0.25 * rng.random()) if free else sampled[p.id] - diversity * sim
                if v > best_v + 1e-12 or (abs(v - best_v) <= 1e-12 and best is not None and p.id < best.id):
                    best, best_v = p, v
            chosen.append(best)
            pool.remove(best)
        return chosen

    @staticmethod
    def _diverse(props: list[Proposal], k: int) -> list[Proposal]:
        chosen: list[Proposal] = [props[0]]
        while len(chosen) < k:
            best = min((p for p in props if p not in chosen), key=lambda p: (max(jaccard(p.features, q.features) for q in chosen), p.id))
            chosen.append(best)
        return chosen

    def pick(self, path: str, candidates: Sequence[tuple[str, float]], family: str) -> str:
        """Choose one value among ``(value, base_score)`` candidates: the base score (e.g. lexicon votes) plus half the taste
        logit of ``<family>:<value>``. With no taste it returns the base winner (ties alphabetical)."""
        ranked = sorted(candidates, key=lambda c: (-(c[1] + 0.5 * self.logit(f"{family}:{c[0]}")), str(c[0])))
        return ranked[0][0]

    # ------------------------------------------------------------------ transparency and control
    def explain(self, top: int = 12, min_evidence: float = 0.0) -> dict:
        rows = []
        for f in self.counts:
            ev = self.evidence(f)
            if ev < min_evidence:
                continue
            rows.append({"feature": f, "axis": axis_of(f), "weight": round(self.weight(f), 3), "chosen": round(self.counts[f][0], 2),
                         "passed_over": round(self.counts[f][1], 2), "active": ev >= MIN_EVIDENCE})
        liked = sorted([r for r in rows if r["weight"] > 0.5], key=lambda r: (-r["weight"], r["feature"]))[:top]
        disliked = sorted([r for r in rows if r["weight"] < 0.5], key=lambda r: (r["weight"], r["feature"]))[:top]
        return {"choices": self.choices, "enabled": self.enabled, "features": len(rows), "likes": liked, "dislikes": disliked}

    def markdown(self, top: int = 8) -> str:
        e = self.explain(top)
        if not e["choices"]:
            return "Todavía no sé nada de tu gusto: no has elegido entre propuestas.\n"
        out = [f"## Lo que he aprendido de tu gusto ({e['choices']} elecciones)", ""]
        out += ["**Te inclinas por:** " + (", ".join(f"{r['feature']} ({r['weight']:.2f})" for r in e["likes"]) or "—"),
                "**Sueles evitar:** " + (", ".join(f"{r['feature']} ({r['weight']:.2f})" for r in e["dislikes"]) or "—"), "",
                "Peso 0,5 = neutro. Solo cuentan los rasgos con evidencia suficiente. Puedes borrar cualquiera o todo."]
        return "\n".join(out) + "\n"

    def set_weight(self, feature: str, weight: float, strength: float = 6.0) -> None:
        """Let the person correct it: pin ``feature`` near ``weight`` (0..1) with ``strength`` of evidence (the 1,1 prior pulls the
        result a little towards 0.5: 0.9 with strength 6 reads back as 0.8)."""
        weight = min(max(float(weight), 0.02), 0.98)
        self.counts[feature] = [weight * strength, (1 - weight) * strength]

    def forget(self, feature: str | None = None, prefix: str | None = None) -> int:
        """Erase one feature, every feature with a prefix (``look:``) or, with no argument, everything. Returns how many."""
        if feature is None and prefix is None:
            n = len(self.counts)
            self.counts.clear()
            self.log.clear()
            self.choices = 0
            return n
        keys = [k for k in self.counts if k == feature or (prefix is not None and k.startswith(prefix))]
        for k in keys:
            del self.counts[k]
        return len(keys)
