"""`cli new`: from a request (prompt, place, three silhouette keys) to a valid scene folder.

    create_scene(slug, keys=[k1, k2, k3], place="...", ...) -> dict

The scene is written to ``<scenes_root>/<slug>/``: ``keys/k1..k3.png`` (prepared with ``src.keys_prep``),
``scene.json`` (version 2, from ``presets/scene_templates/default.json``), ``translations.json`` and ``brief.md``.
Nothing about a particular place lives here: the template and the presets are data, the place comes from the
request. A failed key or an unknown preset leaves no folder behind.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

PRESETS = Path(__file__).resolve().parents[2] / "presets"
GENERIC_REGION = "generic"      # presets/regions/generic.json: neutral profile used when `--region` is not given (if the file exists)
TEMPLATE = PRESETS / "scene_templates" / "default.json"
CACHE = Path.home() / ".cache" / "pac" / "nominatim"
USER_AGENT = "pac-scene-generator/1.0 (+https://github.com/danieldoradotalaveron-rb/ciudades-procedurales; scene geocoding)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
M_PER_DEG = 111320.0

Geocoder = Callable[[str], dict]      # place name -> {"lat", "lon", "display_name"} (+ optional country_code, state,
#                                       iso3166_2, osm_type, osm_id, name, category: used when present)


class NewSceneError(Exception):
    """The request cannot become a scene; the message says why and what to do."""


def nominatim_geocode(place: str, cache_dir: Path | None = None, opener=urllib.request.urlopen) -> dict:
    """First Nominatim hit for `place`, cached on disk by query (usage policy: identifiable UA, 1 request/s)."""
    cache_dir = Path(cache_dir) if cache_dir else CACHE
    f = cache_dir / (hashlib.sha1(place.strip().lower().encode()).hexdigest() + ".json")
    old = json.loads(f.read_text()) if f.exists() else None
    if old and "country_code" in old:
        return old
    url = NOMINATIM + "?" + urllib.parse.urlencode({"q": place, "format": "jsonv2", "limit": 1, "addressdetails": 1})
    try:
        time.sleep(1.0)
        with opener(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as r:
            hits = json.loads(r.read().decode())
    except OSError:
        if old:                                   # cache from before the country fields: still usable offline
            return old
        raise
    if not hits:
        raise NewSceneError(f"Nominatim found nothing for {place!r}; pass --latlon lat,lon")
    h = hits[0]
    addr = h.get("address", {})
    out = {"lat": float(h["lat"]), "lon": float(h["lon"]), "display_name": h.get("display_name", place),
           "country_code": str(addr.get("country_code", "")).upper(), "state": addr.get("state", ""),
           "iso3166_2": addr.get("ISO3166-2-lvl4", ""), "osm_type": h.get("osm_type", ""),
           "osm_id": h.get("osm_id", 0), "name": h.get("name", ""), "category": h.get("category", h.get("class", ""))}
    cache_dir.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False) + "\n")
    return out


def _hit_record(h: dict, place: str) -> dict:
    addr = h.get("address", {})
    return {"lat": float(h["lat"]), "lon": float(h["lon"]), "display_name": h.get("display_name", place),
            "country_code": str(addr.get("country_code", "")).upper(), "state": addr.get("state", ""),
            "iso3166_2": addr.get("ISO3166-2-lvl4", ""), "osm_type": h.get("osm_type", ""),
            "osm_id": h.get("osm_id", 0), "name": h.get("name", ""), "category": h.get("category", h.get("class", "")),
            "importance": float(h.get("importance", 0.0) or 0.0)}


def geocode_candidates(place: str, limit: int = 5, cache_dir: Path | None = None,
                       opener=urllib.request.urlopen) -> list[dict]:
    """Up to `limit` Nominatim hits for `place` (same cache dir, User-Agent and injectable `opener` as
    `nominatim_geocode`), best first: dicts with name, display_name, lat, lon, country_code, state, iso3166_2,
    osm_type, osm_id, category, importance. Cached on disk by (query, limit). Raises NewSceneError when empty."""
    limit = max(int(limit), 1)
    cache_dir = Path(cache_dir) if cache_dir else CACHE
    f = cache_dir / (hashlib.sha1(f"{place.strip().lower()}|candidates|{limit}".encode()).hexdigest() + ".json")
    if f.exists():
        return json.loads(f.read_text())
    url = NOMINATIM + "?" + urllib.parse.urlencode({"q": place, "format": "jsonv2", "limit": limit, "addressdetails": 1})
    time.sleep(1.0)
    with opener(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as r:
        hits = json.loads(r.read().decode())
    if not hits:
        raise NewSceneError(f"Nominatim found nothing for {place!r}; pass --latlon lat,lon")
    out = [_hit_record(h, place) for h in hits[:limit]]
    cache_dir.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False) + "\n")
    return out


def _offset(lat: float, lon: float, bearing_deg: float, dist_m: float) -> tuple[float, float]:
    b = math.radians(bearing_deg)
    return (lat + dist_m * math.cos(b) / M_PER_DEG,
            lon + dist_m * math.sin(b) / (M_PER_DEG * math.cos(math.radians(lat))))


def _preset(kind: str, name: str):
    f = PRESETS / kind / f"{name}.json"
    if not f.exists():
        have = sorted(p.stem for p in (PRESETS / kind).glob("*.json") if not p.stem.endswith(".schema"))
        raise NewSceneError(f"{kind}/{name}: no such preset; available: {have}")


def _landmark_preset(spec: str) -> tuple[str, str]:
    """`<type>/<preset>` (e.g. a file under presets/landmarks) -> (type, preset); NewSceneError if it does not exist."""
    kind, _, name = spec.partition("/")
    if not name or not (PRESETS / "landmarks" / kind / f"{name}.json").exists():
        have = sorted(f"{p.parent.name}/{p.stem}" for p in (PRESETS / "landmarks").glob("*/*.json"))
        raise NewSceneError(f"landmark {spec!r}: use <type>/<preset>; available: {have}")
    return kind, name


def build_scene(template: dict, *, slug: str, place_name: str, lat: float, lon: float, times: list[float],
                region: str | None = None, look: str | None = None, landmark: str | None = None,
                dem_sources: list[str] | None = None, sea_point: dict | None = None, osm_hero: dict | None = None) -> dict:
    """The scene.json dict (pure function of its inputs). ``osm_hero`` {"name", "id"}: extrude that OSM way as the hero."""
    t = copy.deepcopy(template)
    hints = t.pop("_new_scene")
    t.pop("_description", None)
    ext = list(t["extends"])
    if look:
        ext[0] = f"looks/{look}"
    if region:
        ext.insert(1, f"regions/{region}")
    t["extends"] = ext
    t["seed"] = int(hashlib.sha1(slug.encode()).hexdigest()[:6], 16) % 9000 + 1000
    t["place"]["name"] = place_name
    t["place"]["origin"] = {"lat": round(lat, 6), "lon": round(lon, 6)}
    from src.agent.place_data import dem_chain
    t["place"]["relief"]["sources"] = list(dem_sources or dem_chain(None)[0])
    if sea_point:
        t["place"]["sea_point"] = {"lat": sea_point["lat"], "lon": sea_point["lon"]}
    cam = t["camera"]
    cam["from"] = {"bearing_deg": hints["camera_bearing_deg"], "distance_m": hints["camera_distance_m"]}
    if landmark:
        kind, name = _landmark_preset(landmark)
        t["landmarks"] = [{"id": name, "type": kind, "preset": name, "at": {"xy": [0.0, 0.0]}, "yaw_deg": 0.0,
                           "material": "stone", "role": "hero", "floodlight": HERO_FLOODLIGHT}]
        cam["look_at"] = {"landmark": name, "z_m": hints["camera_look_z_m"]}
    elif osm_hero:
        t["place"]["osm"]["landmarks"] = [f"way({int(osm_hero['id'])});"]
        t["landmarks"] = [{"id": "hero", "type": "osm_extrude", "osm_name": osm_hero["name"],
                           "at": {"xy": [0.0, 0.0]}, "material": "stone", "role": "hero", "floodlight": HERO_FLOODLIGHT}]
        cam["look_at"] = {"landmark": "hero", "z_m": hints["camera_look_z_m"]}
    for k, tt in zip(t["keys"], times):
        k["t_s"] = tt
    for ev in t["timeline"]:
        if ev["id"] in hints["events_at_key"]:
            ev["t_s"] = times[hints["events_at_key"][ev["id"]]]
    for i, line in enumerate(hints["text_pending"], 1):
        t["text"][f"line{i}"]["text"] = line
    return t


HERO_FLOODLIGHT = 1.5      # facade floodlight of the hero landmark (1-2); it goes out with `landmark_lights_fail`


def _brief(slug, prompt, place_name, geo, times, proposed, scene, prepared, extra_pending, hero_note="") -> str:
    times_note = ("proposed by the generator (separated >= 2 s, away from the loop seam)" if proposed
                  else "given by the user")
    keys = "\n".join(f"- `k{i}`: t = {t} s, `keys/k{i}.png` (black {100 * r['black_ratio']:.1f}%"
                     + (", inverted" if r["inverted"] else "") + ")" for i, (t, r) in enumerate(zip(times, prepared), 1))
    pending = [
        "Key notes: what each silhouette shows (`keys[].note` in scene.json).",
        "Camera: bearing and distance are the template defaults; frame the subject with `cli frame`.",
        ("Subject: the hero is " + ", ".join(m.get("preset") or m.get("osm_name", m["id"]) for m in scene["landmarks"])
         + f" ({hero_note}); check its framing." if scene.get("landmarks") else
         f"Subject: no landmark ({hero_note}); the camera aims at the origin. Add a `landmarks` entry "
         "(presets/landmarks, `cli catalog --for ... --kind landmark`) if the idea has a hero."),
        "On-screen text: the four lines are placeholders (`scene.json` text and `translations.json`).",
        "Relief: `dem` with the source list above; the manifest records the source actually used. If none is "
        "reachable (offline) the relief falls to the analytic flat terrain: fetch again with network.",
        *extra_pending,
    ]
    return (f"# {slug}\n\n## Prompt\n\n{prompt or '(none given)'}\n\n## Place\n\n- name: {place_name}\n"
            f"- origin: {scene['place']['origin']['lat']}, {scene['place']['origin']['lon']} ({geo})\n"
            f"- extends: {', '.join(scene['extends'])}\n"
            f"- relief sources: {', '.join(scene['place']['relief'].get('sources', []))}\n\n## Keys\n\n{keys}\n\nTimes: {times_note}.\n\n"
            "## Pending decisions\n\n" + "\n".join(f"- [ ] {p}" for p in pending) + "\n\n## Changes\n\n")


def _run_layout(slug: str, root: Path) -> str:
    """Plan and apply the layer blocks with src.agent.layout (it reads the scene folder's OSM data)."""
    from src.agent.layout import layout_scene
    from src.agent.patch import apply_patch
    patch, report = layout_scene(slug)
    res = apply_patch(slug, patch, cmd="layout", skipped=report["skipped"])
    if not res["ok"]:
        with (root / "brief.md").open("a") as f:
            f.write("\nlayout refused: " + "; ".join(res["errors"][:3]) + "\n")
        return "refused"
    return f"applied ({len(report['skipped'])} skipped)"


def create_scene(slug: str, keys: list, place: str, *, times: list[float] | None = None,
                 latlon: tuple[float, float] | None = None, brief: str = "", region: str | None = None,
                 look: str | None = None, landmark: str | None = None, geocoder: Geocoder | None = None,
                 scenes_root: Path | None = None, water_finder=None, catalog=None, layout: bool = True,
                 layouter=None, mood: str | None = None) -> dict:
    """Create ``<scenes_root>/<slug>/`` and validate it. Returns {"root", "scene", "errors", "warnings", "geocoded"}.
    Raises NewSceneError when the request cannot become a scene (nothing is left on disk).

    Injectable for tests: ``geocoder`` (extra keys country_code/state/iso3166_2/osm_type/osm_id/name/category are
    used when present), ``water_finder(lat, lon) -> {"lat","lon","kind"} | None``, ``catalog(text) -> ranked
    landmark entries`` and ``layouter(slug, root) -> str`` (default: src.agent.layout when OSM data is in the folder).

    ``mood`` (a name in presets/moods) is applied last with src.agent.mood: look, atmosphere, damage, camera, plane
    recipes and events in one patch; without it nothing changes."""
    from src.agent import place_data
    from src.keys_prep import prepare_key
    from src.scene.schema import validate
    if scenes_root is None:
        from src.core.scene import SCENES as scenes_root
    scenes_root = Path(scenes_root)
    if not SLUG.match(slug):
        raise NewSceneError(f"slug {slug!r}: use lower-case letters, digits and hyphens")
    root = scenes_root / slug
    if root.exists():
        raise NewSceneError(f"{root} already exists; a new version of a scene is made with `cli version`")
    if len(keys) != 3:
        raise NewSceneError(f"exactly 3 key silhouettes are required, got {len(keys)}; "
                            "ask the user for them (PLAN.md, three key silhouettes)")
    generic_region = False
    if not region and (PRESETS / "regions" / f"{GENERIC_REGION}.json").exists():
        region, generic_region = GENERIC_REGION, True            # opt-in by file: no region given, none matched
    for kind, name in (("regions", region), ("looks", look)):
        if name:
            _preset(kind, name)
    if landmark:
        _landmark_preset(landmark)
    if mood:
        from src.agent import mood as moods
        try:
            moods.load(mood)
        except moods.MoodError as e:
            raise NewSceneError(str(e))
    template = json.loads(TEMPLATE.read_text())
    proposed = times is None
    if proposed:
        times = list(template["_new_scene"]["default_times_s"])
    if len(times) != 3:
        raise NewSceneError(f"3 key times are required, got {len(times)}")
    if latlon is None:
        if not place:
            raise NewSceneError("give --place or --latlon")
        g = (geocoder or nominatim_geocode)(place)
        lat, lon, geo = g["lat"], g["lon"], "geocoded: " + g.get("display_name", place)
    else:
        lat, lon = latlon
        geo, g = "given as --latlon", {}
    hints = template["_new_scene"]
    sources, chain_id = place_data.dem_chain(g)
    notes = ([f"no --region: neutral profile `regions/{region}` applied (production conventions; pass --region to override)"]
             if generic_region else []) + [f"DEM chain `{chain_id}` from presets/dem_sources.json" + (" (no country in the geocoder result)"
             if chain_id == "default" and not g.get("country_code") else "")]
    try:
        water = (water_finder or place_data.overpass_water_finder)(lat, lon)
    except Exception as e:                                       # offline / Overpass busy: the scene is still valid
        water = None
        notes.append(f"water lookup failed ({type(e).__name__}); `place.sea_point` is pending: `cli fetch` derives the coast anyway; add it by hand if the frame has sea")
    sea = water if water and water.get("kind") == "sea" else None
    if sea:
        notes.append(f"sea found {water['distance_m']} m from the origin: `place.sea_point` set")
    elif water:
        notes.append(f"fresh water found {water['distance_m']} m from the origin; no sea_point needed")
    hero, hero_note = None, ""
    if landmark:
        hero_note = "given with --landmark"
    else:
        hero = place_data.choose_hero(" ".join([brief or "", place or "", g.get("display_name", "")]), g, hints, catalog)
        if "preset" in hero:
            landmark, hero_note = hero["preset"], f"chosen from the catalog, score {hero['score']}"
        elif "osm" in hero:
            hero_note = f"the geocoded OSM way {hero['osm']['id']} extruded; {hero['why']}"
        else:
            hero_note = hero["none"]
    out = template["output"]
    try:
        root.mkdir(parents=True)
        prepared, errors = [], []
        for i, src in enumerate(keys, 1):
            r = prepare_key(src, root / "keys" / f"k{i}.png", out["width"], out["height"])
            prepared.append(r)
            errors += r["errors"]
        if errors:
            raise NewSceneError("key silhouettes rejected:\n  " + "\n  ".join(errors))
        scene = build_scene(template, slug=slug, place_name=place or f"{lat:.4f}, {lon:.4f}", lat=lat, lon=lon,
                            times=list(times), region=region, look=look, landmark=landmark, dem_sources=sources,
                            sea_point=sea, osm_hero=(hero or {}).get("osm"))
        (root / "scene.json").write_text(json.dumps(scene, indent=2, ensure_ascii=False) + "\n")
        pend = template["_new_scene"]["text_pending"]
        (root / "translations.json").write_text(json.dumps(
            {"order": ["en"], "names": {"en": "English"}, "en": pend}, indent=2) + "\n")
        warns = [w for r in prepared for w in r["warnings"]]
        has_osm = (root / "data" / "features_local.json").exists()
        if layout:
            notes.append("layer blocks filled by `cli layout` (OSM data was present)" if has_osm else
                         "OSM data is not downloaded yet: next steps `cli fetch <slug>` then `cli layout <slug> --write`")
        (root / "brief.md").write_text(_brief(slug, brief, scene["place"]["name"], geo, times, proposed, scene, prepared,
                                              [f"Key warning: {w}" for w in warns] + [f"Auto: {n}" for n in notes], hero_note))
        laid = ""
        if layout and has_osm:
            laid = (layouter or _run_layout)(slug, root)
        if mood:
            from src.agent import mood as moods
            from src.agent.patch import apply_raw
            raw = json.loads((root / "scene.json").read_text())
            res = apply_raw(raw, moods.build_patch(mood, raw), root, (), cmd=f"mood {mood}")
            if not res["ok"]:
                raise NewSceneError(f"mood {mood!r} does not validate on the new scene: " + "; ".join(res["errors"][:3]))
            notes.append(f"mood `{mood}` applied (look, atmosphere, damage, camera, planes, events)")
        err, warn = validate(json.loads((root / "scene.json").read_text()), root)
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return {"root": root, "scene": json.loads((root / "scene.json").read_text()), "errors": err, "warnings": warn,
            "geocoded": geo, "notes": notes, "hero": hero_note, "layout": laid}
