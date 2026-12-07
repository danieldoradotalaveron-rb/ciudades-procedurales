"""python -m src.cli new <slug> --keys k1.png,k2.png,k3.png --place "..." [--times 2.5,8.6,12.4] [--latlon lat,lon]"""
from __future__ import annotations

import argparse

NAME = "new"
HELP = "create a scene from a prompt, a place and three key silhouettes, then validate it"
NEEDS_SCENE = False


def add_arguments(p):
    p.add_argument("slug", help="new scene folder under scenes/")
    p.add_argument("--keys", required=True, help="three image paths, comma separated (k1,k2,k3)")
    p.add_argument("--times", default=None, help="three key times in seconds, e.g. 2.5,8.6,12.4 (default: proposed)")
    p.add_argument("--place", default="", help="place name, geocoded with Nominatim (cached)")
    p.add_argument("--latlon", default=None, help="lat,lon of the look-at point (skips geocoding)")
    p.add_argument("--brief", default="", help="the request text, copied to brief.md")
    p.add_argument("--region", default=None, help="regional profile under presets/regions")
    p.add_argument("--landmark", default=None, help="hero landmark preset <type>/<name> under presets/landmarks")
    p.add_argument("--layout", action=argparse.BooleanOptionalAction, default=True,
                   help="fill the layer blocks with `cli layout` when the scene folder has OSM data (default on)")
    p.add_argument("--look", default=None, help="look preset under presets/looks")
    p.add_argument("--mood", default=None, help="mood under presets/moods (`cli mood --list`), applied after the scene is created")


def _floats(s, n, what):
    try:
        v = [float(x) for x in s.split(",")]
    except ValueError:
        raise SystemExit(f"{what}: numbers separated by commas, got {s!r}")
    if len(v) != n:
        raise SystemExit(f"{what}: {n} values expected, got {len(v)}")
    return v


def run(a) -> int:
    from src.agent.new_scene import NewSceneError, create_scene
    keys = [k for k in a.keys.split(",") if k]
    try:
        res = create_scene(a.slug, keys, a.place,
                           times=_floats(a.times, 3, "--times") if a.times else None,
                           latlon=tuple(_floats(a.latlon, 2, "--latlon")) if a.latlon else None,
                           brief=a.brief, region=a.region, look=a.look, mood=a.mood, landmark=a.landmark, layout=a.layout)
    except NewSceneError as e:
        print(f"[new] {e}")
        return 2
    for w in res["warnings"]:
        print("  WARN ", w)
    for e in res["errors"]:
        print("  ERROR", e)
    for n in res["notes"]:
        print(f"[new] {n}")
    print(f"[new] hero: {res['hero']}")
    print(f"[new] {res['root']} ({res['geocoded']}); brief.md lists the pending decisions")
    print(f"[scene] {a.slug}: " + ("OK" if not res["errors"] else f"{len(res['errors'])} error(s)"))
    return 1 if res["errors"] else 0
