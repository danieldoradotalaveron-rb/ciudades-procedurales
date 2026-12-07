"""What the studio shows of a scene: stages, frames, previews, timeline marks, keys. Read-only; no GPU."""
from __future__ import annotations

import json
import threading
from pathlib import Path

_SCENE_LOCK = threading.RLock()        # set_scene() sets an environment variable: one scene at a time in this process


def use_scene(slug: str) -> bool:
    """Point the process at ``slug`` (the engine reads $SCENE); False when the engine does not know that folder."""
    from src.core.scene import set_scene
    try:
        set_scene(slug)
        return True
    except SystemExit:
        return False


def list_scenes(scenes_root: Path) -> list[dict]:
    from src.studio.state import READ_ONLY
    out = []
    for d in sorted(Path(scenes_root).iterdir()):
        if (d / "scene.json").exists() and not d.name.startswith("_"):
            try:
                raw = json.loads((d / "scene.json").read_text())
            except json.JSONDecodeError:
                raw = {}
            out.append({"slug": d.name, "version": raw.get("version", 1), "read_only": d.name in READ_ONLY,
                        "has_keys": bool(raw.get("keys")), "frames": (raw.get("output") or {}).get("frames")})
    return out


def _rel_files(root: Path, pattern: str, limit=200) -> list[str]:
    return [p.relative_to(root).as_posix() for p in sorted(root.glob(pattern))[:limit]]


def summary(scenes_root: Path, slug: str) -> dict:
    """Stage table (key, cached/of, manifest timing), timeline marks, keys and the files worth showing."""
    root = Path(scenes_root) / slug
    if not (root / "scene.json").exists():
        raise KeyError(slug)
    out: dict = {"slug": slug, "stages": {}, "events": [], "keys": [], "previews": {}, "errors": []}
    with _SCENE_LOCK:
        try:
            from src.core.scene import set_scene
            from src.pipeline import run
            set_scene(slug)
            plan = run.plan()
            from src.core.scene import paths
            manifest = run.read_manifest(paths())
            for st, v in plan.items():
                m = manifest["stages"].get(st, {})
                out["stages"][st] = {"key": v["key"], "cached": v["cached"], "of": v["of"],
                                     "s_per_frame": m.get("s_per_frame"), "seconds": m.get("seconds"),
                                     "recorded_key": m.get("key"), "recorded_path": m.get("path"),
                                     "stale": m.get("key") not in (None, v["key"])}
            out["versions"] = manifest.get("versions", [])
        except BaseException as e:                                   # noqa: BLE001 - SystemExit from set_scene included
            out["errors"].append(f"plan: {type(e).__name__}: {e}")
        try:
            from src.core.common import load_config
            from src.timeline import timeline
            cfg = load_config()
            fps = int(cfg["output"]["fps"])
            out["output"] = {k: cfg["output"].get(k) for k in ("width", "height", "fps", "frames")}
            out["events"] = [{"id": e["id"], "t_s": e["t_s"]} for e in timeline(cfg).entries
                             if isinstance(e.get("t_s"), (int, float))]
            out["keys"] = [{"id": k.get("id"), "t_s": k.get("t_s"), "frame": round(k["t_s"] * fps)
                            if isinstance(k.get("t_s"), (int, float)) else None,
                            "image": f"keys/{Path(k['image']).name}" if k.get("image") else None}
                           for k in (cfg.get("keys") or [])]
        except BaseException as e:                                   # noqa: BLE001
            out["errors"].append(f"scene: {type(e).__name__}: {e}")
    out["previews"] = {"frames": _rel_files(root, "previews/frames/*.png"),
                       "playblast": "previews/playblast.mp4" if (root / "previews/playblast.mp4").exists() else None,
                       "keys": _rel_files(root, "keys/*.png"),
                       "sheets": _rel_files(root, "evaluations/*.png") + _rel_files(root, "output/*contact_sheet*.png"),
                       "audio": "previews/audio_preview.wav" if (root / "previews/audio_preview.wav").exists() else None}
    return out


def post_frame_path(scenes_root: Path, slug: str, n: int) -> Path | None:
    """The finished frame ``n``: from the post directory the manifest recorded (the current key's if it exists)."""
    root = Path(scenes_root) / slug
    try:
        m = json.loads((root / "manifest.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    rec = m.get("stages", {}).get("post")
    if not rec:
        return None
    p = root / rec["path"]
    f = p / f"f{n:04d}.png"
    return f if f.exists() else None


def safe_file(scenes_root: Path, slug: str, rel: str) -> Path | None:
    """A file inside the scene folder (no escapes), or None."""
    root = (Path(scenes_root) / slug).resolve()
    p = (root / rel).resolve()
    return p if p.is_file() and (p == root or root in p.parents) else None


def fork(scenes_root: Path, slug: str, name: str | None = None) -> str:
    """A writable copy of a (read-only) scene: scene.json, translations and brief copied; data, cache and renders
    linked, so it shares the AOV and post caches of the original (they are keyed by content, so this only adds
    directories to them) and the original is never written."""
    src = Path(scenes_root) / slug
    if not (src / "scene.json").exists():
        raise KeyError(slug)
    base = name or f"{slug}-studio"
    dst, i = Path(scenes_root) / base, 1
    while dst.exists():
        i += 1
        dst = Path(scenes_root) / f"{base}-{i}"
    dst.mkdir(parents=True)
    for f in ("scene.json", "translations.json", "brief.md", "manifest.json"):
        if (src / f).exists():
            (dst / f).write_bytes((src / f).read_bytes())
    for d in ("data", "cache", "renders", "keys"):
        if (src / d).exists():
            (dst / d).symlink_to((src / d).resolve(), target_is_directory=True)
    (dst / "output").mkdir()
    return dst.name


def preview_scene(scenes_root: Path, slug: str, raw: dict, tag: str) -> str:
    """A throwaway scene (``_prev-<slug>-<tag>``) holding ``raw`` and linked to the data of ``slug``, so the engine can
    draw a proposal without scene.json of the real scene being touched. Remove it with ``drop_scene``."""
    src = Path(scenes_root) / slug
    name = f"_prev-{slug}-{tag}"
    dst = Path(scenes_root) / name
    if dst.exists():
        drop_scene(scenes_root, name)
    dst.mkdir(parents=True)
    (dst / "scene.json").write_text(json.dumps(raw, indent=1, ensure_ascii=False) + "\n")
    for f in ("translations.json",):
        if (src / f).exists():
            (dst / f).write_bytes((src / f).read_bytes())
    for d in ("data", "cache", "keys"):
        if (src / d).exists():
            (dst / d).symlink_to((src / d).resolve(), target_is_directory=True)
    (dst / "renders").mkdir()
    return name


def drop_scene(scenes_root: Path, name: str) -> None:
    import shutil
    if not name.startswith("_prev-"):
        raise ValueError("only preview scenes are dropped")
    shutil.rmtree(Path(scenes_root) / name, ignore_errors=True)


def audio_measures(scenes_root: Path, slug: str) -> dict | None:
    """Loudness of the audio preview (src.audio.master): integrated LUFS and true peak, plus the duration."""
    p = Path(scenes_root) / slug / "previews" / "audio_preview.wav"
    if not p.exists():
        return None
    import numpy as np
    from scipy.io import wavfile
    from src.audio import master
    sr, x = wavfile.read(p)
    x = x.astype(np.float32) / (np.iinfo(x.dtype).max if np.issubdtype(x.dtype, np.integer) else 1.0)
    x = np.stack([x, x], 1) if x.ndim == 1 else x                 # the meter wants (samples, 2) at 48 kHz
    lufs = master.integrated_lufs(x)
    return {"seconds": round(x.shape[0] / sr, 2), "sample_rate": int(sr), "channels": int(x.shape[1]),
            "lufs": round(float(lufs), 1) if np.isfinite(lufs) else None, "true_peak_dbtp": round(float(master.true_peak_dbtp(x)), 1)}
