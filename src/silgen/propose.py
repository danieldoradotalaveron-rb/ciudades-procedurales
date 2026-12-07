"""propose_keys: sets of three silhouettes offered to the user as a starting point (STUDIO, K7d).

    propose_keys(intent="catedral entre humo", n=5, tone="melancholic") -> [KeySet, ...]

These are SUGGESTIONS. Nothing here writes into a scene or becomes a key: the user picks a set, may retouch it, and only
then does the caller (STUDIO) copy it into `scenes/<slug>/keys/` (`KeySet.save`). Sets pass the key contract
(540x960, pure black and white) and come with the times the mapping suggests, the family/hero/event they were drawn
from, whether they are on theme, and the library gaps the choice would open (so the user is not sold what the library
cannot build). Deterministic in `seed`.
"""
from __future__ import annotations

import io
import json
import random
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .families import EVENTS_NEW, EVENTS_V1, FAMILIES
from .frame import PHASES, render_view
from .pack import PRESETS, build_scene

PROGRESSIONS = ("approach", "pull_back", "hold")
TONES = ("melancholic", "tense", "epic", "calm")
VIEWS = ("elevation", "perspective")


@dataclass
class KeySet:
    id: str
    pngs: list[bytes]
    family: str
    hero: str
    event: str
    tone: str
    progression: str
    view: str
    seed: int
    on_theme: bool
    key_times_s: list[float]
    why: str
    gaps: list[str] = field(default_factory=list)
    suggestion: bool = True

    def meta(self) -> dict:
        return {k: getattr(self, k) for k in ("id", "family", "hero", "event", "tone", "progression", "view", "seed",
                                              "on_theme", "key_times_s", "why", "gaps", "suggestion")}

    def save(self, directory: Path | str) -> list[Path]:
        """Writes k1.png, k2.png, k3.png and propose.json. Call it only once the user has chosen this set."""
        d = Path(directory)
        d.mkdir(parents=True, exist_ok=True)
        paths = []
        for i, b in enumerate(self.pngs, 1):
            (d / f"k{i}.png").write_bytes(b)
            paths.append(d / f"k{i}.png")
        (d / "propose.json").write_text(json.dumps(self.meta(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return paths


def _vocab() -> dict:
    return json.loads((PRESETS / "vocabulary.json").read_text(encoding="utf-8"))


def _hits(text: str, table: dict[str, list[str]]) -> list[str]:
    return [k for k, words in table.items() if any(w in text for w in words)]


def _png(im) -> bytes:
    b = io.BytesIO()
    im.save(b, format="PNG", optimize=True)
    return b.getvalue()


def _phases(view: str, progression: str):
    from . import persp
    ph = persp.PHASES if view == "perspective" else PHASES
    if progression == "pull_back":
        return list(reversed(ph))
    if progression == "hold":
        return [ph[1], ph[1], ph[1]]
    return list(ph)


def propose_keys(intent: str | None = None, family: str | None = None, tone: str | None = None,
                 progression: str = "approach", n: int = 5, seed: int = 0, view: str = "elevation",
                 allow_stress: bool = False) -> list[KeySet]:
    """Up to `n` distinct sets (distinct family/hero pairs). `family`, `tone` and the words of `intent` narrow the
    choice; without them the sets spread over the on-theme families. Never uses the 36 scenes of pack_v1."""
    from src.silbench import mapping
    if progression not in PROGRESSIONS:
        raise ValueError(f"progression must be one of {PROGRESSIONS}")
    if view not in VIEWS:
        raise ValueError(f"view must be one of {VIEWS}")
    if tone is not None and tone not in TONES:
        raise ValueError(f"tone must be one of {TONES}")
    if family is not None and family not in FAMILIES:
        raise ValueError(f"unknown family {family!r}")
    voc, text = _vocab(), (intent or "").lower()
    if tone is None:
        found = _hits(text, voc["tone_words"])
        tone = found[0] if found else "melancholic"
    fam_pool = [family] if family else (_hits(text, voc["families"]) or sorted(FAMILIES))
    fam_pool = [f for f in fam_pool if allow_stress or FAMILIES[f]["on_theme"]]
    ev_pool = [e for e in _hits(text, voc["events"]) if e in EVENTS_V1 + EVENTS_NEW] or voc["tones"][tone]
    rnd = random.Random(zlib.crc32(f"{intent}|{family}|{tone}|{view}".encode()) + seed)
    heroes_fit = mapping.load_mapping()["heroes"]
    pairs = [(f, h) for f in fam_pool for h in FAMILIES[f]["heroes"]]
    rnd.shuffle(pairs)
    pairs.sort(key=lambda p: heroes_fit[p[1]]["fit"] == "gap")        # the library can build these heroes first
    chosen, seen = [], set()
    for f, h in pairs:                                                # first one set per family, then repeats
        if f not in seen:
            chosen.append((f, h))
            seen.add(f)
    chosen += [p for p in pairs if p not in chosen]
    out = []
    for f, h in chosen[:n]:
        event = rnd.choice(ev_pool)
        idx = 10_000 + rnd.randrange(1_000_000)                      # scene index far from pack_v1's 36
        spec = {"slug": f"proposal-{len(out) + 1}", "family": f, "hero": h, "event": event, "title": f"Proposal {len(out) + 1}"}
        scene = build_scene(idx, spec)
        pngs = [_png(render_view(scene, i, view, None, ph)[0]) for i, ph in enumerate(_phases(view, progression))]
        plan = mapping.plan_for(scene)
        why = (f"{f.replace('_', ' ')} with a {h} as hero and {event.replace('_', ' ')}; tone {tone}; "
               f"{progression.replace('_', ' ')} over the three keys")
        out.append(KeySet(f"{len(out) + 1}-{f}-{h}-{event}", pngs, f, h, event, tone, progression, view, scene["seed"],
                          plan.on_theme, plan.key_times_s, why, [f"[{g.ask}] {g.kind} {g.name}: {g.text}" for g in plan.gaps]))
    return out
