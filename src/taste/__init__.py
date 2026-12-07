"""Taste memory (G6): what the user picks in STUDIO rounds biases the next proposals, visibly and reversibly.

    from src.taste import TasteMemory, Proposal, features_of
    mem = TasteMemory.load()                      # ~/.local/share/paris-after-collapse/taste.json, or $PAC_TASTE
    mem.record(Proposal.of("p3", feats3), [Proposal.of(...), ...], axis="aesthetic", round_id="look-2")
    best = mem.rank(candidates, k=5, seed=round_seed, axis="aesthetic")
    print(mem.markdown());  mem.forget(prefix="look:");  mem.save()
"""
from .features import AXIS_OF, axis_of, features_of  # noqa: F401
from .memory import MIN_EVIDENCE, Proposal, TasteMemory, default_path, jaccard  # noqa: F401
