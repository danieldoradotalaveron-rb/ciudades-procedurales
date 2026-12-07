"""Key-fit support: what screen shape each library element can produce (K0), the base of K1/K3, and the shape
decomposition of a key silhouette (K1, ``decompose.py``).

    from src.keyfit import footprint_of, catalog, candidates_for_blob
    from src.keyfit.decompose import decompose, classify, describe

See ``footprints.py`` for the data model and ``python -m src.keyfit footprints`` for the table.
"""
from __future__ import annotations

from .footprints import (FAMILIES, Footprint, candidates_for_blob, catalog, footprint_of, list_elements)

__all__ = ["FAMILIES", "Footprint", "candidates_for_blob", "catalog", "footprint_of", "list_elements"]
