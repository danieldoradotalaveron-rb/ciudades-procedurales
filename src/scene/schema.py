"""scene.json schema (v2): pydantic models for the blocks the generator adds, plus module parameter checks.

    python -m src.scene validate [slug]       readable errors before any GPU time is spent

The blocks the Paris engine already had (output, atmosphere, smoke, grading, pixel_art, text, ...) are read by their
systems and pass through unchecked for now; `place`, `keys`, `timeline`, `layers` and the camera rig are checked
here. Version 1 scenes (Paris, authored before the silhouette rule) only warn about missing keys.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, ValidationError, model_validator

from src.modules import Params as _Strict


class EventRef(_Strict):
    event: str
    plus_s: float | None = None


Time = Union[float, EventRef]


class PosXY(_Strict):
    xy: list[float] = Field(min_length=2, max_length=2)


class PosLatLon(_Strict):
    lat: float
    lon: float


class PosEvent(_Strict):
    event: str


class PosPlace(_Strict):
    place: dict                                # a placement request (src/core/placement.py), solved by the resolver


Pos = Union[PosXY, PosLatLon, PosEvent, PosPlace]


class _Event(_Strict):
    id: str
    t_s: Time


class Flash(_Event):
    type: Literal["flash"]
    dur_s: float = Field(gt=0)
    amp: float


class Flare(_Event):
    type: Literal["flare"]
    rise_s: float = Field(gt=0)
    end_s: Time
    launch: list[float] = Field(min_length=3, max_length=3)


class BlackoutWave(_Event):
    type: Literal["blackout_wave"]
    dur_s: float = Field(gt=0)
    end_s: Time
    from_m: float = Field(gt=0)
    return_s: Time
    residual: float = Field(ge=0, le=1)
    flicker: float = 0.0


class LightsFail(_Event):
    type: Literal["landmark_lights_fail"]
    stutter_end_s: Time
    dark_end_s: Time
    return_s: Time
    residual: float = Field(ge=0, le=1)


class _FlashSpec(_Strict):
    dur_s: float = Field(gt=0)
    amp: float


class _LightSpec(_Strict):
    decay_s: float = Field(gt=0)
    end_after_s: float = Field(gt=0)


class Explosion(_Event):
    type: Literal["explosion"]
    at: Pos
    flash: _FlashSpec | None = None
    light: _LightSpec


class Teargas(_Strict):
    id: str
    type: Literal["teargas_volley"]
    times_s: list[float]


class _TimedFronts(_Strict):
    id: str
    at: list[Annotated[list[float], Field(min_length=2, max_length=2)]]


class Charges(_TimedFronts):
    type: Literal["police_charges"]


class Molotovs(_TimedFronts):
    type: Literal["molotov_throws"]


class RegisteredEvent(BaseModel):
    """An event of a type registered in src/event_types (A14): the common fields here, its own in the type's Params."""
    model_config = ConfigDict(extra="allow")
    id: str
    type: str
    t_s: Time
    at: Pos | None = None

    @model_validator(mode="after")
    def _own_fields(self):
        from src.event_types import get, names
        if self.type not in names():
            raise ValueError(f"unknown event type {self.type!r}; core: {list(_CORE_EVENT_TYPES)}, "
                             f"registered (src/event_types): {names()}")
        P = getattr(get(self.type), "Params", None)
        if P is not None:
            P(**{k: v for k, v in (self.model_extra or {}).items()})
        return self


_CORE_EVENT_TYPES = ("flash", "flare", "blackout_wave", "landmark_lights_fail", "explosion", "teargas_volley",
                     "police_charges", "molotov_throws")


def _event_tag(v):
    t = v.get("type") if isinstance(v, dict) else getattr(v, "type", None)
    return t if t in _CORE_EVENT_TYPES else "registered"


Event = Annotated[Union[Annotated[Flash, Tag("flash")], Annotated[Flare, Tag("flare")],
                        Annotated[BlackoutWave, Tag("blackout_wave")], Annotated[LightsFail, Tag("landmark_lights_fail")],
                        Annotated[Explosion, Tag("explosion")], Annotated[Teargas, Tag("teargas_volley")],
                        Annotated[Charges, Tag("police_charges")], Annotated[Molotovs, Tag("molotov_throws")],
                        Annotated[RegisteredEvent, Tag("registered")]],
                  Discriminator(_event_tag)]


class Origin(_Strict):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Place(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    comment: str | None = None
    origin: Origin
    relief: dict
    terrain_grid: dict | None = None           # default: a square of geo.far_m around the origin
    detail_region: list[float] | None = Field(default=None, min_length=4, max_length=4)   # default: camera -> target
    surface_parks: list[str] = []          # parks whose coarse cap is the ground layers stand on
    heights: dict | None = None            # {"enabled": true}: impute missing building heights at fetch
    sea_point: dict | None = None          # a point known to be at sea ({lat, lon} | {xy}): orients the coastline
    osm: dict = {}


class Key(_Strict):
    id: str
    t_s: float = Field(gt=0)
    image: str
    note: str | None = None
    polarity: Literal["figure", "void"] = "figure"


class LayerUse(BaseModel):
    model_config = ConfigDict(extra="allow")
    use: str


class SceneV2(BaseModel):
    """Top level. Unlisted blocks (the engine's own) are allowed."""
    model_config = ConfigDict(extra="allow")
    version: int = 1
    seed: int
    place: Place
    timeline: list[Event] = []
    keys: list[Key] | None = None
    layers: list[LayerUse | str] | None = None
    output: dict
    camera: dict


def _fmt(e: ValidationError, prefix=""):
    out = []
    for x in e.errors():
        loc = ".".join(str(p) for p in x["loc"])
        out.append(f"{prefix}{loc}: {x['msg']}")
    return out


def validate(raw: dict, scene_root) -> tuple[list[str], list[str]]:
    """(errors, warnings) for an authored scene.json. The scene under scene_root is made active while it is checked,
    so its own place data is read (not whatever scene the caller had active)."""
    from pathlib import Path
    from src.core.scene import SCENES, active
    root = Path(scene_root).resolve() if scene_root is not None else None
    if root is not None and root.parent == SCENES.resolve() and (root / "scene.json").exists():
        with active(root.name):
            return _validate(raw, scene_root)
    return _validate(raw, scene_root)


def _validate(raw: dict, scene_root) -> tuple[list[str], list[str]]:
    from src import modules
    from src.core.camera_rigs import rig_name
    from src.layers import layer_names
    from src.scene.keys import scene_keys_errors
    from src.scene.resolve import resolve
    err, warn = [], []
    try:
        SceneV2.model_validate(raw)
    except ValidationError as e:
        err += _fmt(e)
    if err:
        return err, warn
    ids = [e["id"] for e in raw.get("timeline", []) if "id" in e]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        err.append(f"timeline: duplicate ids {dup}")
    if {k["id"] for k in raw.get("keys") or []} & set(ids):
        err.append("keys: ids must differ from timeline event ids")
    try:
        cfg = resolve(raw)
    except ValueError as e:
        return err + [str(e)], warn
    # module parameters
    try:
        rig = modules.get("camera.rig", rig_name(cfg["camera"]))
        block = cfg["camera"].get("rig") or (cfg["camera"].get("drama") if rig.name == "orbit_pivot"
                                             else {"loop_radius_m": cfg["camera"].get("loop_radius_m", 0.0)})
        rig.Params.model_validate({k: v for k, v in block.items() if k != "use"})
    except (ValueError, ValidationError) as e:
        err += _fmt(e, "camera.rig.") if isinstance(e, ValidationError) else [str(e)]
    try:
        relief = modules.get("place.relief", cfg["place"]["relief"].get("type", "analytic"))
        relief.Params.model_validate(cfg["place"]["relief"])
    except (ValueError, ValidationError) as e:
        err += _fmt(e, "place.relief.") if isinstance(e, ValidationError) else [str(e)]
    try:
        layer_names(cfg)
    except ValueError as e:
        err.append(str(e))
    # the camera against the city (rigs written by moods / agents): warnings, needs the place data
    try:
        from src.core.scene import paths
        if paths().features.exists():
            import json as _json
            from src.core.placement import camera_check
            warn += [f"camera: {w}" for w in camera_check(cfg, _json.loads(paths().features.read_text()))["warnings"]]
    except Exception as e:                                  # a check that cannot run must not block validation
        warn.append(f"camera check skipped: {e}")
    # the silhouette rule
    keys_err = scene_keys_errors(cfg, scene_root)
    if int(raw.get("version", 1)) >= 2:
        err += keys_err
    elif keys_err:
        warn += [f"{e} (version 1 scene: warning only)" for e in keys_err]
    return err, warn
