"""Isolated preview of paper_drift: python -m src.layers.library.paper_drift.preview [--t 1 5 9] [--out f.png]"""
from src.layers.library._preview import cli
from src.layers.library.paper_drift.layer import PaperDrift

BLOCK = {"count": 120, "wind_deg": 25, "wind_mps": 3.0, "height_m": [0.5, 14],
         "bands": [{"depth_m": [6, 30], "share": 2}, {"depth_m": [30, 90], "share": 2}, {"depth_m": [90, 250], "share": 1}],
         "gust": {"amp_m": 4.0, "cycles": 2, "lift_m": 1.5}, "intensity": 0.45}

if __name__ == "__main__":
    cli("paper_drift", BLOCK, PaperDrift, [1.0, 5.0, 9.0])
