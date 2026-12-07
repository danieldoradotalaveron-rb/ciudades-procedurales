"""Command-line entry point for delegated inference."""

from __future__ import annotations

import argparse
import json
import subprocess
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .capabilities import CapabilityRegistry
from .gpu import acquire_gpu
from .eval import evaluate, load_cases, select_split, write_result
from .router import Router
from .telemetry import Telemetry, cache_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="infer", description="Bounded delegated inference")
    parser.add_argument("--capabilities-dir", type=Path)
    parser.add_argument("--telemetry", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities", help="list available capability contracts")
    run = commands.add_parser("run", help="run a capability")
    run.add_argument("capability")
    run.add_argument("--input", required=True, help="JSON value or @path/to/value.json")
    report = commands.add_parser("report", help="aggregate JSONL telemetry")
    report.add_argument("--claude-cost-eur", type=float)
    report.add_argument("--include-simulated", action="store_true", help="count calls made with injected test clients")
    evaluation = commands.add_parser("eval", help="evaluate every candidate model")
    evaluation.add_argument("capability")
    evaluation.add_argument("--cases", type=Path, required=True, help="JSONL evaluation cases")
    evaluation.add_argument("--out", type=Path)
    evaluation.add_argument("--validate-only", action="store_true")
    evaluation.add_argument("--model", action="append", help="only this candidate (repeatable)")
    evaluation.add_argument("--reasoning-effort", help="override every candidate's reasoning_effort (none/low/medium/high)")
    evaluation.add_argument("--split", choices=["dev", "holdout", "all"], default="dev",
                            help="dev (70 %%) is the one to look at while tuning; holdout (30 %%) is for promotion")
    evaluation.add_argument("--promote", action="store_true",
                            help="run dev and holdout, score, and approve the smallest model that passes both "
                                 "(writes config/infer/models.lock.json and evals/promotions/)")
    evaluation.add_argument("--vram-mb", type=int, default=15000,
                            help="VRAM claimed on the GPU lease while the evaluation runs")
    evaluation.add_argument("--lease-timeout", type=float, default=None,
                            help="seconds to wait for the GPU lease (default: wait forever)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    registry = CapabilityRegistry(args.capabilities_dir)
    telemetry = Telemetry(args.telemetry)
    if args.command == "capabilities":
        result: Any = registry.list()
    elif args.command == "report":
        result = telemetry.report(args.claude_cost_eur, include_simulated=args.include_simulated)
    elif args.command == "run":
        result = asdict(Router(registry=registry, telemetry=telemetry).run(
            args.capability, _json_argument(args.input)
        ))
    else:
        cases = load_cases(args.cases)
        capability = registry.get(args.capability)
        for case in cases:
            capability.validate_input(case.input)
            if case.expected is not None:
                capability.validate_output(case.input, case.expected)
        if args.validate_only:
            result = {"capability": args.capability, "cases": len(cases), "valid": True}
        else:
            with acquire_gpu("infer-eval", args.vram_mb, timeout_s=args.lease_timeout):
                router = Router(registry=registry, telemetry=telemetry, reasoning_effort=args.reasoning_effort)
                run = lambda subset: evaluate(router, args.capability, subset, models=args.model,  # noqa: E731
                                              vram_probe=_vram_used_mb, unload=_unload_ollama)
                if args.promote:
                    result = _promote(registry, args.capability, run, cases)
                else:
                    result = run(select_split(cases, args.split))
                    result["split"] = args.split
            destination = args.out or cache_dir() / "evals" / f"{args.capability}.{args.split}.json"
            result["reasoning_effort"] = args.reasoning_effort or "per-candidate default"
            write_result(result, destination)
            result["output"] = str(destination)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _promote(registry: CapabilityRegistry, name: str, run: Any, cases: Any) -> dict[str, Any]:
    from .lock import ModelLock
    from .promote import apply, decide
    capability = registry.get(name)
    dev, holdout = run(select_split(cases, "dev")), run(select_split(cases, "holdout"))
    lock = ModelLock.load()
    sizes = {c.model: (lock.get(c.model).artifact_size_bytes or 0) if lock.get(c.model) else 0
             for c in capability.candidates}
    decision = decide(capability, dev, holdout, sizes)
    decision["record"] = str(apply(decision))
    return {"capability": name, "promotion": decision, "dev": dev, "holdout": holdout}


def _json_argument(argument: str) -> Any:
    if argument.startswith("@"):
        return json.loads(Path(argument[1:]).read_text(encoding="utf-8"))
    return json.loads(argument)


def _vram_used_mb() -> float | None:
    """Total GPU memory in use (MiB) from nvidia-smi, or None without it."""

    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, check=True).stdout
        return float(out.splitlines()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _unload_ollama(candidate: Any) -> None:
    """Ask Ollama to drop the model (keep_alive 0) so the next candidate is measured alone."""

    if candidate.backend != "ollama":
        return
    body = json.dumps({"model": candidate.model, "keep_alive": 0}).encode()
    request = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(request, timeout=30).read()
    except OSError:
        pass
