# Delegated inference (`src.infer`)

This package is a bounded worker layer, not an autonomous agent. The caller chooses
a named capability; its TOML contract fixes the schemas, eligible models, retry
limit, remote-fallback permission and request budget. Outputs are accepted only
after JSON Schema and semantic validation.

The default backend is Ollama's OpenAI-compatible endpoint at
`http://127.0.0.1:11434/v1`. No model is downloaded or started by this package.

## Commands

Run from the repository root:

```bash
python3 -m src.infer capabilities
python3 -m src.infer run echo_structured --input '{"message":"hello"}'
python3 -m src.infer report --claude-cost-eur 0.05
python3 -m src.infer eval echo_structured --cases /path/to/cases.jsonl
python3 -m src.infer eval echo_structured --cases /path/to/cases.jsonl --validate-only
python3 -m src.infer.mcp
```

An evaluation case is one JSON object per line:

```json
{"name":"basic","input":{"message":"hello"},"expected":{"message":"hello"}}
```

Evaluation results and call telemetry default to
`$XDG_CACHE_HOME/paris-after-collapse/infer/` (or `~/.cache/...`), never the
repository. Override telemetry with `--telemetry` for tests or operations.

## Capability contract

Add a TOML file under `capabilities/`; the router requires no edit. Contracts carry
JSON input/output schemas, context and vision requirements, an optional registered
semantic validator, budgets and an ordered allow-list of candidate models. At most
two retries are honoured. Remote candidates are excluded unless that capability
explicitly enables remote fallback. A model override exists only for the evaluation
harness and must still name an eligible declared candidate.

## GPU lease

`acquire_gpu(kind, vram_mb)` takes a process-wide advisory file lock and returns a
context manager. It records the requested VRAM for coordination but deliberately
does not touch CUDA or inspect hardware:

```python
from src.infer import acquire_gpu

with acquire_gpu("inference", 3000, timeout_s=10):
    run_local_model()
```

Claude's integration should put rendering behind this same API. The lock defaults
to the external cache directory and can be overridden with `lock_path` in tests.

## MCP

`python3 -m src.infer.mcp` is a newline-delimited JSON-RPC stdio server implementing
MCP tools `infer_capabilities`, `infer_run`, and `infer_report`. It uses the exact
same registry, router and telemetry objects as the Python and CLI interfaces.
