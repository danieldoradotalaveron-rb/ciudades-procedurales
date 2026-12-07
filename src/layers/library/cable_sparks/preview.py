"""Isolated preview of cable_sparks (night backdrop): python -m src.layers.library.cable_sparks.preview"""
from src.layers.library._preview import cli
from src.layers.library.cable_sparks.layer import CableSparks

BLOCK = {"points": [{"fwd_m": 55, "lat_m": -8, "h_m": 0.5}, {"fwd_m": 110, "lat_m": 25, "h_m": 5.0}],
         "t_s": [3.0, 8.0], "burst_s": [0.5, 0.9], "sparks": 28, "glow_m": 3.0, "intensity": 0.9}

if __name__ == "__main__":
    cli("cable_sparks", BLOCK, CableSparks, [3.02, 3.12, 3.3, 8.05], bg="night")
