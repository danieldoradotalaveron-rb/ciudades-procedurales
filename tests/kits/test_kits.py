"""G7: kit contract v2 (determinism, deterioration, sockets, behaviours, footprint, presets, composition). CPU only."""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

from src.kits import attach, build, discover, footprint, list_presets, load_preset, mask_iou, state_name
from src.kits.base import BEHAVIOUR_KINDS, PRESET_ROOT
from src.procgen.mesh import Mesh

ROOT = Path(__file__).resolve().parents[2]
KITS = ["bridge_span", "brutalist_block", "cathedral", "industrial_plant", "ruin_field", "ship", "tiered_tower", "tower", "wheel", "windmill"]
ALL = [(k, p) for k in KITS for p in list_presets(k)]
STATES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)


def digest(res) -> bytes:
    return b"".join(m.positions.tobytes() + m.faces.tobytes() + m.material.encode() for m in res.all_meshes())


def test_registry_and_preset_counts():
    assert sorted(discover()) == KITS
    for k in KITS:
        assert len(list_presets(k)) >= 3, k


@pytest.mark.parametrize("kit,preset", ALL)
def test_preset_builds_valid_meshes_on_the_ground(kit, preset):
    res = build(kit, preset, 3, None, "far")
    assert res.all_meshes() and all(isinstance(m, Mesh) and np.isfinite(m.positions).all() for m in res.all_meshes())
    lo, hi = res.bounds()
    assert abs(lo[2]) < 1e-4 and hi[2] > 1.0
    for m in res.all_meshes():
        assert np.allclose(np.linalg.norm(m.normals, axis=1), 1.0, atol=1e-3)
    assert res.tri_count() < 40000
    assert res.tags["family"] == kit and res.tags["height_m"] == pytest.approx(hi[2], abs=0.05)


@pytest.mark.parametrize("kit", KITS)
def test_deterministic_and_seed_sensitive(kit):
    preset = list_presets(kit)[0]
    a, b = build(kit, preset, 7, 0.5, "far"), build(kit, preset, 7, 0.5, "far")
    assert digest(a) == digest(b)
    assert digest(a) != digest(build(kit, preset, 8, 0.5, "far"))


@pytest.mark.parametrize("kit", KITS)
def test_deterioration_is_monotone_and_ends_in_rubble(kit):
    preset = list_presets(kit)[0]
    if kit == "ruin_field":
        pytest.skip("state of a ruin field is erosion, not loss")
    lost = [build(kit, preset, 5, s, "far").lost_volume_m3 for s in STATES]
    assert lost[0] == 0.0
    assert all(b >= a - 1e-6 for a, b in zip(lost, lost[1:])), lost
    assert lost[-1] > 0.5 * lost[-1] and lost[-1] > 100
    h = [build(kit, preset, 5, s, "far").tags["height_m"] for s in (0.0, 1.0)]
    assert h[1] < 0.5 * h[0]
    assert build(kit, preset, 5, 1.0, "far").tags["state_name"] == "rubble"


def test_state_names():
    assert [state_name(s) for s in (0, 0.2, 0.6, 0.95)] == ["intact", "damaged", "collapsed", "rubble"]


@pytest.mark.parametrize("kit", KITS)
def test_noise_does_not_reshuffle_with_state(kit):
    """Same seed, two states: the intact parts must be the same geometry (a part's randomness is salted by part id)."""
    preset = list_presets(kit)[0]
    if kit == "ruin_field":
        pytest.skip("no deterioration")
    a, b = build(kit, preset, 4, 0.0, "far"), build(kit, preset, 4, 0.05, "far")      # below GRACE: identical
    assert digest(a) == digest(b)


@pytest.mark.parametrize("kit,preset", ALL)
def test_sockets_and_behaviours(kit, preset):
    res = build(kit, preset, 2, 0.0, "far")
    lo, hi = res.bounds()
    assert len(res.sockets) >= 2
    ids = [s.id for s in res.sockets]
    assert len(ids) == len(set(ids))
    for s in res.sockets:
        assert abs(np.linalg.norm(s.dir) - 1.0) < 1e-6 and s.kind
        if s.kind != "camera_entry":            # camera entries may sit at the edge of the area
            assert (np.array(s.pos[:2]) > lo[:2] - 8).all() and (np.array(s.pos[:2]) < hi[:2] + 8).all()
        assert -1e-6 <= s.pos[2] <= hi[2] + 1.0
    for bh in res.behaviours:
        assert bh.kind in BEHAVIOUR_KINDS and isinstance(bh.cycles, int) and bh.cycles >= 0
        if bh.kind in ("rotate", "emit", "blink", "sway"):
            assert bh.cycles >= 1, "periodic behaviours need whole cycles per loop (rule 3)"
        if bh.kind == "yield":
            assert bh.event
    assert any(b.kind == "yield" for b in res.behaviours) or kit == "ruin_field"


@pytest.mark.parametrize("kit,preset", ALL)
def test_footprint(kit, preset):
    res = build(kit, preset, 2, 0.0, "far")
    fp = res.footprint()
    assert fp["front"].any() and fp["plan"].any() and fp["side"].any()
    assert fp["height_m"] == pytest.approx(res.tags["height_m"], abs=0.01)
    assert fp["front"].shape[0] <= 48 and fp["front"].shape[1] <= 48
    again = footprint(build(kit, preset, 2, 0.0, "far").all_meshes())
    assert (fp["front"] == again["front"]).all()
    assert mask_iou(fp["front"], fp["front"]) == 1.0


def test_footprint_separates_kits_and_states():
    a = build("cathedral", "gothic_twin_spire", 1, 0.0, "far").footprint()["front"]
    b = build("industrial_plant", "refinery_stacks", 1, 0.0, "far").footprint()["front"]
    c = build("cathedral", "gothic_twin_spire", 1, 1.0, "far").footprint()["front"]
    assert mask_iou(a, a) > 0.99 and mask_iou(a, b) < 0.5 and mask_iou(a, c) < 0.5


REACH = {"industrial_plant": 40.0, "ruin_field": 20.0, "ship": 40.0, "wheel": 30.0}          # crane jibs and pipe runs cantilever


@pytest.mark.parametrize("kit,preset", ALL)
@pytest.mark.parametrize("state", (0.0, 0.5, 1.0))
def test_nothing_floats(kit, preset, state):
    """Every surface point above 4 m has material below it in each 5 m band down to the ground, within REACH metres
    in plan: broken supports never leave remnants hanging in the air."""
    from src.kits.base import sample_surface
    res = build(kit, preset, 3, state, "far")
    pts = sample_surface(res.all_meshes(), 60000)
    reach = REACH.get(kit, 20.0)
    high = pts[pts[:, 2] > 4.0][::40]
    worst = 0.0
    for z in np.arange(2.0, pts[:, 2].max() - 3.0, 5.0):
        band = pts[(pts[:, 2] >= z - 0.5) & (pts[:, 2] < z + 5.0)][:, :2]
        above = high[high[:, 2] > z + 5.0][:, :2]
        if len(above) == 0:
            continue
        assert len(band), (kit, preset, state, z)
        d = np.sqrt(((above[:, None, :] - band[None, :: max(1, len(band) // 1500), :]) ** 2).sum(-1)).min(axis=1)
        worst = max(worst, float(d.max()))
    assert worst < reach, (kit, preset, state, worst)


def test_details_contract_and_instancer_dict():
    from src.kits import cathedral
    a = cathedral.generate(cathedral.Params(), 3)
    assert isinstance(a, list) and all(isinstance(m, Mesh) for m in a)
    d = cathedral.generate({"params": {"style": "romanesque", "towers": {"range": [1, 2], "int": True}}, "seed": 99, "_x": 1}, 5, "far")
    d2 = cathedral.generate({"params": {"style": "romanesque", "towers": {"range": [1, 2], "int": True}}, "seed": 1}, 5, "far")
    assert digest_meshes(d) == digest_meshes(d2)
    with pytest.raises(ValueError):
        cathedral.generate({"params": {"nope": 1}}, 1)
    s = cathedral.generate({"params": {}, "state": 1.0}, 3, "far")
    assert max(m.positions[:, 2].max() for m in s) < 20


def digest_meshes(ms):
    return b"".join(m.positions.tobytes() for m in ms)


def test_adapter():
    from src.kits import adapter
    assert adapter.parse_generator("kit:tower") == "tower"
    with pytest.raises(ValueError):
        adapter.parse_generator("tower")
    with pytest.raises(ValueError):
        adapter.parse_generator("kit:nonexistent")
    m = adapter.landmark_mesh("tower", "water_tower_braced")
    assert m.material in ("stone", "metal") and len(m.faces) > 100
    assert adapter.landmark_mesh("industrial_plant", "dockside_cranes").material == "metal"
    entries = adapter.catalog_entries()
    assert len(entries) == len(ALL) and all(e["tags"] and e["description"] for e in entries)


def test_attach_sockets():
    a = build("tower", "stone_keep_round", 1, 0.0, "far")
    c = build("tower", "water_tower_braced", 1, 0.0, "far")
    j = attach(a, c, "walkway_n", child_socket="walkway_s")
    assert len(j.meshes) == len(a.meshes) + len(c.meshes)
    assert "walkway_n/top" in [s.id for s in j.sockets] and "walkway_n" not in [s.id for s in j.sockets]
    # the child's socket landed on the parent's socket
    land = next(s for s in j.sockets if s.id == "walkway_n/walkway_s")
    assert np.allclose(land.pos, a.socket("walkway_n").pos, atol=1e-4)
    with pytest.raises(ValueError):
        attach(build("cathedral", "chapel_small", 1, 0.0, "far"), a, "west_door")      # a door accepts cameras, not towers
    with pytest.raises(KeyError):
        attach(a, c, "no_such_socket")


def test_ruin_field_is_coherent_with_its_source():
    src = build("cathedral", "gothic_twin_spire", 1, 0.85, "far")
    field = build("ruin_field", None, 1, 0.3, "far", {"source": {"kit": "cathedral", "preset": "gothic_twin_spire", "state": 0.85, "seed": 1}})
    assert field.lost_volume_m3 == pytest.approx(src.debris["volume_m3"], rel=1e-3)
    assert set(m.material for m in field.all_meshes()) <= set(src.debris["materials"]) | {"stone"}
    assert "gothic" in field.tags["style"]
    small = build("ruin_field", None, 1, 0.3, "far", {"source": {"kit": "cathedral", "preset": "gothic_twin_spire", "state": 0.3, "seed": 1}})
    assert small.lost_volume_m3 < field.lost_volume_m3


def test_compat_tags_agree_with_kits():
    compat = json.loads((ROOT / "presets" / "grammar" / "compat.json").read_text())
    for k in KITS:
        res = build(k, list_presets(k)[0], 1, 0.0, "far")
        ft = compat["family_tags"][k]
        assert ft["interior"] == res.tags["interior"], k
        assert set(res.tags["style"]) <= set(ft["style"]) | {"stone", "rusted", "ruined", "gothic", "concrete"}, (k, res.tags["style"])


def test_no_place_names_in_kits():
    banned = re.compile(r"paris|eiffel|notre|dame|chartres|cologne|sagrada|madrid|barcelona|lisbon|tokyo|new york|london|rome", re.I)
    for f in list((ROOT / "src" / "kits").glob("*.py")) + list(PRESET_ROOT.rglob("*.json")):
        assert not banned.search(f.read_text()), f


def test_preview_renders():
    from src.kits.preview import render
    img = render(build("tower", "stone_keep_round", 1, 0.0, "far").all_meshes(), (120, 120))
    assert img.size == (120, 120) and len(np.unique(np.asarray(img).reshape(-1, 3), axis=0)) > 5


ANIMATED = [("industrial_plant", "refinery_stacks", 0.0), ("ship", "barge_with_crane", 0.0), ("wheel", "observation_wheel", 0.0),
            ("windmill", "tower_mill_four_blades", 0.0)]


@pytest.mark.parametrize("kit,preset,state", ANIMATED)
def test_animated_parts_are_separate_meshes(kit, preset, state):
    """A->G: the geometry of every part a behaviour animates comes apart (pivot in Behaviour.pos), and ``meshes`` leaves it out."""
    res = build(kit, preset, 2, state, "far")
    moving = [b for b in res.behaviours if b.kind in ("rotate", "sway") and "part" in b.params]
    assert moving
    parts = [b.params["part"] for b in moving]
    assert len(parts) == len(set(parts)), "each animated part has its own id (one per crane)"
    lo, hi = res.bounds()
    for b in moving:
        pm = res.part_meshes[b.params["part"]]
        assert pm and all(isinstance(m, Mesh) for m in pm)
        assert (np.array(b.pos) >= lo - 1).all() and (np.array(b.pos) <= hi + 1).all()
        plo = np.min([m.positions.min(axis=0) for m in pm], axis=0)
        phi = np.max([m.positions.max(axis=0) for m in pm], axis=0)
        assert (np.array(b.pos) >= plo - 40).all() and (np.array(b.pos) <= phi + 40).all()        # the pivot sits on or near its part
    static_tris = sum(len(m.faces) for m in res.meshes)
    assert static_tris + sum(len(m.faces) for ms in res.part_meshes.values() for m in ms) == res.tri_count()
    assert len(res.all_meshes()) == len(res.meshes) + sum(len(v) for v in res.part_meshes.values())


def test_static_consumers_still_get_everything():
    from src.kits import adapter
    res = build("windmill", "tower_mill_four_blades", 2, 0.0, "near")
    assert res.part_meshes and res.tri_count() > sum(len(m.faces) for m in res.meshes)
    assert len(adapter.landmark_mesh("windmill", "tower_mill_four_blades", None, None, 2).faces) == res.tri_count()
    from src.kits import windmill
    assert sum(len(m.faces) for m in windmill.generate({"params": {}}, 2, "near")) >= res.tri_count() - 1


def test_attach_moves_animated_parts_too():
    a = build("tower", "stone_keep_round", 1, 0.0, "far")
    c = build("ship", "barge_with_crane", 1, 0.0, "far")
    j = attach(a, c, "walkway_n", child_socket="gangway")
    key = "walkway_n/crane0_jib"
    assert key in j.part_meshes
    assert any(b.params.get("part") == key for b in j.behaviours)
    assert j.tri_count() == a.tri_count() + c.tri_count()


def test_destroyed_kits_have_no_animated_parts_left_floating():
    res = build("wheel", "observation_wheel", 2, 1.0, "far")
    assert not any(b.kind == "rotate" for b in res.behaviours)
