#!/usr/bin/env python3
"""Infrastructure benchmarks for src/infer (deep-research-report, "Benchmark de infraestructura").

    python scripts/infer/benchmark.py baseline --out docs/infer_bench/<run>      # renderer alone, no server
    python scripts/infer/benchmark.py load --models qwen3.5:4b,qwen3.5:9b ...     # cold/warm load, unload, VRAM recovery

Stages write JSON next to a 250 ms `nvidia-smi` CSV. They use the GPU, so they take the project's lease
(`acquire_gpu`) and are launched only with the user's permission. A user-space `ollama serve` is started for the
stage when none answers (loopback, no cloud, one resident model, parallel 1, KV q8_0) and stopped afterwards.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.infer.backends.ollama import OllamaLifecycle  # noqa: E402
from src.infer.gpu import acquire_gpu  # noqa: E402
from src.infer.vram import NvidiaSmi, VramSampler  # noqa: E402

OLLAMA_BIN = Path.home() / ".local" / "ollama" / "bin" / "ollama"
SERVER_ENV = {
    "OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_NO_CLOUD": "1", "OLLAMA_MAX_LOADED_MODELS": "1",
    "OLLAMA_NUM_PARALLEL": "1", "OLLAMA_MAX_QUEUE": "16", "OLLAMA_CONTEXT_LENGTH": "8192",
    "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_KEEP_ALIVE": "60s",
}
FRAMES = [0, 100, 200, 300, 400]


def pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return round(ordered[round((len(ordered) - 1) * q)], 3) if ordered else 0.0


def summary(values: list[float]) -> dict:
    return {"n": len(values), "min": round(min(values), 3) if values else 0.0, "p50": pct(values, .5),
            "p95": pct(values, .95), "max": round(max(values), 3) if values else 0.0,
            "mean": round(statistics.fmean(values), 3) if values else 0.0}


class Server:
    """Start `ollama serve` in user space when nothing answers; stop it only if this run started it."""

    def __init__(self) -> None:
        self.life = OllamaLifecycle()
        self.proc: subprocess.Popen | None = None

    def __enter__(self) -> OllamaLifecycle:
        if not self.life.health():
            self.proc = subprocess.Popen([str(OLLAMA_BIN), "serve"], env={**os.environ, **SERVER_ENV},
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            for _ in range(60):
                if self.life.health():
                    break
                time.sleep(0.5)
            else:
                self.proc.terminate()
                raise SystemExit("ollama serve did not come up")
        return self.life

    def __exit__(self, *exc: object) -> None:
        if self.proc is not None:
            self.proc.terminate()
            self.proc.wait(timeout=30)


def watch(csv: Path) -> subprocess.Popen:
    csv.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([str(ROOT / "scripts" / "infer" / "gpu_watch.sh"), str(csv)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def baseline(out: Path, repeats: int, scene: str | None) -> dict:
    """Preview renderer alone: 5 blocking frames, `repeats` times, a fresh process each (context start-up included)."""

    env = {**os.environ, **({"SCENE": scene} if scene else {})}
    runs = []
    for r in range(repeats):
        started = time.perf_counter()
        proc = subprocess.run([sys.executable, "-m", "src.cli", "frame", "--stage", "blocking",
                               "--frames", ",".join(map(str, FRAMES)), "--out", str(out / "frames")],
                              cwd=ROOT, env=env, capture_output=True, text=True)
        wall = time.perf_counter() - started
        per_frame = [float(m) for m in re.findall(r"\[frame\].*?\s([\d.]+)s\s*$", proc.stdout, re.M)]
        runs.append({"run": r, "returncode": proc.returncode, "wall_s": round(wall, 3), "frame_s": per_frame})
        if proc.returncode:
            runs[-1]["stderr_tail"] = proc.stderr[-400:]
    frames = [t for run in runs for t in run["frame_s"]]
    return {"stage": "baseline", "frames": FRAMES, "scene": scene or "default", "runs": runs,
            "frame_s": summary(frames), "wall_s": summary([run["wall_s"] for run in runs])}


def load(models: list[str], cold: int, warm: int, out: Path) -> dict:
    from src.infer.router import Router
    smi = NvidiaSmi()
    result: dict = {"stage": "load", "total_vram_mb": smi.total_mb(), "models": {}}
    with Server() as life:
        for model in models:
            for resident in life.loaded_models():
                life.unload(resident)
            time.sleep(3)
            base = smi.used_mb()
            row: dict = {"baseline_vram_mb": base, "cold_load_ms": [], "load_peak_mb": [], "resident_mb": [],
                         "unload_recovery_ms": [], "vram_after_unload_mb": []}
            for _ in range(cold):
                with VramSampler(smi, 0.1) as sampler:
                    t = time.perf_counter()
                    life.load(model, "60s", timeout_s=180)
                    row["cold_load_ms"].append(round((time.perf_counter() - t) * 1000, 1))
                row["load_peak_mb"].append(sampler.peak_mb)
                row["resident_mb"].append(smi.used_mb())
                t = time.perf_counter()
                life.unload(model)
                while life.loaded_models() or (smi.used_mb() or 0) > (base or 0) + 512:
                    if time.perf_counter() - t > 60:
                        break
                    time.sleep(0.1)
                row["unload_recovery_ms"].append(round((time.perf_counter() - t) * 1000, 1))
                row["vram_after_unload_mb"].append(smi.used_mb())
            # warm requests through the real router (lease, load clock, sampler, telemetry)
            router = Router()
            latencies, failures = [], 0
            for i in range(warm):
                try:
                    res = router.run("echo_structured", {"message": f"warm {i}"}, model=model)
                    latencies.append(res.latency_ms)
                except Exception as exc:  # noqa: BLE001
                    failures += 1
                    row.setdefault("errors", []).append(str(exc)[:200])
            row["warm_latency_ms"] = summary(latencies)
            row["warm_failures"] = failures
            row["peak_vram_mb"] = max([v for v in row["load_peak_mb"] + row["resident_mb"] if v] or [0])
            for resident in life.loaded_models():
                life.unload(resident)
            result["models"][model] = {k: (summary(v) if isinstance(v, list) and v and isinstance(v[0], (int, float)) and k.endswith(("_ms", "_mb")) and k != "warm_latency_ms" else v)
                                       for k, v in row.items()}
            result["models"][model]["raw"] = {k: v for k, v in row.items() if isinstance(v, list)}
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["baseline", "load"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--models", default="qwen3.5:4b,qwen3.5:9b")
    ap.add_argument("--cold", type=int, default=5)
    ap.add_argument("--warm", type=int, default=20)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--scene", default=None)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    watcher = watch(args.out / f"{args.stage}_gpu.csv")
    try:
        if args.stage == "baseline":
            # the render takes its own lease inside the CLI hooks; no model may be resident
            result = baseline(args.out, args.repeats, args.scene)
        else:
            with acquire_gpu("infer-bench", 15000, timeout_s=60):
                result = load(args.models.split(","), args.cold, args.warm, args.out)
    finally:
        watcher.terminate()
    result["machine"] = {"gpu": NvidiaSmi().total_mb(), "ollama": SERVER_ENV, "date": time.strftime("%Y-%m-%d %H:%M")}
    (args.out / f"{args.stage}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("runs",)}, indent=2)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
