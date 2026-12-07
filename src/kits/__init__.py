"""Recursive generator kits (contract v2, src/kits/base.py): cathedral, brutalist_block, industrial_plant, tower, ruin_field.

    from src.kits import build
    res = build("cathedral", "gothic_twin_spire", seed=3, state=0.5)

Every kit comes with presets in ``presets/kits/<kit>/``, deterioration states, sockets, declared behaviours and a
silhouette footprint. See docs/KITS.md.
"""
from .base import (Behaviour, KitResult, Socket, attach, build, discover, footprint, list_presets, load_preset,  # noqa: F401
                   mask_iou, state_name)
