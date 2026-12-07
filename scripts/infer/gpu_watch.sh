#!/usr/bin/env bash
# Sample the GPU every 250 ms into a CSV next to a benchmark.
#   scripts/infer/gpu_watch.sh out.csv &   ... run the benchmark ...   kill %1
# Columns: timestamp, memory.total, memory.used, memory.free, utilization.gpu, power.draw.
set -euo pipefail
out="${1:?usage: gpu_watch.sh out.csv [interval_ms]}"
interval="${2:-250}"
mkdir -p "$(dirname "$out")"
exec nvidia-smi \
  --query-gpu=timestamp,memory.total,memory.used,memory.free,utilization.gpu,power.draw \
  --format=csv -lms "$interval" > "$out"
