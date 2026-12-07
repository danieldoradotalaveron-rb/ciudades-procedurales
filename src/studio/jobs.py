"""The job queue: one worker for the GPU lane and one for the CPU lane, live events, cancel.

A job is a command (``argv``, run as a subprocess in its own process group so cancelling kills the render pool too)
or a Python callable (``fn(job, emit)``, for the cheap in-process work). GPU-lane jobs hold the GPU lease
(src/infer/gpu.py) unless they take it themselves (``own_lease``: ``cli render`` and ``cli run`` do).
"""
from __future__ import annotations

import os
import queue
import re
import signal
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

PROGRESS = re.compile(r"\[(?P<tag>[\w-]+)\]\s+(?:frame\s+(?P<f>\d+)|(?P<a>\d+)/(?P<b>\d+))")
OWN_LEASE = ("render", "run")


@dataclass
class Job:
    id: str
    kind: str
    slug: str | None
    lane: str                                   # "gpu" | "cpu"
    title: str = ""
    argv: list[str] | None = None
    estimate_s: float | None = None
    status: str = "queued"                      # queued | running | done | failed | cancelled
    progress: float | None = None
    log: list[str] = field(default_factory=list)
    returncode: int | None = None
    result: Any = None
    created: float = field(default_factory=time.time)
    started: float | None = None
    ended: float | None = None
    total: int | None = None                    # frames expected, when known (for the progress ratio)

    def public(self) -> dict:
        d = asdict(self)
        d["log"] = self.log[-12:]
        return d


class Bus:
    """Fan-out of events to the SSE subscribers."""

    def __init__(self):
        self._subs: list[queue.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=500)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def publish(self, event: dict):
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass


class JobQueue:
    def __init__(self, cwd: Path, on_finish: Callable[[Job], None] | None = None, bus: Bus | None = None,
                 lease_fn: Callable | None = None, popen=subprocess.Popen, env: dict | None = None):
        self.cwd = Path(cwd)
        self.bus = bus or Bus()
        self.on_finish = on_finish
        self._lease_fn = lease_fn
        self._popen = popen
        self._env = env
        self.jobs: dict[str, Job] = {}
        self._procs: dict[str, Any] = {}
        self._fns: dict[str, Callable] = {}
        self._after: dict[str, Callable] = {}
        self._cancel: set[str] = set()
        self._q = {"gpu": queue.Queue(), "cpu": queue.Queue()}
        self._lock = threading.Lock()
        self._n = 0
        self._stop = False
        self._threads = [threading.Thread(target=self._worker, args=(lane,), daemon=True, name=f"studio-{lane}")
                         for lane in self._q]
        for t in self._threads:
            t.start()

    # ------------------------------------------------------------------ API
    def submit(self, kind: str, *, slug: str | None = None, lane: str = "cpu", argv: list[str] | None = None,
               fn: Callable | None = None, title: str = "", estimate_s: float | None = None,
               total: int | None = None, after: Callable | None = None) -> Job:
        if (argv is None) == (fn is None):
            raise ValueError("a job is either argv or fn")
        with self._lock:
            self._n += 1
            job = Job(id=f"j{self._n:04d}", kind=kind, slug=slug, lane=lane, title=title or kind, argv=argv,
                      estimate_s=estimate_s, total=total)
            self.jobs[job.id] = job
            if fn:
                self._fns[job.id] = fn
            if after:
                self._after[job.id] = after
        self._emit(job)
        self._q[lane].put(job.id)
        return job

    def cancel(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        with self._lock:
            self._cancel.add(job_id)
            proc = self._procs.get(job_id)
        if job.status == "queued":
            job.status, job.ended = "cancelled", time.time()
            self._finish(job)
        elif proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
        return job

    def list(self) -> list[dict]:
        return [j.public() for j in self.jobs.values()]

    def wait(self, job_id: str, timeout: float = 30.0) -> Job:
        t0 = time.time()
        job = self.jobs[job_id]
        while job.status in ("queued", "running"):
            if time.time() - t0 > timeout:
                raise TimeoutError(job_id)
            time.sleep(0.01)
        return job

    def close(self):
        self._stop = True
        for q in self._q.values():
            q.put(None)

    # ------------------------------------------------------------------ internals
    def _emit(self, job: Job):
        self.bus.publish({"type": "job", "job": job.public()})

    def _finish(self, job: Job):
        self._emit(job)
        if self.on_finish:
            try:
                self.on_finish(job)
            except Exception:                                         # noqa: BLE001 - persistence must not kill the worker
                pass

    def _worker(self, lane: str):
        while not self._stop:
            jid = self._q[lane].get()
            if jid is None:
                return
            job = self.jobs[jid]
            if job.status != "queued":
                continue
            job.status, job.started = "running", time.time()
            self._emit(job)
            lease = None
            try:
                if lane == "gpu" and job.kind not in OWN_LEASE:
                    lease = self._take_lease(job)
                if job.argv is not None:
                    self._run_proc(job)
                else:
                    self._run_fn(job)
            except Exception as e:                                     # noqa: BLE001
                job.status, job.result = "failed", f"{type(e).__name__}: {e}"
            finally:
                if lease is not None:
                    lease.release()
            after = self._after.pop(job.id, None)
            if after is not None and job.status == "done":      # e.g. the findings become questions BEFORE "done" is announced
                job.status = "running"
                try:
                    after(job)
                except Exception as e:                                 # noqa: BLE001
                    job.log.append(f"[studio] after-hook failed: {type(e).__name__}: {e}")
                job.status = "done"
            job.ended = time.time()
            if job.id in self._cancel and job.status != "done":
                job.status = "cancelled"
            self._finish(job)

    def _take_lease(self, job):
        if self._lease_fn is False:
            return None
        if self._lease_fn is not None:
            return self._lease_fn(job)
        from src.infer.gpu import acquire_gpu
        return acquire_gpu(f"studio-{job.kind}", 3000, timeout_s=3600)

    def _run_fn(self, job: Job):
        def emit(progress=None, line=None):
            if progress is not None:
                job.progress = progress
            if line:
                job.log.append(line)
            self._emit(job)
        job.result = self._fns[job.id](job, emit)
        job.status = "done"
        job.progress = 1.0

    def _run_proc(self, job: Job):
        env = dict(os.environ if self._env is None else self._env)
        if job.slug:
            env["SCENE"] = job.slug
        proc = self._popen(job.argv, cwd=self.cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, bufsize=1, start_new_session=True)
        with self._lock:
            self._procs[job.id] = proc
        last = 0.0
        for line in proc.stdout:
            line = line.rstrip()
            job.log.append(line)
            m = PROGRESS.search(line)
            if m:
                if m["a"] is not None and int(m["b"]):
                    job.progress = int(m["a"]) / int(m["b"])
                elif m["f"] is not None and job.total:
                    job.progress = min(0.99, (job.progress or 0.0) + 1.0 / job.total)
            if time.time() - last > 0.2:
                last = time.time()
                self._emit(job)
        job.returncode = proc.wait()
        with self._lock:
            self._procs.pop(job.id, None)
        job.status = "done" if job.returncode == 0 else "failed"
        if job.status == "done":
            job.progress = 1.0
