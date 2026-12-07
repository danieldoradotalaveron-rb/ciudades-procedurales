"""A compact deterministic gradient-boosted regression-stump model."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class _Stump:
    feature: int
    threshold: float
    left: float
    right: float


class GradientBoostingHeightModel:
    def __init__(self, estimators: int = 64, learning_rate: float = 0.08):
        self.estimators = estimators
        self.learning_rate = learning_rate
        self.base = 0.0
        self.stumps: list[_Stump] = []

    def fit(self, features: np.ndarray, target: np.ndarray) -> "GradientBoostingHeightModel":
        x = np.asarray(features, dtype=np.float64)
        y = np.asarray(target, dtype=np.float64)
        if x.ndim != 2 or y.shape != (x.shape[0],) or len(y) == 0:
            raise ValueError("gradient boosting needs X[n, p] and a non-empty y[n]")
        self.base = float(np.mean(y))
        prediction = np.full_like(y, self.base)
        self.stumps = []
        for _ in range(self.estimators):
            residual = y - prediction
            best: tuple[float, _Stump] | None = None
            for feature in range(x.shape[1]):
                unique = np.unique(x[:, feature])
                if len(unique) < 2:
                    continue
                thresholds = (unique[:-1] + unique[1:]) * 0.5
                if len(thresholds) > 24:
                    thresholds = np.quantile(thresholds, np.linspace(0.05, 0.95, 24))
                for threshold in thresholds:
                    left_mask = x[:, feature] <= threshold
                    if not np.any(left_mask) or np.all(left_mask):
                        continue
                    left = float(np.mean(residual[left_mask]))
                    right = float(np.mean(residual[~left_mask]))
                    error = float(np.sum((residual - np.where(left_mask, left, right)) ** 2))
                    candidate = _Stump(feature, float(threshold), left, right)
                    if best is None or error < best[0]:
                        best = error, candidate
            if best is None:
                break
            stump = best[1]
            update = np.where(x[:, stump.feature] <= stump.threshold, stump.left, stump.right)
            prediction += self.learning_rate * update
            self.stumps.append(stump)
            if float(np.mean(np.abs(residual))) < 0.02:
                break
        return self

    def predict(self, features: np.ndarray) -> np.ndarray:
        x = np.asarray(features, dtype=np.float64)
        result = np.full(x.shape[0], self.base, dtype=np.float64)
        for stump in self.stumps:
            result += self.learning_rate * np.where(
                x[:, stump.feature] <= stump.threshold, stump.left, stump.right
            )
        return result
