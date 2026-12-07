"""The task graph invalidates exactly the stages a change touches (GPU-free)."""
from __future__ import annotations

import copy

from src.core.common import load_config
from src.core.scene import paths
from src.pipeline.graph import stage_keys


def _changed(mutate):
    p = paths("paris-after-collapse")
    a = load_config(p.scene_json)
    b = copy.deepcopy(a)
    mutate(b)
    ka, kb = stage_keys(a, p), stage_keys(b, p)
    return {s for s in ka if ka[s] != kb[s]}


def test_look_change_keeps_the_render():
    assert _changed(lambda c: c["grading"].update(saturation=1.3)) == {"post", "loops", "encode"}


def test_text_change_keeps_render_and_post():
    assert _changed(lambda c: c["text"].update(out_s=14.0)) == {"loops", "encode"}


def test_delivery_change_only_encodes():
    assert _changed(lambda c: c["output"]["instagram"].update(crf=14)) == {"encode"}


def test_camera_change_rerenders_and_resounds():
    assert _changed(lambda c: c["camera"].update(height_m=210.0)) == {"render", "post", "loops", "audio", "encode"}


def test_keys_are_stable():
    p = paths("paris-after-collapse")
    assert stage_keys(load_config(p.scene_json), p) == stage_keys(load_config(p.scene_json), p)


def test_agent_side_packages_are_not_imported_by_the_engine():
    """NOT_ENGINE packages must stay out of the renderer, or editing them would not re-render (stale caches)."""
    import re
    from pathlib import Path
    from src.pipeline.graph import NOT_ENGINE, ROOT
    staged = {"compositor", "typography", "audio", "validation", "metrics", "deliver", "post", "pipeline"}   # own keys
    agent_side = [n.split("/", 1)[1] for n in NOT_ENGINE
                  if n.startswith("src/") and not n.endswith(".py") and n.split("/", 1)[1] not in staged]
    engine = [f for f in (ROOT / "src").rglob("*.py")
              if not any(f.relative_to(ROOT).as_posix().startswith(n) for n in NOT_ENGINE)]
    pat = re.compile(r"(from src\.|import src\.|from src import )(%s)\b" % "|".join(map(re.escape, agent_side)))
    bad = [f.relative_to(ROOT).as_posix() for f in engine if pat.search(f.read_text())]
    assert not bad, f"engine modules import agent-side packages: {bad}"


def test_a_used_preset_joins_the_render_key(tmp_path, monkeypatch):
    from src.pipeline import graph
    p = paths("paris-after-collapse")
    a = load_config(p.scene_json)
    b = copy.deepcopy(a)
    b["details"] = {"groups": [{"generator": "rubble_heap", "preset": "x"}]}
    (tmp_path / "details" / "rubble_heap").mkdir(parents=True)
    f = tmp_path / "details" / "rubble_heap" / "x.json"
    f.write_text("{}")
    monkeypatch.setattr(graph, "ROOT", tmp_path.parent)
    monkeypatch.setattr(graph, "preset_files", lambda cfg: [str(f)] if cfg.get("details") else [])
    k1 = stage_keys(b, p)["render"]
    graph._file_hash.cache_clear(); f.write_text('{"size": 2}')
    assert stage_keys(b, p)["render"] != k1 and stage_keys(a, p)["render"] == stage_keys(a, p)["render"]


def test_fetch_osm_reaches_the_render_only_through_its_data():
    from src.pipeline.graph import NOT_ENGINE, ROOT
    assert "src/geography/fetch_osm.py" in NOT_ENGINE
    engine = [f for f in (ROOT / "src").rglob("*.py")
              if not any(f.relative_to(ROOT).as_posix().startswith(n) for n in NOT_ENGINE)]
    bad = [f.relative_to(ROOT).as_posix() for f in engine
           if "import fetch_osm" in f.read_text() or "geography.fetch_osm import" in f.read_text()
           or "from src.geography import fetch_osm" in f.read_text()]
    assert not bad, bad
