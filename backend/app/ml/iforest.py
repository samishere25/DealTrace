"""Isolation Forest pricing outliers, one model per product type (spec 12.3): IsolationForest(n_estimators=200,
contamination="auto", random_state=42) on the pricing features. The outlier score is the negated sklearn score (higher =
more unusual); the percentile is its rank among the training scores; is_outlier at or above the 95th percentile."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest

from app.ml.features import PRICING_FEATURES

OUTLIER_PERCENTILE = 0.95
MIN_ROWS = 20


@dataclass
class PricingModel:
    product_type: str
    forest: Any
    train_scores: list[float]  # sorted

    def score(self, rows: list[dict[str, Any]]) -> list[tuple[float, float, bool]]:
        if not rows:
            return []
        x = np.array([[r[f] for f in PRICING_FEATURES] for r in rows], dtype=float)
        out = []
        for s in (-self.forest.score_samples(x)).tolist():
            pct = bisect_right(self.train_scores, s) / len(self.train_scores)
            out.append((round(s, 4), round(min(pct, 0.9999), 4), pct >= OUTLIER_PERCENTILE))
        return out


def train(product_type: str, rows: list[dict[str, Any]]) -> tuple[PricingModel, dict[str, Any]]:
    if len(rows) < MIN_ROWS:
        raise ValueError(f"{product_type}: {len(rows)} rows, need at least {MIN_ROWS}")
    x = np.array([[r[f] for f in PRICING_FEATURES] for r in rows], dtype=float)
    forest = IsolationForest(n_estimators=200, contamination="auto", random_state=42).fit(x)
    scores = sorted((-forest.score_samples(x)).tolist())
    model = PricingModel(product_type, forest, scores)
    q = np.quantile(scores, [0.05, 0.25, 0.5, 0.75, 0.95])
    outliers = sum(1 for s in scores if bisect_right(scores, s) / len(scores) >= OUTLIER_PERCENTILE)
    metrics = {"rows": len(rows), "outliers_at_p95": outliers,
               "score_quantiles": {k: round(float(v), 4) for k, v in zip(("p05", "p25", "p50", "p75", "p95"), q, strict=True)}}  # fmt: skip
    return model, metrics
