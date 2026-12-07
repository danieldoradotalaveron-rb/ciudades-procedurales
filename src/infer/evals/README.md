# Evaluation artifacts

Runtime results go to the external cache by default (`infer eval ... --out` overrides it). The results below
are committed because they pick the model.

```
infer eval <capability> --cases src/infer/evals/<capability>/cases.jsonl [--model M ...] \
    [--reasoning-effort none|low|medium|high] [--vram-mb N] --out src/infer/evals/results/<name>.json
```

`eval` takes the GPU lease (`src/infer/gpu.py`) for the whole run, samples `nvidia-smi` after every call and
unloads each model (`keep_alive: 0`) before the next one. Each case line is `{"name","input","expected"}`.

## Setup of the runs (2026-10-25)

- Ollama 0.40.11 (user-space install in `~/.local/ollama`, models in `~/.ollama`), `OLLAMA_CONTEXT_LENGTH=8192`.
- RTX 5070 Ti 16 GB, nothing else on the GPU except the desktop (about 0.9 GB, included in the VRAM column).
- Tags pulled as named in the plan, no substitution: `qwen3.5:4b` (3.3 GB), `qwen3.5:9b` (6.6 GB),
  `gpt-oss:20b` (13 GB). Temperature 0, structured output through `response_format` json_schema.
- Router policy as in production: up to 2 retries, which walk down the candidate list (with `--model` the list has
  one entry, so a retry repeats the same deterministic answer).

## Cases

- `echo_structured/cases.jsonl`: 6 inputs (accents, long string, newline, empty tags). Trivial capability.
- `scene_patch/cases.jsonl`: 14 cases. 13 come from real changes in the history of the Paris `scene.json`
  (the case name ends with the commit); the request is written by hand and the expected patch is the real diff.
  The context is the relevant scene sections with the pre-change values; the patch is validated against the
  current scene. Areas: look 7, text 3, camera 3, timeline 2 (`timeline-hand-flare` is hand-written, a merge
  patch must resend the whole list).
- Validator (`scene_patch_valid` in `src/infer/capabilities.py`): non-empty patch; value types preserved and no
  invented top-level sections (the engine's `validate` ignores types in most sections: `"contrast": "x"` passes);
  then `src.agent.patch.validate_raw` on the merged scene (what `apply_patch` runs) and `plan_patch` (what
  `cli plan-change` runs).
- Metrics: `valid` = passes schema and validator; `exact` = patch equals the real one; `paths` = touches exactly the
  same leaf paths (lists are leaves); latency is per case including retries and, for the first case, the cold load.

## Results

`scene_patch`, 14 cases, per-candidate default effort (qwen: thinking off, gpt-oss: low).
File: `results/scene_patch.json`.

| Model | valid | exact | paths | p50 | p95 | VRAM peak |
| --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:4b | 13/14 (93%) | 10/14 (71%) | 12/14 (86%) | 0.46 s | 1.3 s | 5.1 GB |
| qwen3.5:9b | 14/14 (100%) | 13/14 (93%) | 14/14 (100%) | 0.66 s | 4.3 s | 7.7 GB |
| gpt-oss:20b (low) | 13/14 (93%) | 10/14 (71%) | 12/14 (86%) | 0.45 s | 2.7 s | 13.6 GB |

`scene_patch` with thinking on (`--reasoning-effort medium`). File: `results/scene_patch_thinking.json`.

| Model | valid | exact | paths | p50 | p95 | VRAM peak |
| --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:4b | 7/14 (50%) | 7/14 | 7/14 | 14.4 s | 23.8 s | 5.1 GB |
| qwen3.5:9b | 12/14 (86%) | 9/14 (64%) | 12/14 | 3.1 s | 6.1 s | 7.7 GB |
| gpt-oss:20b (medium) | 14/14 (100%) | 12/14 (86%) | 14/14 | 1.5 s | 6.4 s | 13.6 GB |

`echo_structured`, 6 cases (`results/echo_structured.json`, budget 20 s): qwen3.5:4b and 9b 6/6 valid and exact,
p50 0.27 / 0.34 s. gpt-oss:20b 3/6: the first two calls hit the 20 s budget on the cold 13 GB load; warm re-run
(`results/echo_structured_gptoss_warm.json`) 6/6, p50 0.35 s.

VRAM is the whole-GPU reading, so subtract about 0.9 GB for the desktop. Cold load of gpt-oss:20b takes several
seconds, qwen3.5 a few.

## Findings

- Thinking hurts the small Qwen models here: the reasoning eats `max_tokens` and the content comes back empty
  (4b: 5 of 7 failures), and the cases are mechanical edits. Keep `reasoning_effort = "none"` for them.
- Failures in the default run are all shape errors: 4b and gpt-oss sent a patch with a wrong shape (flattened
  keys such as `"line2"` at top level, a timeline resent without the events other fields point to). 9b made none.
- The engine's `validate` is type-lenient, hence the extra shape check; without it validity would read about 100%
  for every model while `exact` stays the discriminating number.
- 14 cases at temperature 0, one run each: differences of one case (7%) are noise. The candidates are not
  separated by validity, only 9b is clearly ahead on exactness.

## Recommendation

- `scene_patch`: qwen3.5:9b with thinking off. It is the smallest model that passes 100% validity and 93% exactness,
  needs about 6.8 GB (room for 1-2 preview workers), and answers in under a second. It is first in the capability
  list. gpt-oss:20b with medium effort is as valid but needs the GPU alone (13.6 GB), so it only makes sense with
  the render stopped. qwen3.5:4b is fine for the trivial capability and as a cheap first try, not for patches.
- Router default (`infer.toml`-level policy): qwen3.5:9b, `reasoning_effort = "none"`, gpt-oss:20b only as a
  last candidate for capabilities that need reasoning, under the GPU lease with the render stopped.
- Not yet established: whether delegating beats Claude on cost (no Claude baseline run), and behaviour on requests
  the Paris history does not cover (new keys, ambiguous requests).
