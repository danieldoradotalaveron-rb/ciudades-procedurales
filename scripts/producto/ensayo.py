"""End-to-end rehearsal of the generator on several cities, timed stage by stage (PRODUCTOR, P2).

    python scripts/producto/ensayo.py plan.json --out docs/ensayo/<date> [--only slug] [--from step] [--full]

``plan.json``: {"cities": [{"slug", "place" | "latlon", "keys": [k1, k2, k3], "brief", "region", "landmark",
"mood", "times"}]}. Every step is one real CLI command, run as the agent would run it for a user; nothing is
patched by hand. Per step it records wall-clock seconds, GPU-busy seconds and peak VRAM (sampled with nvidia-smi
once a second), local-model calls (lines appended to the infer telemetry), the exit code and the tail of the output.
Short renders only: the full render (stages 10-11) runs only with ``--full`` (the user approved it).

Output: ``<out>/<slug>.json`` (every step), ``<out>/<slug>.log`` (full stdout/stderr) and ``<out>/RESUMEN.md``.
A step that fails is recorded and the rehearsal goes on with the next step that does not depend on it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
CLI = [PY, "-m", "src.cli"]
TELEMETRY = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "paris-after-collapse" / "infer" / "calls.jsonl"
FPS = 30


# ----------------------------------------------------------------------------- measurement
class GpuSampler(threading.Thread):
    """Integrates nvidia-smi utilisation over time: busy seconds and peak memory while a step runs."""

    def __init__(self, period=1.0):
        super().__init__(daemon=True)
        self.period, self.busy_s, self.peak_mib, self.samples, self._halt = period, 0.0, 0, 0, threading.Event()

    def run(self):
        last = time.monotonic()
        while not self._halt.is_set():
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used",
                                      "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
                util, mem = (int(x) for x in out.strip().splitlines()[0].split(","))
            except Exception:                                   # noqa: BLE001 - no GPU, no sample
                util, mem = 0, 0
            now = time.monotonic()
            self.busy_s += util / 100.0 * (now - last)
            self.peak_mib = max(self.peak_mib, mem)
            self.samples += 1
            last = now
            self._halt.wait(self.period)

    def stop(self):
        self._halt.set()
        self.join(timeout=3)


def telemetry_lines() -> int:
    try:
        return sum(1 for _ in TELEMETRY.open())
    except OSError:
        return 0


def run_step(name: str, cmd: list[str], log, timeout: int = 3600, cwd: Path = ROOT) -> dict:
    t0 = time.monotonic()
    calls0 = telemetry_lines()
    g = GpuSampler()
    g.start()
    env = {**os.environ, "PYTHONPATH": "", "PYTHONUNBUFFERED": "1"}
    log.write(f"\n$ {' '.join(cmd)}\n")
    log.flush()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env)
        out, err, code = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        out, err, code = (e.stdout or b"").decode(errors="replace"), (e.stderr or b"").decode(errors="replace"), "timeout"
    g.stop()
    dt = time.monotonic() - t0
    log.write(out + ("\n[stderr]\n" + err if err.strip() else "") + f"\n[exit {code}, {dt:.1f} s]\n")
    log.flush()
    tail = "\n".join((out + "\n" + err).strip().splitlines()[-12:])
    rec = {"step": name, "cmd": " ".join(cmd), "exit": code, "seconds": round(dt, 1), "gpu_busy_s": round(g.busy_s, 1),
           "gpu_peak_mib": g.peak_mib, "model_calls": telemetry_lines() - calls0, "tail": tail,
           "traceback": "Traceback" in out + err}
    print(f"[{name}] exit={code} {dt:.1f}s gpu={g.busy_s:.1f}s peak={g.peak_mib}MiB calls={rec['model_calls']}",
          flush=True)
    return rec


# ----------------------------------------------------------------------------- the steps
def key_frames(scene: dict) -> list[int]:
    return [round(k["t_s"] * FPS) for k in scene.get("keys", [])]


def scene_json(slug: str) -> dict:
    return json.loads((ROOT / "scenes" / slug / "scene.json").read_text())


def parse_run(tail_lines: str) -> list[dict]:
    rows = []
    for line in tail_lines.splitlines():
        if line.startswith("{") and '"stage"' in line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


ORDER = ["new", "fetch", "layout", "validate", "viewport", "run", "blocking", "render_keys", "post_keys", "evaluate",
         "final_text", "plan_full", "deliver_full"]


def rehearse(city: dict, out: Path, full: bool, start: str | None, stop: str | None, log) -> dict:
    slug = city["slug"]
    prev = json.loads((out / f"{slug}.json").read_text())["steps"] if start and (out / f"{slug}.json").exists() else []
    steps: list[dict] = [s for s in prev if s["step"] in ORDER[:ORDER.index(start)]] if start else []
    skip = set(ORDER[:ORDER.index(start)]) if start else set()
    if stop:
        skip |= set(ORDER[ORDER.index(stop) + 1:])

    def do(name, cmd, timeout=3600):
        if name in skip:
            return None
        rec = run_step(name, cmd, log, timeout)
        steps.append(rec)
        return rec

    # 1-2. brief and place
    cmd = CLI + ["new", slug, "--keys", ",".join(city["keys"]), "--brief", city.get("brief", "")]
    if city.get("latlon"):
        cmd += ["--latlon", city["latlon"]]
    if city.get("place"):
        cmd += ["--place", city["place"]]
    for opt in ("times", "region", "landmark", "look", "mood"):
        if city.get(opt):
            cmd += [f"--{opt}", city[opt]]
    do("new", cmd, 900)
    do("fetch", CLI + ["fetch", slug], 1800)
    # 5. layers (the skill: layout first, patches later)
    do("layout", CLI + ["layout", slug, "--write"], 1200)
    do("validate", CLI + ["validate", slug], 300)
    try:
        sc = scene_json(slug)
    except OSError:
        return {"slug": slug, "steps": steps, "aborted": "no scene.json"}
    kf = key_frames(sc)
    frames = ",".join(str(f) for f in kf + [0, 225])
    # 3. camera in clay
    do("viewport", CLI + ["frame", slug, "--stage", "viewport", "--frames", frames, "--no-text"], 900)
    # 3-4-6-7. the chain with its gates: fit (key-fit) -> playblast gate -> 5 frames rendered -> post -> evaluate
    r = do("run", CLI + ["run", slug, "--until", "evaluate", "--frames", frames], 3600)
    if r:
        r["stages"] = parse_run(r["tail"])
    # 4. blocking and the silhouette sheet, whatever the gate said
    do("blocking", CLI + ["frame", slug, "--stage", "blocking", "--frames", frames, "--no-text"], 900)
    do("render_keys", CLI + ["render", slug, "--frames", frames], 900)
    do("post_keys", CLI + ["post", slug, "--frames", frames], 900)
    do("evaluate", CLI + ["evaluate", slug, "--json"], 1800)
    # 8. text on the final frames (render + post of those frames are cached)
    do("final_text", CLI + ["frame", slug, "--stage", "final", "--frames", frames], 900)
    # 10-11. what a full delivery would cost (refused without --allow-full) and, with permission, the delivery itself
    do("plan_full", CLI + ["run", slug, "--until", "deliver"], 600)
    if full and "deliver_full" not in skip:
        do("deliver_full", CLI + ["run", slug, "--until", "deliver", "--allow-full"], 7200)
    steps.sort(key=lambda s: ORDER.index(s["step"]) if s["step"] in ORDER else 99)
    rep = {"slug": slug, "city": city, "key_frames": kf, "steps": steps,
           "total_s": round(sum(s["seconds"] for s in steps), 1),
           "gpu_busy_s": round(sum(s["gpu_busy_s"] for s in steps), 1),
           "model_calls": sum(s["model_calls"] for s in steps)}
    (out / f"{slug}.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n")
    return rep


def summary(reps: list[dict], out: Path):
    lines = ["# Ensayo: resumen por ciudad y paso", "",
             "| Ciudad | Paso | Salida | s | GPU s | VRAM pico MiB | llamadas a modelos |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for rep in reps:
        for s in rep["steps"]:
            lines.append(f"| {rep['slug']} | {s['step']} | {s['exit']} | {s['seconds']} | {s['gpu_busy_s']} | "
                         f"{s['gpu_peak_mib']} | {s['model_calls']} |")
        lines.append(f"| {rep['slug']} | **total** | | **{rep.get('total_s')}** | **{rep.get('gpu_busy_s')}** | | "
                     f"{rep.get('model_calls')} |")
    (out / "RESUMEN.md").write_text("\n".join(lines) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plan")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default=None, help="comma-separated slugs")
    ap.add_argument("--from", dest="start", default=None, help="first step to run (the scene already exists)")
    ap.add_argument("--stop", default=None, help="last step to run (e.g. validate: no GPU yet)")
    ap.add_argument("--full", action="store_true", help="also the full render and delivery (the user approved it)")
    ap.add_argument("--summary-only", action="store_true", help="only rebuild RESUMEN.md from the <slug>.json files")
    a = ap.parse_args(argv)
    plan = json.loads(Path(a.plan).read_text())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.summary_only:
        reps = [json.loads((out / f"{c['slug']}.json").read_text()) for c in plan["cities"] if (out / f"{c['slug']}.json").exists()]
        summary(reps, out)
        print((out / "RESUMEN.md").read_text())
        return 0
    only = set(a.only.split(",")) if a.only else None
    reps = []
    for city in plan["cities"]:
        if only and city["slug"] not in only:
            continue
        with (out / f"{city['slug']}.log").open("a") as log:
            log.write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} {city['slug']}\n")
            reps.append(rehearse(city, out, a.full, a.start, a.stop, log))
    summary([r for r in reps if "steps" in r], out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
