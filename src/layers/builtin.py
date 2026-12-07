"""The layer library, built from the Paris film. Each class adapts an existing system to the Layer contract.

Build order matters only for dependencies (crowds need fires and armour, drones the crowd's bridge, the weather's
leaflets the dieselpunk flights); draw / light order comes from the priorities, which reproduce the film exactly:

    lights   flare 10 (timeline, in FrameContext) . fires 20 . horizon 30 . lightning 40 . torch 50 . convoy 60
             armour 70 . molotov 80 . press 90 . rave 100 . engines 110 . hero 120
             budget drops hero, then engines, then torch cells
    spots    drone B 10 . airship 20 . rave 30 . tank turrets 40       (cap 4)
    static   props 10 . dressing 20 . banners 30 . press 40-42 . rave_stage 50   (after the city / landmark)
    dynamic  crowd 10 . drones 20 . flights 30 . convoy 40 . armour 50 . press_crowd 60 . rave 70 . hero 80 . bolt 90
    fx       horizon 10 . fires 20 . clash 30 . press 40 . rave 50 . hero 60 . leaflets 70 . rain 80 (rain last)
"""
from __future__ import annotations

import math

import numpy as np

from src.layers import Layer, register

TORCH_CELLS = 66


def _sys(fc, name):
    """The system of layer `name`, or None when the scene does not have that layer."""
    L = fc.layer(name)
    return None if L is None else L.sys


class _Always(Layer):
    """Layers the film always builds (their systems read their own `enabled` flags)."""

    @classmethod
    def enabled(cls, cfg):
        return True


@register
class Fires(_Always):
    """Burning city: authored large fires plus fires scattered along real roads; flames, embers, ash, smoke plumes."""
    name = "fires"
    LIGHTS = {"fires": 20}
    FX = {"fires": 20}

    def __init__(self, fc):
        super().__init__(fc)
        from src.fire.fires import FireSystem
        from src.fx.billboards import FXSystem
        self.sys = FireSystem(self.cfg, fc.feats["roads"], fc.cam0["pos"][:2], fc.cam0["yaw"])
        self.fxs = FXSystem(self.cfg, self.sys, fc.cam0["pos"], fc.fwd0, fc.right0, fc.up0, fc.aspect)

    def lights(self, t):
        return {"fires": self.sys.lights(t)}

    def fx(self, t, v):
        return {"fires": self.fxs.vertices(t, v.pos, v.right, v.up)}

    def uniforms(self, t):
        from src.smoke.plumes import plume_uniforms
        return {"plumes": plume_uniforms(self.cfg, self.sys, t)}


@register
class Armour(_Always):
    """Tank / APC column along a real road, with headlights and turret searchlights."""
    name = "armour"
    materials = range(70, 80)
    LIGHTS = {"armour": 70}
    SPOTS = {"tanks": 40}
    DYNAMIC = {"armour": 50}

    def __init__(self, fc):
        super().__init__(fc)
        from src.armour.column import ArmourSystem
        self.sys = ArmourSystem(self.cfg, fc.feats, fc.cam0)

    def lights(self, t):
        return {"armour": self.sys.lights(t)}

    def spots(self, t):
        return {"tanks": self.sys.spotlights(t)}

    def dynamic(self, t, v):
        return {"armour": self.sys.vertices(t)}


@register
class Crowds(Layer):
    """Grouped crowds, marches, police lines, torches, Molotov clashes and the convoy."""
    name = "crowds"

    @classmethod
    def enabled(cls, cfg):
        return "crowds" in cfg and bool(cfg["crowds"].get("enabled", True))
    LIGHTS = {"torch": 50, "convoy": 60, "molotov": 80}
    TRIM = {"torch": 3}
    STATIC = {"props": 10}
    DYNAMIC = {"crowd": 10, "convoy": 40}
    FX = {"clash": 30}
    reflect = frozenset({"crowd"})

    def __init__(self, fc):
        super().__init__(fc)
        from src.crowds.agents import CrowdSystem
        if fc.layer("fires") is None:
            raise ValueError("the crowds layer needs the fires layer (scene.json::layers)")
        self.sys = CrowdSystem(self.cfg, fc.feats, fc.layer("fires").sys, fc.cam0["pos"][:2], fc.cam0["yaw"],
                               armour=_sys(fc, "armour"))

    def static(self):
        return {"props": self.sys.prop_verts}

    def lights(self, t):
        return {"torch": self.sys.torch_lights(t, max_n=TORCH_CELLS), "convoy": self.sys.convoy_lights(t),
                "molotov": self.sys.clash_lights(t)}

    def dynamic(self, t, v):
        return {"crowd": self.sys.vertices(t, v.right, v.fwd), "convoy": self.sys.convoy_verts(t)}

    def fx(self, t, v):
        return {"clash": self.sys.clash_fx(t, v.pos, v.right)}


@register
class LibraryPeopleLayer(Layer):
    """People of the people library (src/people) as billboards: scene.json::people groups and the planes' people (A15)."""
    name = "people"

    @classmethod
    def enabled(cls, cfg):
        block = cfg.get("people")
        return bool((isinstance(block, dict) and block.get("enabled", True) and block.get("groups"))
                    or cfg.get("plane_people"))
    LIGHTS = {"lanterns": 55}
    TRIM = {"lanterns": 2}
    DYNAMIC = {"library_people": 12}
    reflect = frozenset({"library_people"})

    def __init__(self, fc):
        super().__init__(fc)
        from src.crowds.library_people import LibraryPeople
        self.sys = LibraryPeople(self.cfg, fc.feats)

    def lights(self, t):
        return {"lanterns": self.sys.lights(t, self.fc.cam0["pos"])}

    def dynamic(self, t, v):
        return {"library_people": self.sys.vertices(t, v.right, v.fwd)}


@register
class Drones(_Always):
    """Surveillance drones; drone B's searchlight sweeps the frame."""
    name = "drones"
    SPOTS = {"drones": 10}
    DYNAMIC = {"drones": 20}

    def __init__(self, fc):
        super().__init__(fc)
        from src.drones.drones import DroneSystem
        self.sys = DroneSystem(self.cfg, fc.cam0, fc.fwd0, fc.right0, fc.up0, fc.aspect,
                               getattr(_sys(fc, "crowds"), "bridge", None))

    def spots(self, t):
        return {"drones": self.sys.spotlights(t)}

    def dynamic(self, t, v):
        return {"drones": self.sys.vertices(t)}


@register
class Dieselpunk(_Always):
    """EAST / WEST aircraft, the airship and its searchlights, faction banners on the facades."""
    name = "dieselpunk"
    materials = frozenset(range(40, 50)) | {61}
    LIGHTS = {"engines": 110}
    TRIM = {"engines": 2}
    SPOTS = {"airship": 20}
    STATIC = {"banners": 30}
    DYNAMIC = {"flights": 30}
    reflect = frozenset({"flights"})

    def __init__(self, fc):
        super().__init__(fc)
        from src.dieselpunk.flights import FlightSystem
        self.sys = FlightSystem(self.cfg, fc.cam0, fc.fwd0, fc.right0, fc.up0, fc.aspect)
        self.airship_spots = int(self.cfg.get("dieselpunk", {}).get("airship_spots", 1))

    def static(self):
        from src.architecture.city_style import city_style
        from src.dieselpunk.banners import place_banners
        dp = self.cfg.get("dieselpunk", {})
        return {"banners": place_banners(self.fc.feats, n_east=int(dp.get("banners_east", 14)),
                                         n_west=int(dp.get("banners_west", 14)), seed=self.cfg["seed"],
                                         cam_xy=tuple(self.fc.cam0["pos"][:2]), spec=dp.get("banners"),
                                         style=city_style(self.cfg))}

    def lights(self, t):
        return {"engines": self.sys.lights(t)}

    def spots(self, t):
        return {"airship": tuple(a[:self.airship_spots] for a in self.sys.spotlights(t))}

    def dynamic(self, t, v):
        return {"flights": self.sys.vertices(t)}


@register
class HeroPassLayer(Layer):
    """One close bomber fly-by per loop, dropping leaflets."""
    name = "hero_pass"
    fx_kinds = {48}
    LIGHTS = {"hero": 120}
    TRIM = {"hero": 1}
    DYNAMIC = {"hero": 80}
    FX = {"hero": 60}

    def __init__(self, fc):
        super().__init__(fc)
        from src.dieselpunk.hero_pass import HeroPass
        self.sys = HeroPass(self.cfg, fc.cam0, fc.fwd0, fc.right0, fc.up0, fc.aspect)

    def lights(self, t):
        return {"hero": self.sys.lights(t)}

    def dynamic(self, t, v):
        return {"hero": self.sys.vertices(t)}                    # empty outside 11.1-13.6 s

    def fx(self, t, v):
        return {"hero": self.sys.fx_vertices(t, v.pos, v.right, v.up)}     # kind 48 close leaflets


@register
class Weather(Layer):
    """Rain, lightning strikes with bolts, propaganda leaflets, cloud-deck detail."""
    name = "weather"
    materials = {86}
    fx_kinds = range(43, 48)
    LIGHTS = {"lightning": 40}
    DYNAMIC = {"bolt": 90}
    FX = {"leaflets": 70, "rain": 80}

    def __init__(self, fc):
        super().__init__(fc)
        from src.weather.leaflets import Leaflets
        from src.weather.lightning import Lightning
        from src.weather.rain import Rain
        self.rain = Rain(self.cfg)
        self.lightning = Lightning(self.cfg)
        self.leaflets = Leaflets(self.cfg, _sys(fc, "dieselpunk"))

    def lights(self, t):
        return {"lightning": self.lightning.lights(t)}           # strikes, 7 frames

    def dynamic(self, t, v):
        if v.viewport:
            return {}                                            # the clay viewport has no lightning ribbons
        return {"bolt": self.lightning.bolt_vertices(t, v.pos)}   # empty on 444 of 450 frames

    def fx(self, t, v):
        return {"leaflets": self.leaflets.vertices(t, v.right, v.fwd, v.pos),     # kinds 46 / 47
                "rain": self.rain.vertices(t, v.pos, v.right, v.fwd, v.up)}       # kinds 43-45, drawn on top

    def uniforms(self, t):
        from src.weather.sky import sky_uniforms
        return {"weather": sky_uniforms(t, self.lightning)}


@register
class HorizonLayer(Layer):
    """Distant mushroom clouds and one fresh detonation per loop on the horizon."""
    name = "horizon"
    materials = {87}
    fx_kinds = range(49, 52)
    LIGHTS = {"horizon": 30}
    FX = {"horizon": 10}

    def __init__(self, fc):
        super().__init__(fc)
        from src.horizon.detonations import Horizon
        self.sys = Horizon(self.cfg)

    def lights(self, t):
        return {"horizon": self.sys.lights(t)}                   # fresh detonation, 57 frames

    def fx(self, t, v):
        return {"horizon": self.sys.vertices(t, v.pos, v.right, v.up)}     # mushrooms, dome, deck ring (farthest)

    def uniforms(self, t):
        return {"horizon": self.sys.uniforms(t)}


@register
class Dressing(Layer):
    """Tree rows, dead lamp posts, benches, bins, rubble, burnt cars (static), kept clear of the rave floor, the
    statue, the armour lane and the fires."""
    name = "dressing"
    STATIC = {"dressing": 20}
    reflect = frozenset({"dressing"})

    @classmethod
    def enabled(cls, cfg):
        return bool(cfg.get("ground", {}).get("dressing", True))

    def static(self):
        from src.architecture.dressing import build_dressing
        cfg = self.cfg
        rc0 = cfg.get("rave", {})
        avoid = []
        if "centre" in rc0 or "rave_default_centre" in cfg.get("crowds", {}):
            rave_c = tuple(float(v) for v in rc0.get("centre", cfg["crowds"].get("rave_default_centre")))
            avoid.append((*rave_c, float(rc0.get("floor_m", 20.0)) + 12.0))
        if "statue_centre" in cfg.get("crowds", {}):
            avoid.append((*cfg["crowds"]["statue_centre"], 30.0))
        avoid += [(float(z[0]), float(z[1]), float(z[2])) for z in cfg["crowds"].get("exclusion_zones", [])]
        armour = _sys(self.fc, "armour")
        lane = np.array([armour.path.point(s_)[:2] for s_ in np.linspace(0, armour.path.L, 80)]) \
            if armour is not None and armour.enabled else None
        fires = _sys(self.fc, "fires")
        fires_xy = [] if fires is None else \
            [(f["x"], f["y"], f["radius"]) for f in fires.large] + [(f["x"], f["y"], f["radius"]) for f in fires.medium]
        return {"dressing": build_dressing(cfg, self.fc.feats, avoid=avoid, lane_pts=lane, fires=fires_xy)}


@register
class Press(_Always):
    """Statue of the Republic in a yellow vest, barricades, tear gas, water cannon (src/press/INTEGRATION.md)."""
    name = "press"
    materials = range(50, 61)
    fx_kinds = range(37, 40)
    LIGHTS = {"press": 90}
    STATIC = {"press_statue": 40, "press_barricades": 41, "press_props": 42}
    DYNAMIC = {"press_crowd": 60}
    FX = {"press": 40}
    reflect = frozenset({"press_statue"})

    def __init__(self, fc):
        super().__init__(fc)
        from src.press.placements import build_press_layer
        self.p = build_press_layer(fc.feats, fc.cam0["pos"][:2], fc.cam0["yaw"], seed=self.cfg["seed"],
                                   layout=self.cfg.get("press", {}).get("layout", {}),
                                   statue_scale=float(self.cfg.get("press", {}).get("statue_scale", 1.5)))

    def static(self):
        return {"press_statue": self.p["statue"], "press_barricades": self.p["barricades"], "press_props": self.p["props"]}

    def lights(self, t):
        return {"press": self.p["lights"](t)}                    # barricade fires, torch cluster, truck strobe (5)

    def dynamic(self, t, v):
        return {"press_crowd": self.p["crowd_quads"](t, v.pos, v.right)}

    def fx(self, t, v):
        return {"press": self.p["fx"](t, v.pos, v.right)}


@register
class Rave(Layer):
    """A dark green-lit island on the lawn (centre / yaw from config, see src/rave/INTEGRATION.md)."""
    name = "rave"

    @classmethod
    def enabled(cls, cfg):
        rc = cfg.get("rave", {})
        return bool(rc.get("enabled", True)) and ("centre" in rc or "rave_default_centre" in cfg.get("crowds", {}))

    materials = range(80, 86)
    fx_kinds = range(40, 43)
    LIGHTS = {"rave": 100}
    SPOTS = {"rave": 30}
    STATIC = {"rave_stage": 50}
    DYNAMIC = {"rave": 70}
    FX = {"rave": 50}
    reflect = frozenset({"rave", "rave_stage"})

    def __init__(self, fc):
        super().__init__(fc)
        from src.rave.crowd import RaveCrowd
        from src.rave.stage import RaveStage
        rc = self.cfg.get("rave", {})
        centre = tuple(float(v) for v in rc.get("centre", self.cfg["crowds"].get("rave_default_centre")))
        yaw = math.radians(float(rc.get("yaw_deg", 0.0)))
        self.crowd = RaveCrowd(self.cfg, centre)
        self.stage = RaveStage(self.cfg, centre, yaw,
                               cam_dist_m=float(np.linalg.norm(fc.cam0["pos"][:2] - np.array(centre))))

    def static(self):
        return {"rave_stage": self.stage.static}

    def lights(self, t):
        return {"rave": self.stage.lights(t)}      # green pool lights, beam hits, tower link, strobes (<= 16)

    def spots(self, t):
        return {"rave": self.stage.spotlights(t)}

    def dynamic(self, t, v):
        return {"rave": np.concatenate([self.crowd.vertices(t, v.right, v.fwd), self.stage.dynamic_vertices(t, v.right)])}

    def fx(self, t, v):
        return {"rave": self.stage.fx_vertices(t, v.pos, v.right)}    # beam glow, hit bloom, strobe glow

    def uniforms(self, t):
        return {"rave_beams": self.stage.beam_segments(t)}


@register
class Details(Layer):
    """Scattered detail meshes (rubble, wrecks, furniture, personal objects ...) from scene.json::details or plane
    recipes, through src/architecture/instancer.py and the generators of src/details."""
    name = "details"
    STATIC = {"details": 22}
    reflect = frozenset({"details"})

    @classmethod
    def enabled(cls, cfg):
        return bool(cfg.get("details", {}).get("groups"))

    def static(self):
        from src.architecture.instancer import build_details
        return {"details": build_details(self.cfg, self.fc.feats)}
