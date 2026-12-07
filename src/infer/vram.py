"""GPU memory readings. Never initialises CUDA: it only asks `nvidia-smi`."""

from __future__ import annotations

import subprocess
import threading


class NvidiaSmi:
    def _query(self, field: str) -> float | None:
        try:
            out = subprocess.run(["nvidia-smi", f"--query-gpu={field}", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10, check=True).stdout
            return float(out.splitlines()[0])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return None

    def used_mb(self) -> float | None:
        return self._query("memory.used")

    def total_mb(self) -> float | None:
        return self._query("memory.total")


class VramSampler:
    """Peak VRAM (MiB) read from *probe* every *interval_s* while the block runs."""

    def __init__(self, probe, interval_s: float = 0.25):
        self.probe, self.interval_s = probe, interval_s
        self.peak_mb: float | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _sample(self) -> None:
        value = self.probe.used_mb()
        if value is not None:
            self.peak_mb = value if self.peak_mb is None else max(self.peak_mb, value)

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_s):
            self._sample()

    def __enter__(self) -> "VramSampler":
        self._sample()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="vram-sampler")
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._sample()
