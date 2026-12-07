"""A small, deterministic CMA-ES in numpy (no dependencies), for the key-fit optimiser.

Hansen's (mu/mu_w, lambda)-CMA-ES with cumulative step-size adaptation and rank-one + rank-mu covariance updates.
It minimises over the unit box: the caller passes bounds and the search runs on ``z in [0, 1]^n`` (``x = lo + z (hi -
lo)``), which makes one step size meaningful for parameters of very different scales (degrees, metres, fractions).
Samples outside the box are evaluated at their clipped point plus a small penalty proportional to how far they were,
and the update uses the unclipped sample (so the distribution does not collapse against a wall).

Determinism: every random number comes from ``numpy.random.default_rng(seed)``; ties in the ranking break on the
sample index. Same seed, same objective, same result, bit for bit (for a deterministic objective).

    res = minimize(f, x0, bounds, sigma0=0.25, max_evals=400, popsize=12, seed=7)
    res.x, res.f, res.evals, res.history   # history: best f after each generation
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Sequence

import numpy as np

BOUND_PENALTY = 1.0          # added to f per unit of (L1) distance outside the box, in unit-box coordinates


@dataclass
class Result:
    x: np.ndarray
    f: float
    evals: int
    generations: int
    history: list[float] = field(default_factory=list)
    stop: str = ""
    trace: list[tuple[np.ndarray, float]] = field(default_factory=list)   # every (x, f) evaluated, in order


class CMAES:
    """Ask / tell interface on the unit box. ``ask()`` returns (lam, n) points in z coordinates."""

    def __init__(self, z0: Sequence[float], sigma0: float = 0.25, popsize: int | None = None, seed: int = 0):
        z0 = np.asarray(z0, np.float64)
        n = self.n = len(z0)
        self.rng = np.random.default_rng(seed)
        self.lam = int(popsize) if popsize else 4 + int(3 * np.log(n))
        self.lam = max(self.lam, 4)
        mu = self.lam // 2
        w = np.log(mu + 0.5) - np.log(np.arange(1, mu + 1))
        self.w = w / w.sum()
        self.mu = mu
        self.mueff = 1.0 / float((self.w ** 2).sum())
        me = self.mueff
        self.cc = (4 + me / n) / (n + 4 + 2 * me / n)
        self.cs = (me + 2) / (n + me + 5)
        self.c1 = 2 / ((n + 1.3) ** 2 + me)
        self.cmu = min(1 - self.c1, 2 * (me - 2 + 1 / me) / ((n + 2) ** 2 + me))
        self.damps = 1 + 2 * max(0.0, np.sqrt((me - 1) / (n + 1)) - 1) + self.cs
        self.chin = np.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
        self.mean = z0.copy()
        self.sigma = float(sigma0)
        self.pc = np.zeros(n)
        self.ps = np.zeros(n)
        self.B = np.eye(n)
        self.D = np.ones(n)
        self.C = np.eye(n)
        self.gen = 0
        self._Y = None

    def ask(self) -> np.ndarray:
        arz = self.rng.standard_normal((self.lam, self.n))
        Y = (arz * self.D) @ self.B.T
        self._Y = Y
        return self.mean + self.sigma * Y

    def tell(self, Z: np.ndarray, f: Sequence[float]) -> None:
        """``Z``: the points ``ask`` returned (unclipped); ``f``: their values (to minimise)."""
        f = np.asarray(f, np.float64)
        order = np.lexsort((np.arange(len(f)), f))          # stable: ties by sample index
        Y = self._Y[order[:self.mu]]
        yw = self.w @ Y
        n = self.n
        self.mean = self.mean + self.sigma * yw
        invsqrtC_yw = self.B @ ((self.B.T @ yw) / self.D)
        self.ps = (1 - self.cs) * self.ps + np.sqrt(self.cs * (2 - self.cs) * self.mueff) * invsqrtC_yw
        gen1 = self.gen + 1
        hsig = float(np.linalg.norm(self.ps) / np.sqrt(1 - (1 - self.cs) ** (2 * gen1)) / self.chin < 1.4 + 2 / (n + 1))
        self.pc = (1 - self.cc) * self.pc + hsig * np.sqrt(self.cc * (2 - self.cc) * self.mueff) * yw
        rank_mu = (Y.T * self.w) @ Y
        self.C = ((1 - self.c1 - self.cmu) * self.C + self.c1 * (np.outer(self.pc, self.pc)
                 + (1 - hsig) * self.cc * (2 - self.cc) * self.C) + self.cmu * rank_mu)
        self.sigma *= float(np.exp((self.cs / self.damps) * (np.linalg.norm(self.ps) / self.chin - 1)))
        self.sigma = float(min(self.sigma, 1.0))
        self.gen = gen1
        self.C = (self.C + self.C.T) / 2
        d, B = np.linalg.eigh(self.C)
        d = np.maximum(d, 1e-14)
        self.D = np.sqrt(d)
        self.B = B


def minimize(f: Callable[[np.ndarray], float], x0: Sequence[float], bounds: Sequence[tuple[float, float]], *,
             sigma0: float = 0.25, max_evals: int = 400, popsize: int | None = None, seed: int = 0,
             ftarget: float | None = None, tol_sigma: float = 1e-4, record: bool = False) -> Result:
    """Minimise ``f(x)`` (``x`` in real units, inside ``bounds``) with at most ``max_evals`` evaluations. Stops early
    when ``f <= ftarget`` or the step size falls under ``tol_sigma`` (unit-box coordinates)."""
    lo = np.array([b[0] for b in bounds], np.float64)
    hi = np.array([b[1] for b in bounds], np.float64)
    span = np.where(hi > lo, hi - lo, 1.0)
    z0 = np.clip((np.asarray(x0, np.float64) - lo) / span, 0.0, 1.0)
    es = CMAES(z0, sigma0=sigma0, popsize=popsize, seed=seed)
    best_x, best_f = lo + z0 * span, np.inf
    evals, hist, trace = 0, [], []
    stop = "max_evals"
    # the start point is evaluated first so the result is never worse than it
    fx = float(f(best_x))
    evals += 1
    best_f = fx
    if record:
        trace.append((best_x.copy(), fx))
    while evals < max_evals:
        Z = es.ask()
        k = min(len(Z), max_evals - evals)
        vals = np.full(len(Z), np.inf)
        for i in range(len(Z)):
            zc = np.clip(Z[i], 0.0, 1.0)
            if i >= k:
                vals[i] = np.max(vals[:k]) if k else 0.0        # unevaluated tail of the last generation: worst-rank
                continue
            x = lo + zc * span
            v = float(f(x))
            evals += 1
            if record:
                trace.append((x.copy(), v))
            if v < best_f:
                best_f, best_x = v, x
            vals[i] = v + BOUND_PENALTY * float(np.abs(Z[i] - zc).sum())
        if k < len(Z):
            break
        es.tell(Z, vals)
        hist.append(float(best_f))
        if ftarget is not None and best_f <= ftarget:
            stop = "ftarget"
            break
        if es.sigma < tol_sigma:
            stop = "sigma"
            break
    return Result(np.asarray(best_x), float(best_f), evals, es.gen, hist, stop, trace)
