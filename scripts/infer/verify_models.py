#!/usr/bin/env python3
"""Capture or verify `config/infer/models.lock.json` from the local Ollama store (offline, no GPU).

    python scripts/infer/verify_models.py            # compare the lock with the manifests on disk
    python scripts/infer/verify_models.py --write    # (re)capture; keeps approved / measured fields already present

Digests come from the manifests in `<models-dir>/manifests`, not from a running server, so this never loads a model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "config" / "infer" / "models.lock.json"
# Not derivable from the store. `preview_shared` says whether a preview may run beside the resident model: provisional
# yes for the 4B (report table), no for the rest until the I8 coexistence benchmark. `measured_peak_vram_mb` starts from the B18 eval readings (whole-GPU, desktop ~0.9 GB
# included) and is replaced by the I8 benchmark. Promotion to `approved` is done by the I7 harness, never by hand.
DEFAULTS = {
    "qwen3.5:4b": {"default_reasoning_effort": "none", "preview_shared": True, "measured_peak_vram_mb": 4808, "measured_source": "I8 light batch 2026-10-25, whole GPU (desktop 789 MiB included)"},
    "qwen3.5:9b": {"default_reasoning_effort": "none", "preview_shared": False, "measured_peak_vram_mb": 7415, "measured_source": "I8 light batch 2026-10-25, whole GPU (desktop 789 MiB included)"},
    "gpt-oss:20b": {"default_reasoning_effort": "low", "preview_shared": False, "measured_peak_vram_mb": 13600, "measured_source": "b18 eval, whole GPU"},
}
ALIASES = {"qwen3.5:4b": "qwen35_4b", "qwen3.5:9b": "qwen35_9b", "gpt-oss:20b": "gpt_oss_20b"}


def manifest_path(models_dir: Path, tag: str) -> Path:
    name, _, version = tag.partition(":")
    return models_dir / "manifests" / "registry.ollama.ai" / "library" / name / (version or "latest")


def capture(models_dir: Path, tag: str) -> dict:
    path = manifest_path(models_dir, tag)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    config_digest = manifest["config"]["digest"]
    config = json.loads((models_dir / "blobs" / config_digest.replace(":", "-")).read_text(encoding="utf-8"))
    weights = next(layer for layer in manifest["layers"] if layer["mediaType"].endswith(".model"))
    return {
        "runtime": "ollama", "model": tag,
        "id": config_digest.split(":")[1][:12],
        "digest": weights["digest"],
        "manifest_sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
        "artifact_size_bytes": sum(layer["size"] for layer in manifest["layers"]),
        "family": config.get("model_family"), "parameters": config.get("model_type"),
        "quantization": config.get("file_type"),
        "multimodal": any(layer["mediaType"].endswith(".projector") for layer in manifest["layers"]),
    }


def ollama_version(binary: str) -> str | None:
    try:
        out = subprocess.run([binary, "-v"], capture_output=True, text=True, timeout=15).stdout + \
            subprocess.run([binary, "-v"], capture_output=True, text=True, timeout=15).stderr
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"version is (\S+)", out)
    return match.group(1) if match else None


def gpu_info() -> dict:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10,
                             check=True).stdout.splitlines()[0]
        name, driver, total = [part.strip() for part in out.split(",")]
        return {"name": name, "driver": driver, "memory_total_mb": int(total)}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models-dir", type=Path, default=Path.home() / ".ollama" / "models")
    parser.add_argument("--ollama-bin", default=str(Path.home() / ".local" / "ollama" / "bin" / "ollama"))
    parser.add_argument("--lock", type=Path, default=LOCK)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    current = json.loads(args.lock.read_text(encoding="utf-8")) if args.lock.exists() else {}
    tags = [item["model"] for item in current.get("models", {}).values()] or list(ALIASES)
    problems: list[str] = []
    fresh: dict[str, dict] = {}
    for tag in tags:
        try:
            fresh[tag] = capture(args.models_dir, tag)
        except (OSError, KeyError, StopIteration, json.JSONDecodeError) as exc:
            problems.append(f"{tag}: cannot read the local manifest ({exc})")
    if args.write:
        lock = {"schema_version": 1, **{k: v for k, v in current.items() if k in ("notes",)}}
        lock["runtime"] = {"name": "ollama", "version": ollama_version(args.ollama_bin) or
                           (current.get("runtime") or {}).get("version"), "host": "127.0.0.1:11434"}
        lock["gpu"] = gpu_info() or current.get("gpu", {})
        old = {item["model"]: item for item in current.get("models", {}).values()}
        models = {}
        for tag, data in fresh.items():
            keep = {"context": 8192, "approved": False, "approved_for": [], **DEFAULTS.get(tag, {}),
                    **{key: value for key, value in old.get(tag, {}).items() if key not in data}}
            models[ALIASES.get(tag, tag.replace(":", "_").replace(".", "").replace("-", "_"))] = {**data, **keep}
        lock["models"] = dict(sorted(models.items()))
        args.lock.parent.mkdir(parents=True, exist_ok=True)
        args.lock.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {args.lock}")
    else:
        for alias, item in current.get("models", {}).items():
            data = fresh.get(item["model"])
            if data is None:
                continue
            for key in ("digest", "artifact_size_bytes", "quantization"):
                if item.get(key) != data[key]:
                    problems.append(f"{alias}: {key} drifted ({item.get(key)!r} -> {data[key]!r})")
        version = ollama_version(args.ollama_bin)
        pinned = (current.get("runtime") or {}).get("version")
        if version and pinned and version != pinned:
            problems.append(f"ollama version {version} differs from the pinned {pinned}")
    for problem in problems:
        print("PROBLEM:", problem, file=sys.stderr)
    if not problems and not args.write:
        print("lock matches the local store")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
