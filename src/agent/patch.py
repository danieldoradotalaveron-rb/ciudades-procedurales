"""Scene patches: plan what a change costs, then apply it.

A patch is an RFC 7386 JSON Merge Patch over ``scene.json``: objects merge recursively, ``null`` deletes a key,
anything else (scalars and lists, so a whole ``timeline``) replaces. ``plan_change`` applies it in memory and
compares ``stage_keys`` before and after, so it reports exactly the stages the task graph would redo. ``apply_patch``
writes it, but only if the result validates; otherwise ``scene.json`` is left untouched.

Everything but the thin ``plan_change`` / ``apply_patch`` wrappers takes plain dicts.
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

STAGE_ORDER = ("render", "post", "loops", "audio", "encode")

# Used when the manifest has no measurement for a stage yet (seconds per frame for the per-frame stages, seconds
# for the whole stage otherwise). Calibrated from REAL runs at 1080x1920, 450 frames, GPU free (25 Oct):
#   render: s_per_frame 0.129-0.334 over 11 manifests (median ~0.15; 0.75 only under a 4-worker contended GPU) -> 0.2
#   post:   s_per_frame 0.379-0.848 (median ~0.43) -> 0.45
#   loops:  1350 frames took ~261 s (manifest `updated` of post -> loops of a 3-language scene) -> 0.19
#   audio, encode: no manifest records them; kept at the earlier rough values (docs/GUIA_USUARIO.md: encode ~60 s)
# Sources: scenes/*/manifest.json of the main checkout, ../pac-b-b15b and ../pac-b-blind (10 cities). See
# src/agent/README.md. The old defaults (4.0 / 0.8 / 0.15 per frame) overestimated a full run ~4x.
DEFAULT_S_PER_FRAME = {"render": 0.2, "post": 0.45, "loops": 0.19}
DEFAULT_SECONDS = {"audio": 30.0, "encode": 60.0}


def merge_patch(target, patch):
    """RFC 7386. Returns a new value; ``target`` is not modified."""
    if not isinstance(patch, dict):
        return copy.deepcopy(patch)
    out = copy.deepcopy(target) if isinstance(target, dict) else {}
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = merge_patch(out.get(k), v)
    return out


def changed_keys(before: dict, after: dict) -> list[str]:
    """Stages (in pipeline order) whose key differs between two ``stage_keys`` results."""
    return [s for s in STAGE_ORDER if s in before and before[s] != after.get(s)]


def stage_frames(stage: str, cfg: dict) -> int:
    n = int(cfg["output"]["frames"])
    if stage in ("render", "post"):
        return n
    if stage == "loops":
        return n * int(cfg["output"].get("loops", 1))
    return 0


def estimate(stages, cfg: dict, manifest: dict | None = None) -> dict:
    """{stage: {"frames", "seconds", "source"}} for the stages to redo. ``source`` is "manifest" or "default".

    Per-frame stages use the manifest's ``s_per_frame``; others its ``seconds`` (the time of the last run)."""
    recorded = (manifest or {}).get("stages", {})
    out = {}
    for s in stages:
        frames, m = stage_frames(s, cfg), recorded.get(s, {})
        if s in DEFAULT_S_PER_FRAME:
            spf, src = (m["s_per_frame"], "manifest") if "s_per_frame" in m else (DEFAULT_S_PER_FRAME[s], "default")
            sec = spf * frames
        else:
            sec, src = (m["seconds"], "manifest") if "seconds" in m else (DEFAULT_SECONDS[s], "default")
        out[s] = {"frames": frames, "seconds": round(float(sec), 1), "source": src}
    return out


def plan_patch(raw: dict, patch: dict, p, manifest: dict | None = None) -> dict:
    """The report for applying ``patch`` to the raw scene dict ``raw`` (``p`` is the scene's paths)."""
    from src.pipeline.graph import stage_keys
    from src.scene.resolve import resolve
    cfg_a = resolve(copy.deepcopy(raw))
    cfg_b = resolve(merge_patch(raw, patch))
    redo = changed_keys(stage_keys(cfg_a, p), stage_keys(cfg_b, p))
    est = estimate(redo, cfg_b, manifest)
    return {"stages": redo, "estimate": est,
            "frames": sum(e["frames"] for e in est.values()),
            "seconds": round(sum(e["seconds"] for e in est.values()), 1)}


def validate_raw(raw: dict, root: Path) -> list[str]:
    """Errors of a raw scene dict: the same ``validate`` as ``cli validate`` plus reference resolution."""
    from src.scene.resolve import resolve
    from src.scene.schema import validate
    try:
        resolve(copy.deepcopy(raw))
    except (ValueError, KeyError, TypeError) as e:
        return [f"resolve: {e}"]
    err, _ = validate(raw, root)
    return list(err)


def _leaves(value, prefix=""):
    """(path, is_deletion) for every leaf of a merge patch; lists and scalars are leaves."""
    if isinstance(value, dict) and value:
        for k, v in value.items():
            yield from _leaves(v, f"{prefix}.{k}" if prefix else str(k))
    else:
        yield prefix, value is None


def summarize_patch(patch: dict, max_names: int = 6) -> dict:
    """Compact digest of a merge patch: leaf counts per top-level block, a few sub-keys of each, deletions."""
    blocks: dict[str, dict] = {}
    for path, deleted in _leaves(patch):
        top, _, rest = path.partition(".")
        b = blocks.setdefault(top, {"keys": 0, "deleted": 0, "names": []})
        b["keys"] += 1
        b["deleted"] += int(deleted)
        name = rest.split(".")[0] if rest else ""
        if name and name not in b["names"]:
            b["names"].append(name)
    for b in blocks.values():
        extra = len(b["names"]) - max_names
        b["names"] = b["names"][:max_names] + ([f"+{extra} more"] if extra > 0 else [])
    return {"blocks": blocks, "keys": sum(b["keys"] for b in blocks.values()),
            "deleted": sum(b["deleted"] for b in blocks.values())}


def write_patch_file(root: Path, patch: dict, cmd: str = "apply", now: time.struct_time | None = None) -> Path:
    """Save the full patch as ``<root>/patches/<UTC timestamp>-<cmd>.json`` (never overwrites) and return its path."""
    d = Path(root) / "patches"
    d.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", now or time.gmtime())
    path, n = d / f"{stamp}-{cmd}.json", 1
    while path.exists():
        n += 1
        path = d / f"{stamp}-{cmd}-{n}.json"
    path.write_text(json.dumps(patch, indent=2, ensure_ascii=False) + "\n")
    return path


def brief_entry(patch: dict, stages, when: str | None = None, *, cmd: str = "apply", patch_file: str | None = None,
                skipped=()) -> str:
    """Compact brief.md entry: command, stages redone, keys touched per block, skipped items, pointer to the full patch."""
    when = when or time.strftime("%Y-%m-%d %H:%M")
    redo = ", ".join(stages) if stages else "nothing"
    sm = summarize_patch(patch)
    touched = "; ".join(f"{k} ({b['keys']} key{'s' if b['keys'] != 1 else ''}"
                        f"{', ' + str(b['deleted']) + ' removed' if b['deleted'] else ''}"
                        f"{': ' + ', '.join(b['names']) if b['names'] else ''})" for k, b in sm["blocks"].items()) or "nothing"
    lines = [f"\n### Change {when}\n\nStages redone: {redo}.\n",
             f"- Command: {cmd}", f"- Touched: {sm['keys']} key(s) in {len(sm['blocks'])} block(s): {touched}"]
    for sk in skipped or ():
        lines.append(f"- Skipped {sk.get('layer', sk.get('what', '?'))}: {sk.get('reason', '')}")
    if patch_file:
        lines.append(f"- Full patch: `{patch_file}`")
    return "\n".join(lines) + "\n"


def apply_raw(raw: dict, patch: dict, root: Path, stages=(), *, cmd: str = "apply", skipped=()) -> dict:
    """Validate ``patch`` over ``raw`` and, only if it is clean, write ``root/scene.json``, the full patch under
    ``root/patches/`` and a compact note in ``brief.md``.

    Returns {"ok", "errors", "patch_file"}; on errors nothing is written."""
    new = merge_patch(raw, patch)
    errors = validate_raw(new, root)
    if errors:
        return {"ok": False, "errors": errors}
    (root / "scene.json").write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n")
    saved = write_patch_file(root, patch, cmd)
    brief = root / "brief.md"
    text = brief.read_text() if brief.exists() else "# Brief\n"
    if "\n## Changes" not in text:
        text = text.rstrip("\n") + "\n\n## Changes\n"
    brief.write_text(text.rstrip("\n") + "\n" + brief_entry(patch, stages, cmd=cmd, patch_file=f"patches/{saved.name}",
                                                             skipped=skipped))
    return {"ok": True, "errors": [], "patch_file": str(saved)}


def plan_change(slug: str, patch: dict) -> dict:
    from src.core.scene import paths
    from src.pipeline.run import read_manifest
    p = paths(slug)
    raw = json.loads(p.scene_json.read_text())
    return plan_patch(raw, patch, p, read_manifest(p))


def apply_patch(slug: str, patch: dict, *, cmd: str = "apply", skipped=()) -> dict:
    from src.core.scene import paths
    p = paths(slug)
    raw = json.loads(p.scene_json.read_text())
    try:
        report = plan_patch(raw, patch, p)
    except (ValueError, KeyError, TypeError) as e:
        return {"ok": False, "errors": [f"resolve: {e}"], "stages": []}
    res = apply_raw(raw, patch, p.root, report["stages"], cmd=cmd, skipped=skipped)
    return {**res, "stages": report["stages"]}
