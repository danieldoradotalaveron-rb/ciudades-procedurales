"""STUDIO <-> the taste memory (src/taste, agent G): features of a proposal, taste-biased selection of the five, and the
record of what was chosen among what was shown. The memory is a plain file the user can read, edit and erase
(``GET/POST /api/taste``); with it disabled or empty the selection is the plain farthest-point one."""
from __future__ import annotations

import functools
from typing import Sequence

import numpy as np

from src.studio import rounds as R

STAGE_AXIS = {"look": "aesthetic", "text": "aesthetic", "camera": "aesthetic", "brief": "aesthetic", "planes": "structural",
              "subject": "structural", "place": "structural", "timeline": "narrative", "intent": None}
AXES = ("structural", "aesthetic", "narrative")


def memory():
    from src.taste import TasteMemory
    return TasteMemory.load()


@functools.lru_cache(maxsize=1)
def _default_features() -> frozenset[str]:
    from src.grammar.intent import Intent
    from src.taste import features_of
    return frozenset(features_of(Intent(prompt="studio"), None))


def patch_features(patch: dict) -> list[str]:
    """The parameter bins (grading.saturation=low...) a merge patch sets, in the memory's own vocabulary."""
    from src.grammar.intent import Intent
    from src.taste import features_of
    return sorted(set(features_of(Intent(prompt="studio"), patch or {})) - _default_features())


def features_for(cand: dict) -> list[str]:
    return sorted(set(cand.get("features") or []) | set(patch_features(cand["patch"])))


def pick(cands: Sequence[dict], feats: np.ndarray, anchor, k: int, seed: int, axis: str | None) -> tuple[list[int], bool]:
    """Indices of the ``k`` to show, and whether taste took part. Taste (Thompson sampling with a third of the round kept
    for the most different) when the memory has learnt something; otherwise the farthest-point spread of the thumbnails."""
    if len(cands) <= k:
        return list(range(len(cands))), False
    mem = memory()
    if mem.enabled and mem.counts:
        from src.taste import Proposal
        props = [Proposal.of(f"{i}", c["features"]) for i, c in enumerate(cands)]
        got = mem.rank(props, k=k, seed=seed, axis=axis)
        return [int(p.id) for p in got], True
    return R.farthest_point(feats, k, anchor=anchor), False


def record_choice(rnd: dict, n: int) -> bool:
    """The user chose proposal ``n`` of ``rnd`` among the ones shown: teach the memory (only the round's axis learns)."""
    mem = memory()
    if not mem.enabled:
        return False
    from src.taste import Proposal
    shown = [Proposal.of(f"{rnd['id']}.{i}", p.get("features") or []) for i, p in enumerate(rnd["proposals"], 1)]
    if not any(p.features for p in shown):
        return False
    mem.record(shown[n - 1], shown, axis=rnd.get("axis"), round_id=rnd["id"])
    mem.save()
    return True
