"""Helpers of the cities smoke test (tests/test_cities_smoke.py). No place is named here: the city table is data.

A smoke scene is made only with the public commands (``cli new`` -> patch the hero landmark -> ``cli fetch``
-> ``cli layout --write`` (layout needs the fetched place data)), then one blocking frame is rendered and its AOV is checked.

``python -m src.agent.smoke aov <slug> --frame 0 --out file.npz`` renders one blocking frame on the GPU and stores the
AOV (src/rendering/aov) so the checks run in the test process without a GL context.

The "nothing floats" check (cheap, from the AOV only): a structure pixel (material in STRUCTURE) floats when the same
image column holds a patch of sky (material 0, at least 9x9 px) BELOW it. The camera of a scene looks down on the city, so everything that
stands on the ground has ground, road, water or park under it in the column; a hovering block leaves sky below. The
check passes when floating pixels are at most FLOAT_MAX of the structure pixels (arches and bridge decks leave a few).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
STRUCTURE = (5, 6, 7, 8, 14, 17, 18, 19, 25, 26)       # facade, roof, chimney, tower, bridge, far, glass, antenna, stone, metal
FLOAT_MAX = 0.01
SKY_OPEN_PX = 9
BUILDING_MIN_FRAC = 0.02                                # share of the frame that must be building materials
# NOT "hero": that id is silently not drawn (it collides with an engine buffer name; see Coordinación).
LANDMARK_ID = "main_landmark"
FOCUS_MIN_PX = 40                                        # art-resolution pixels of the landmark that must be seen


def cli(*args, check=True, timeout=1800):
    """Run ``python -m src.cli`` from the repository root; returns the CompletedProcess."""
    env = dict(os.environ, PYTHONPATH="", PYOPENGL_PLATFORM=os.environ.get("PYOPENGL_PLATFORM", "egl"))
    r = subprocess.run([sys.executable, "-m", "src.cli", *map(str, args)], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"cli {' '.join(map(str, args))} failed ({r.returncode}):\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r


def make_keys(folder: Path):
    """Three provisional black-on-white silhouettes (a tall mass, a ring, a low band)."""
    from PIL import Image, ImageDraw
    folder.mkdir(parents=True, exist_ok=True)
    W, H = 1080, 1920
    out = []
    for i, draw_fn in enumerate((
            lambda d: d.polygon([(440, 1500), (540, 500), (640, 1500)], fill=0),
            lambda d: d.ellipse([240, 700, 840, 1300], outline=0, width=120),
            lambda d: d.rectangle([100, 1100, 980, 1500], fill=0))):
        im = Image.new("L", (W, H), 255)
        draw_fn(ImageDraw.Draw(im))
        p = folder / f"k{i + 1}.png"
        im.save(p)
        out.append(p)
    return out


OSM_FILES = ("buildings", "roads", "land", "landmarks", "coast")


def osm_cache(city: dict) -> Path:
    return Path.home() / ".cache" / "pac" / "smoke" / f"osm_{city['lat']:.4f}_{city['lon']:.4f}"


def landmark_patch(city: dict) -> dict:
    lm = city["landmark"]
    # `cli new` may already have picked a hero from the catalog and aimed the camera at its id; the patch replaces
    # the landmark list, so the camera must be re-pointed at the replacement or the id would dangle.
    # `material` (stone|metal) is declared because the engine's focus materials default to stone whatever the generator
    # draws; `replaces_osm` hides a monument that OSM already extrudes at the same spot. Both come from the city table.
    hero = {"id": LANDMARK_ID, "type": lm["type"], "preset": lm["preset"], "at": {"xy": [0.0, 0.0]}, "role": "hero"}
    hero.update({k: v for k, v in lm.items() if k in ("material", "replaces_osm", "yaw_deg")})
    return {"landmarks": [hero],
            "camera": {"look_at": {"landmark": LANDMARK_ID}}}


def setup_city(slug: str, city: dict, tmp: Path) -> dict:
    """Create, place the landmark, lay out and fetch. Returns the log of each step (stdout tails)."""
    keys = make_keys(tmp / "keys")
    log = {}
    r = cli("new", slug, "--keys", ",".join(map(str, keys)), "--latlon", f"{city['lat']},{city['lon']}",
            "--place", city["place"], "--region", city["region"], "--brief", "provisional keys (smoke test)")
    log["new"] = r.stdout
    patch = tmp / "landmark.patch.json"
    patch.write_text(json.dumps(landmark_patch(city)))
    log["apply"] = cli("apply", slug, patch).stdout
    cache = osm_cache(city)
    for f in cache.glob("*.json"):                      # the engine caches OSM per scene; keep a copy per place in ~/.cache/pac
        (ROOT / "scenes" / slug / "data").mkdir(parents=True, exist_ok=True)
        shutil.copy(f, ROOT / "scenes" / slug / "data" / f.name)
    try:
        log["fetch"] = cli("fetch", slug).stdout        # layout reads the place data, so fetch comes first
    finally:
        cache.mkdir(parents=True, exist_ok=True)
        for name in OSM_FILES:
            src = ROOT / "scenes" / slug / "data" / f"{name}.json"
            if src.exists():
                shutil.copy(src, cache / src.name)
    log["layout"] = cli("layout", slug, "--write").stdout
    return log


def render_aov(slug: str, frame: int, out: Path):
    """GPU half, in its own process (EGL). The scene is chosen with $SCENE."""
    env = dict(os.environ, PYTHONPATH="", SCENE=slug, PYOPENGL_PLATFORM="egl")
    r = subprocess.run([sys.executable, "-m", "src.agent.smoke", "aov", slug, "--frame", str(frame), "--out", str(out)],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError(f"aov render failed ({r.returncode}):\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")


def building_fraction(aov: dict) -> float:
    mat = aov["gbuf"][1][..., 3]
    return float(np.isin(np.rint(mat), (5, 6, 17, 18)).mean())


def floating_fraction(aov: dict) -> float:
    """Share of structure pixels with sky somewhere below them in their column (see the module docstring)."""
    import cv2
    mat = np.rint(aov["gbuf"][1][..., 3])
    # sky = material 0 (depth 0; water is ground material 1). A 9x9 opening drops slits between far towers and the
    # few-pixel gaps at silhouette edges, which are not hovering geometry.
    sky = cv2.morphologyEx((mat < 0.5).astype(np.uint8), cv2.MORPH_OPEN, np.ones((SKY_OPEN_PX, SKY_OPEN_PX), np.uint8)) > 0
    struct = np.isin(mat, STRUCTURE)
    sky_below = np.flipud(np.cumsum(np.flipud(sky), axis=0)) > 0      # any sky at or below this row
    n = struct.sum()
    return float((struct & sky_below).sum() / n) if n else 0.0


def check_aov(aov: dict, cfg: dict) -> dict:
    from src.pipeline.masks import focus_mask
    seen, cov = focus_mask(aov, cfg)
    return {"building_frac": building_fraction(aov), "focus_px": int(seen.sum()), "focus_cov_px": int(cov.sum()),
            "floating_frac": floating_fraction(aov)}


def _main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["aov"])
    ap.add_argument("slug")
    ap.add_argument("--frame", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    os.environ["SCENE"] = a.slug
    from src.core.common import load_config
    from src.render_frame import FrameContext
    from src.rendering import aov as aovmod
    ctx = FrameContext(load_config(), stage="blocking")
    aovmod.save(Path(a.out), ctx.render_aov(a.frame))
    print(f"[smoke] aov {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
