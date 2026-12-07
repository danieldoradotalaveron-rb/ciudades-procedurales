"""Versions inside the loop: listing, auto notes and the comparison between two versions (``cli versions``).

A version is ``scenes/<slug>/versions/vNNN/`` made by ``src.pipeline.run.version`` (``version.json`` carries the
stage keys; ``notes.md`` the notes). Its frames are the ``post`` directory of its keys under ``renders/`` (the
cache keeps them while a version pins them), and its evaluation is ``versions/vNNN/evaluation.json`` (copied there
when ``cli run`` delivers) or ``evaluations/<post_key>.json``. Nothing here writes into an existing version.

Everything takes the scene paths object (``src.core.scene.ScenePaths``) and plain JSON, so tests use temp dirs.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

MAX_SUMMARY_LINES = 12
EXTRA_FRAMES = 3
_VER = re.compile(r"v\d{3}")


# ----------------------------------------------------------------------------- reading versions
def version_names(p) -> list[str]:
    root = Path(p.root) / "versions"
    return sorted(d.name for d in root.iterdir() if d.is_dir() and _VER.fullmatch(d.name)) if root.is_dir() else []


def load_version(p, name: str) -> dict[str, Any]:
    """{"version", "dir", "meta", "notes", "keys"}; raises KeyError for an unknown version."""
    d = Path(p.root) / "versions" / name
    if not _VER.fullmatch(name) or not d.is_dir():
        raise KeyError(f"unknown version {name!r}; existing: {', '.join(version_names(p)) or 'none'}")
    meta = json.loads((d / "version.json").read_text()) if (d / "version.json").exists() else {}
    notes = (d / "notes.md").read_text().strip() if (d / "notes.md").exists() else ""
    return {"version": name, "dir": d, "meta": meta, "notes": notes, "keys": meta.get("keys", {})}


def load_evaluation(p, ver: Mapping[str, Any]) -> dict[str, Any] | None:
    """The version's evaluation: inside its folder, else evaluations/<post_key>.json (full before keys-only)."""
    own = Path(ver["dir"]) / "evaluation.json"
    cands = [own]
    post = ver["keys"].get("post")
    if post:
        cands += [Path(p.root) / "evaluations" / f"{post}.json", Path(p.root) / "evaluations" / f"{post}_keys.json"]
    for c in cands:
        if c.exists():
            try:
                return json.loads(c.read_text())
            except ValueError:
                continue
    return None


def post_dir_of(p, keys: Mapping[str, str], stage_dirs_fn=None) -> Path | None:
    if not keys.get("post"):
        return None
    if stage_dirs_fn is None:
        from src.pipeline.graph import stage_dirs as stage_dirs_fn
    return Path(stage_dirs_fn(dict(keys), p)["post"])


def _has_frames(d: Path | None) -> bool:
    return bool(d and d.is_dir() and any(d.glob("f*.png")))


def previous_version(p, post_key: str) -> str | None:
    """The latest version whose post key differs from ``post_key`` (the one a new result should be compared with)."""
    for name in reversed(version_names(p)):
        if load_version(p, name)["keys"].get("post") not in (None, post_key):
            return name
    return None


def version_of_key(p, post_key: str) -> str | None:
    for name in reversed(version_names(p)):
        if load_version(p, name)["keys"].get("post") == post_key:
            return name
    return None


def list_versions(p) -> list[dict[str, Any]]:
    out = []
    for name in version_names(p):
        v = load_version(p, name)
        ev = load_evaluation(p, v)
        out.append({"version": name, "created": v["meta"].get("created"), "notes": v["notes"],
                    "post_key": v["keys"].get("post"),
                    "findings": (ev or {}).get("summary", {}).get("by_severity") if ev else None,
                    "git": (v["meta"].get("git") or "")[:8] or None})
    return out


def format_list(slug: str, rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return f"[versions] {slug}: no versions yet (`cli run {slug} --until deliver` creates one when it delivers)"
    lines = [f"[versions] {slug}: {len(rows)} version(s)"]
    for r in rows:
        f = r["findings"]
        fs = f"alta {f.get('alta', 0)}, media {f.get('media', 0)}, baja {f.get('baja', 0)}" if f else "not evaluated"
        note = (r["notes"].splitlines() or [""])[0][:90] or "(no notes)"
        lines.append(f"  {r['version']}  {(r['created'] or '?')[:16]}  post {r['post_key'] or '?'}  {fs}  | {note}")
    return "\n".join(lines)


# ----------------------------------------------------------------------------- auto notes
def _last_change(p) -> str | None:
    brief = Path(p.root) / "brief.md"
    if not brief.exists():
        return None
    entries = re.findall(r"### Change ([^\n]+)\n\nStages redone: ([^\n]*)\.\n\n(?:```json\n(.*?)\n```|- Command: [^\n]*\n- Touched: [^\n]*?block\(s\): ([^\n]*))",
                         brief.read_text(), re.S)
    if not entries:
        return None
    when, stages, body, compact = entries[-1]
    if compact:
        top = ", ".join(re.findall(r"(?:^|; )(\w+) \(\d+ key", compact)) or "?"
    else:
        try:
            top = ", ".join(sorted(json.loads(body))) or "-"
        except ValueError:
            top = "?"
    return f"last change {when}: patch on {top}; stages redone: {stages}"


def auto_notes(p, keys: Mapping[str, str], findings: Sequence[Mapping[str, Any]] | None, prev: str | None,
               cause: str | None = None) -> str:
    """Notes for a version made by ``cli run``: stage keys changed vs the previous version, findings counts, the cause."""
    lines = ["Automatic notes (cli run)."]
    if prev:
        old = load_version(p, prev)["keys"]
        changed = [k for k in keys if old.get(k) != keys[k]]
        lines.append(f"Stage keys changed since {prev}: {', '.join(changed) if changed else 'none'}.")
    else:
        lines.append("First version.")
    if findings is None:
        lines.append("Findings: not evaluated in this run.")
    else:
        c = {"alta": 0, "media": 0, "baja": 0}
        for f in findings:
            c[f.get("severity", "baja")] = c.get(f.get("severity", "baja"), 0) + 1
        lines.append(f"Findings: {len(findings)} (alta {c['alta']}, media {c['media']}, baja {c['baja']}).")
    cause = cause or _last_change(p)
    if cause:
        lines.append(f"Cause: {cause}.")
    return "\n".join(lines)


def create_version(p, findings, *, cause: str | None = None, notes: str | None = None, version_fn=None,
                   evaluation: Mapping[str, Any] | None = None) -> Path:
    """Make the next immutable version through ``src.pipeline.run.version`` (never touches an existing one)."""
    if version_fn is None:
        from src.pipeline.run import version as version_fn
    keys = _current_keys(p)
    prev = (version_names(p) or [None])[-1]
    text = notes if notes is not None else auto_notes(p, keys, findings, prev, cause)
    before = set(version_names(p))
    d = Path(version_fn(text))
    if evaluation is not None and d.name not in before and not (d / "evaluation.json").exists():
        (d / "evaluation.json").write_text(json.dumps(evaluation, indent=1, ensure_ascii=False) + "\n")
    return d


def _current_keys(p) -> dict[str, str]:
    from src.core.common import load_config
    from src.pipeline.graph import stage_keys
    return dict(stage_keys(load_config(), p))


# ----------------------------------------------------------------------------- comparison
def _type_counts(ev: Mapping[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in ev.get("findings", []):
        k = f"{f.get('component', '?')}/{f.get('evidence', {}).get('metric', '?')}"
        out[k] = out.get(k, 0) + 1
    return out


def _mean(xs) -> float | None:
    xs = [float(x) for x in xs or []]
    return sum(xs) / len(xs) if xs else None


def _delta(a, b, nd=4):
    return None if a is None or b is None else round(b - a, nd)


def compare_evals(a: Mapping[str, Any], b: Mapping[str, Any], name_a: str = "A", name_b: str = "B") -> dict[str, Any]:
    """What improved and what regressed from evaluation ``a`` to ``b`` (pure; no I/O)."""
    sa, sb = a.get("summary", {}).get("by_severity", {}), b.get("summary", {}).get("by_severity", {})
    sev = {k: {"a": sa.get(k, 0), "b": sb.get(k, 0), "delta": sb.get(k, 0) - sa.get(k, 0)} for k in ("alta", "media", "baja")}
    ta, tb = _type_counts(a), _type_counts(b)
    types = {k: {"a": ta.get(k, 0), "b": tb.get(k, 0), "delta": tb.get(k, 0) - ta.get(k, 0)}
             for k in sorted(set(ta) | set(tb)) if ta.get(k, 0) != tb.get(k, 0)}
    ka = {r["id"]: r for r in a.get("keys", [])}
    keys = {}
    for r in b.get("keys", []):
        if r["id"] in ka:
            keys[r["id"]] = {"a": ka[r["id"]]["iou"], "b": r["iou"], "delta": _delta(ka[r["id"]]["iou"], r["iou"], 3)}
    ma, mb = _mean(a.get("curves", {}).get("motion_energy")), _mean(b.get("curves", {}).get("motion_energy"))
    ha, hb = a.get("hook") or {}, b.get("hook") or {}
    motion = {"mean_a": ma, "mean_b": mb, "delta": _delta(ma, mb, 5),
              "hook_motion": _delta(ha.get("motion"), hb.get("motion"), 5),
              "hook_contrast": _delta(ha.get("contrast"), hb.get("contrast"), 4)}
    improved, regressed = [], []
    for k, v in sev.items():
        if v["delta"]:
            (improved if v["delta"] < 0 else regressed).append(f"{k} findings {v['a']} -> {v['b']}")
    for k, v in types.items():
        (improved if v["delta"] < 0 else regressed).append(f"{k} {v['a']} -> {v['b']}")
    for k, v in keys.items():
        if v["delta"] is not None and abs(v["delta"]) >= 0.01:
            (improved if v["delta"] > 0 else regressed).append(f"key {k} IoU {v['a']:.2f} -> {v['b']:.2f}")
    for label, d in (("opening motion", motion["hook_motion"]), ("opening contrast", motion["hook_contrast"])):
        if d:
            (improved if d > 0 else regressed).append(f"{label} {d:+g}")
    if motion["delta"]:
        (improved if motion["delta"] > 0 else regressed).append(f"mean motion {motion['delta']:+g}")
    return {"a": name_a, "b": name_b, "post_key_a": a.get("post_key"), "post_key_b": b.get("post_key"),
            "severity": sev, "finding_types": types, "keys": keys, "motion": motion,
            "improved": improved, "regressed": regressed}


def format_compare(cmp: Mapping[str, Any], notes: Sequence[str] = (), sheet: str | None = None) -> str:
    """At most ``MAX_SUMMARY_LINES`` lines."""
    s = cmp["severity"]
    lines = [f"[compare] {cmp['a']} -> {cmp['b']}: findings alta {s['alta']['a']}->{s['alta']['b']}, "
             f"media {s['media']['a']}->{s['media']['b']}, baja {s['baja']['a']}->{s['baja']['b']}"]
    lines.append("  improved: " + ("; ".join(cmp["improved"][:5]) or "nothing measurable"))
    lines.append("  regressed: " + ("; ".join(cmp["regressed"][:5]) or "nothing measurable"))
    for k, v in cmp["keys"].items():
        lines.append(f"  key {k} IoU {v['a']:.2f} -> {v['b']:.2f}" + (f" ({v['delta']:+.2f})" if v["delta"] is not None else ""))
    m = cmp["motion"]
    if m["hook_motion"] is not None or m["delta"] is not None:
        lines.append(f"  motion mean {m['delta']:+g}, opening motion {m['hook_motion']:+g}, contrast {m['hook_contrast']:+g}"
                     if None not in (m["delta"], m["hook_motion"], m["hook_contrast"]) else "  motion: not comparable (partial evaluation)")
    lines += [f"  note: {n}" for n in notes]
    if sheet:
        lines.append(f"  sheet: {sheet}")
    if len(lines) > MAX_SUMMARY_LINES:
        lines = lines[:MAX_SUMMARY_LINES - 1] + [f"  ... {len(lines) - MAX_SUMMARY_LINES + 1} more lines in the compare json"]
    return "\n".join(lines)


def sheet_frames_for(keys: Sequence[Mapping[str, Any]], fps: float, n_frames: int, extra: int = EXTRA_FRAMES) -> list[int]:
    """The key frames plus ``extra`` evenly spaced ones (deduplicated, sorted, inside the sequence)."""
    picks = [int(round(float(k["t_s"]) * fps)) for k in keys]
    picks += [int(round((i + 0.5) * n_frames / extra)) for i in range(extra)] if n_frames > 0 else []
    return sorted({p_ for p_ in picks if 0 <= p_ < n_frames})


def compare_versions(p, name_a: str, name_b: str | None, *, current_eval: Mapping[str, Any] | None = None,
                     current_keys: Mapping[str, str] | None = None, sheets: bool = True, stage_dirs_fn=None,
                     sheet_fn=None) -> dict[str, Any]:
    """Compare version ``name_a`` (A) with version ``name_b`` or, when it is None, the current result (``current_eval``,
    ``current_keys``). Writes evaluations/compare_<a>_<b>.json and, when both have frames, the A/B sheet next to it.
    A missing evaluation or missing frames are reported in ``notes``, never raised."""
    va = load_version(p, name_a)
    label_b = name_b or (version_of_key(p, (current_keys or {}).get("post", "")) or "current")
    notes: list[str] = []
    if name_b:
        vb = load_version(p, name_b)
        ev_b, keys_b = load_evaluation(p, vb), vb["keys"]
    else:
        ev_b, keys_b = current_eval, dict(current_keys or {})
    ev_a = load_evaluation(p, va)
    out_dir = Path(p.root) / "evaluations"
    stem = f"compare_{name_a}_{label_b}"
    res: dict[str, Any] = {"a": name_a, "b": label_b, "notes": notes, "sheet": None}
    if ev_a is None or ev_b is None:
        notes.append(f"no evaluation for {name_a if ev_a is None else label_b}: run `cli evaluate` on it first; counts not compared")
        res["compare"] = None
    else:
        res["compare"] = compare_evals(ev_a, ev_b, name_a, label_b)
    if sheets:
        da, db = post_dir_of(p, va["keys"], stage_dirs_fn), post_dir_of(p, keys_b, stage_dirs_fn)
        if not _has_frames(da):
            notes.append(f"{name_a} has no frames on disk (only its manifest): no A/B sheet")
        elif not _has_frames(db):
            notes.append(f"{label_b} has no frames on disk: no A/B sheet")
        else:
            n = min(len(list(da.glob("f*.png"))), len(list(db.glob("f*.png"))))
            cfg_keys, fps = _scene_keys(p, ev_b or ev_a)
            frames = sheet_frames_for(cfg_keys, fps, n)
            if sheet_fn is None:
                from src.metrics.ab_sheet import ab_sheet as sheet_fn
            png = out_dir / f"{stem}.png"
            sheet_fn(da, db, frames, png, labels=(name_a, label_b), keys=cfg_keys, fps=fps)
            res["sheet"] = png.relative_to(p.root).as_posix()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{stem}.json"
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    res["path"] = path.relative_to(p.root).as_posix()
    return res


def _scene_keys(p, ev: Mapping[str, Any] | None) -> tuple[list[dict], float]:
    """Key times and fps from the evaluation (its ``keys`` rows carry ``t_s``)."""
    ev = ev or {}
    return [{"id": r["id"], "t_s": r["t_s"]} for r in ev.get("keys", []) if "t_s" in r], float(ev.get("fps", 30.0))


def summary_of(res: Mapping[str, Any]) -> str:
    if res.get("compare") is None:
        return "\n".join([f"[compare] {res['a']} -> {res['b']}"] + [f"  note: {n}" for n in res["notes"]][:MAX_SUMMARY_LINES - 1])
    return format_compare(res["compare"], res["notes"], res.get("sheet"))
