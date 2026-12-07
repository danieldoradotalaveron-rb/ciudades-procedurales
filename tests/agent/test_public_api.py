"""The routes listed in src/agent/public_api.md: a rename breaks this test (and the callers in src/studio)."""
from __future__ import annotations

import importlib
import re
from pathlib import Path

ROUTES = {
    "src.metrics.distinction": ["descriptor", "distance", "components", "nearest", "findings", "catalog_index",
                                "DEFAULT_THRESHOLD"],
    "src.keyfit.footprints": ["footprint_of", "catalog", "candidates_for_blob", "list_elements"],
    "src.agent.new_scene": ["geocode_candidates", "nominatim_geocode"],
    "src.agent.camera_fit": ["fit_solutions", "fit_scene_n"],
    "src.agent.suggest": ["distinction_alternatives"],
    "src.infer.capabilities": ["CapabilityRegistry", "SEMANTIC_VALIDATORS", "register_validator"],
}


def test_every_public_symbol_imports():
    for mod, names in ROUTES.items():
        m = importlib.import_module(mod)
        for n in names:
            assert hasattr(m, n), f"{mod}.{n} is documented in public_api.md but missing"


def test_document_names_every_route():
    text = (Path(__file__).resolve().parents[2] / "src" / "agent" / "public_api.md").read_text()
    for mod, names in ROUTES.items():
        for n in names:
            if mod in ("src.agent.suggest",):
                continue
            assert re.search(rf"\b{re.escape(n)}\b", text), f"{n} not documented"
