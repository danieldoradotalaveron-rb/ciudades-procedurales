"""Isolated preview of bird_flock (wheel flocks, then a takeoff): python -m src.layers.library.bird_flock.preview"""
import sys

from src.layers.library._preview import cli
from src.layers.library.bird_flock.layer import BirdFlock

WHEEL = {"mode": "wheel", "count": 60, "flocks": 2, "anchor": {"fwd_m": 260, "lat_m": 10, "h_m": 70}, "radius_m": 60, "spread_m": 14}
TAKEOFF = {"mode": "takeoff", "count": 70, "anchor": {"fwd_m": 160, "lat_m": -20, "h_m": 8}, "t_s": 3.0, "dur_s": 8.0,
           "heading_deg": 70, "spread_m": 8}

if __name__ == "__main__":
    mode = "takeoff" if "--takeoff" in sys.argv else "wheel"
    sys.argv = [a for a in sys.argv if a != "--takeoff"]
    cli("bird_flock", TAKEOFF if mode == "takeoff" else WHEEL, BirdFlock, [3.3, 4.5, 6.5] if mode == "takeoff" else [1.0, 5.0, 9.0])
