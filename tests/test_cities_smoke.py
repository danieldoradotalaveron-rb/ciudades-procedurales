"""Cities smoke test: opt-in (PAC_SMOKE=1), it uses the GPU and the network (Overpass, Nominatim-free, DEM tiles).

    PAC_SMOKE=1 pytest tests/test_cities_smoke.py            # all cities
    PAC_SMOKE=1 pytest tests/test_cities_smoke.py -k lisbon  # one

For each new city: cli new -> landmark -> cli layout --write -> cli fetch -> one `blocking` frame -> checks (buildings,
landmark in frame, nothing floating, no errors). Paris is the real scene and nothing is created for it.
The city table is data; src/agent/smoke.py has no place names. Scenes are scenes/smoke-<city>/ (git-ignored).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.agent import smoke

ROOT = smoke.ROOT
pytestmark = pytest.mark.skipif(os.environ.get("PAC_SMOKE") != "1", reason="opt-in: set PAC_SMOKE=1 (GPU + network)")

# place name, look-at point (the landmark stands there), region preset id, landmark generator + preset
CITIES = {
    "barcelona": dict(place="Sagrada Familia, Barcelona", lat=41.40363, lon=2.17436, region="barcelona",
                      landmark=dict(type="spire_cluster", preset="sagrada_familia", material="stone",
                                    replaces_osm={"ids": [], "names_contain": ["Sagrada Fam"]})),
    "new-york": dict(place="Brooklyn Bridge, New York", lat=40.70610, lon=-73.99690, region="new_york",
                     landmark=dict(type="bridge", preset="suspension_two_towers", material="metal")),
    "tokyo": dict(place="Tokyo Tower, Tokyo", lat=35.65861, lon=139.74544, region="tokyo",
                  landmark=dict(type="lattice_tower", preset="wide_base_antenna", material="metal")),
    "lisbon": dict(place="Pantheon, Lisbon", lat=38.71533, lon=-9.12475, region="lisbon",
                   landmark=dict(type="dome", preset="drum_lantern_renaissance", material="stone")),
}
PARIS = "paris-after-collapse"


def _gpu_or_skip():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("no GPU (nvidia-smi unavailable)")
    if r.returncode != 0:
        pytest.skip("no GPU (nvidia-smi failed)")
    if int(r.stdout.split()[0]) > 85:
        pytest.skip("GPU busy (>85%); block A owns it, retry later")


def _network_or_skip():
    import socket
    try:
        socket.create_connection(("overpass-api.de", 443), timeout=10).close()
    except OSError:
        pytest.skip("no network (overpass-api.de unreachable)")


def _check(slug, tmp):
    _gpu_or_skip()
    r = smoke.cli("frame", slug, "--frames", "0", "--stage", "blocking", "--no-text")
    assert "Traceback" not in r.stdout + r.stderr
    assert (ROOT / "scenes" / slug / "previews" / "frames" / "blocking_f0000.png").exists()
    npz = tmp / "aov.npz"
    smoke.render_aov(slug, 0, npz)
    os.environ["SCENE"] = slug
    from src.core.common import load_config
    from src.rendering import aov
    res = smoke.check_aov(aov.load(npz), load_config())
    print(f"[smoke] {slug}: {res}")
    assert res["building_frac"] >= smoke.BUILDING_MIN_FRAC, f"no buildings in frame: {res}"
    assert res["focus_px"] >= smoke.FOCUS_MIN_PX, f"landmark not in frame: {res}"
    assert res["floating_frac"] <= smoke.FLOAT_MAX, f"floating structure: {res}"


@pytest.mark.parametrize("city", sorted(CITIES))
def test_new_city(city, tmp_path):
    _network_or_skip()
    _gpu_or_skip()
    slug = f"smoke-{city}"
    d = ROOT / "scenes" / slug
    if d.exists():
        shutil.rmtree(d)                                   # a smoke scene is disposable (git-ignored)
    smoke.setup_city(slug, CITIES[city], tmp_path)
    v = smoke.cli("validate", slug, check=False)
    assert v.returncode == 0, v.stdout + v.stderr
    _check(slug, tmp_path)


def test_paris(tmp_path):
    if not (ROOT / "scenes" / PARIS / "data" / "features_local.json").exists():
        pytest.skip("the real Paris scene has no local data in this checkout")
    _check(PARIS, tmp_path)
