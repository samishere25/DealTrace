"""XGBoost reviewer-confirmation model (spec 12.3): XGBClassifier(max_depth=4, n_estimators=300, learning_rate=0.05).
Labels in v1 are synthetic: a firing on a planted issue = confirmed, any other firing = dismissed. The split is by deal,
so no deal is in both sets. Metrics: AUC and Brier score. The probability is shown beside the priority score as a
"second opinion (synthetic-trained model)" and is never part of the score."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit
from xgboost import XGBClassifier

from app.ml.features import CONFIRM_FEATURES


@dataclass
class ConfirmModel:
    booster: Any
    rule_codes: dict[str, int]

    def predict(self, rows: list[dict[str, float]]) -> list[float]:
        if not rows:
            return []
        x = np.array([[r[f] for f in CONFIRM_FEATURES] for r in rows], dtype=float)
        return [round(float(p), 4) for p in self.booster.predict_proba(x)[:, 1]]


def train(rows: list[dict[str, float]], labels: list[int], groups: list[str], rule_codes: dict[str, int],
          test_size: float = 0.25) -> tuple[ConfirmModel, dict[str, Any]]:  # fmt: skip
    if len(set(labels)) < 2:
        raise ValueError("the labels need both confirmed and dismissed examples")
    x = np.array([[r[f] for f in CONFIRM_FEATURES] for r in rows], dtype=float)
    y = np.array(labels)
    train_idx, test_idx = next(
        GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=42).split(x, y, groups)
    )
    clf = XGBClassifier(
        max_depth=4, n_estimators=300, learning_rate=0.05, random_state=42, eval_metric="logloss"
    )
    clf.fit(x[train_idx], y[train_idx])
    p = clf.predict_proba(x[test_idx])[:, 1]
    yt = y[test_idx]
    metrics = {
        "rows": len(rows), "train_rows": len(train_idx), "test_rows": len(test_idx),
        "test_deals": len({groups[i] for i in test_idx}), "positives": int(y.sum()),
        "auc": round(float(roc_auc_score(yt, p)), 4) if len(set(yt.tolist())) == 2 else None,
        "brier": round(float(brier_score_loss(yt, p)), 4),
    }  # fmt: skip
    clf.fit(x, y)  # the stored model uses every row; the metrics come from the held-out deals
    return ConfirmModel(clf, dict(rule_codes)), metrics
