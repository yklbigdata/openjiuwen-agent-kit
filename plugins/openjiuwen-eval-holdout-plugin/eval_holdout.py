# Copyright 2026 kailong Yang (yklbigdata)
# SPDX-License-Identifier: Apache-2.0
"""Leak-free group-split evaluation and threshold tuning on openjiuwen.agent_evolving.

Calls MetricEvaluator / Case / Metric directly to avoid importing openjiuwen.rsi
in environments affected by #4193 / #4366.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from openjiuwen.agent_evolving.dataset import Case
from openjiuwen.agent_evolving.evaluator.evaluator import MetricEvaluator
from openjiuwen.agent_evolving.evaluator.metrics.base import Metric
from openjiuwen.core.foundation.tool import LocalFunction, ToolCard


def assert_no_group_leakage(
    train: list[dict[str, Any]],
    test: list[dict[str, Any]],
    group_key: str,
) -> None:
    """Raise ValueError if any group identifier appears in both splits."""
    train_groups = {str(item[group_key]) for item in train}
    test_groups = {str(item[group_key]) for item in test}
    overlap = sorted(train_groups & test_groups)
    if overlap:
        raise ValueError(f"检测到组泄漏（{group_key}）: {overlap}")


def group_split(
    items: list[dict[str, Any]],
    group_key: str,
    train_ratio: float = 0.65,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically split items by group so related records never cross splits."""
    if not items:
        raise ValueError("items 不能为空")
    if not 0.0 < train_ratio < 1.0:
        raise ValueError("train_ratio 必须位于 (0, 1)")
    groups = sorted({str(item[group_key]) for item in items})
    if len(groups) < 2:
        raise ValueError("至少需要 2 个独立分组才能切分训练集与留出集")
    rng = random.Random(seed)
    rng.shuffle(groups)
    cut = max(1, min(len(groups) - 1, round(len(groups) * train_ratio)))
    train_set = set(groups[:cut])
    train = [item for item in items if str(item[group_key]) in train_set]
    test = [item for item in items if str(item[group_key]) not in train_set]
    assert_no_group_leakage(train, test, group_key)
    return train, test


class ThresholdAccuracyMetric(Metric):
    """Exact binary accuracy metric subclassing openjiuwen's Metric base class."""

    name = "threshold_accuracy"
    higher_is_better = True

    def compute(self, predicted: Any, label: Any, **kwargs: Any) -> float:
        pred_val = predicted.get("predicted") if isinstance(predicted, dict) else predicted
        label_val = label.get("expected") if isinstance(label, dict) else label
        return 1.0 if bool(pred_val) == bool(label_val) else 0.0


class ThresholdF1Metric(Metric):
    """Per-case F1 contribution aggregated into dataset-level F1 summary."""

    name = "positive_match"
    higher_is_better = True

    def compute(self, predicted: Any, label: Any, **kwargs: Any) -> float:
        pred_b = bool(predicted)
        label_b = bool(label)
        if pred_b and label_b:
            return 1.0
        return 0.0


def _score_predictions(items: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
    cases = [
        Case(
            inputs={"score": float(item["score"]), "id": str(item.get("id", i))},
            label={"expected": bool(item["label"])},
            case_id=str(item.get("id", f"case-{i}")),
        )
        for i, item in enumerate(items)
    ]
    preds = [{"predicted": float(item["score"]) >= threshold} for item in items]
    evaluator = MetricEvaluator(metrics=[ThresholdAccuracyMetric()], aggregate="mean")
    evaluated = evaluator.batch_evaluate(cases, preds)
    accuracy = sum(float(ec.score) for ec in evaluated) / len(evaluated) if evaluated else 0.0

    tp = sum(1 for p, c in zip(preds, cases) if p["predicted"] and c.label["expected"])
    fp = sum(1 for p, c in zip(preds, cases) if p["predicted"] and not c.label["expected"])
    fn = sum(1 for p, c in zip(preds, cases) if not p["predicted"] and c.label["expected"])
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "threshold": round(threshold, 4),
        "count": len(items),
        "accuracy": round(accuracy, 4),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
    }


class HoldoutEvaluator:
    """Tune threshold on train split only and report honest holdout test lift."""

    def __init__(self, baseline_threshold: float = 0.5, group_key: str = "group_id") -> None:
        self.baseline_threshold = baseline_threshold
        self.group_key = group_key

    def run(
        self,
        train: list[dict[str, Any]],
        test: list[dict[str, Any]],
        candidates: list[float] | None = None,
    ) -> dict[str, Any]:
        assert_no_group_leakage(train, test, self.group_key)
        grid = candidates or [round(0.1 * i, 2) for i in range(1, 10)]
        train_scores = [_score_predictions(train, t) for t in grid]
        best_train = max(train_scores, key=lambda row: (row["f1"], row["accuracy"], -abs(row["threshold"] - self.baseline_threshold)))
        best_t = float(best_train["threshold"])

        baseline_train = _score_predictions(train, self.baseline_threshold)
        baseline_test = _score_predictions(test, self.baseline_threshold)
        tuned_test = _score_predictions(test, best_t)

        return {
            "group_key": self.group_key,
            "leakage_free": True,
            "train_count": len(train),
            "test_count": len(test),
            "baseline_threshold": self.baseline_threshold,
            "selected_threshold": best_t,
            "train": {"baseline": baseline_train, "tuned": best_train},
            "test": {
                "baseline": baseline_test,
                "tuned": tuned_test,
                "accuracy_delta": round(tuned_test["accuracy"] - baseline_test["accuracy"], 4),
                "f1_delta": round(tuned_test["f1"] - baseline_test["f1"], 4),
            },
            "evaluator_backend": "openjiuwen.agent_evolving.evaluator.evaluator.MetricEvaluator",
        }

    @staticmethod
    def to_markdown(report: dict[str, Any]) -> str:
        b = report["test"]["baseline"]
        t = report["test"]["tuned"]
        return "\n".join([
            "# 留出集评测对比报告",
            "",
            f"- 切分校验：`{report['group_key']}` 零组泄漏（train={report['train_count']}, test={report['test_count']}）",
            f"- 评测后端：`{report['evaluator_backend']}`",
            f"- 阈值变化：`{report['baseline_threshold']}` → `{report['selected_threshold']}`（仅基于训练集选定）",
            "",
            "| 方案 | 留出集 Accuracy | Precision | Recall | F1 |",
            "|---|---:|---:|---:|---:|",
            f"| 基线 ({b['threshold']}) | {b['accuracy']:.4f} | {b['precision']:.4f} | {b['recall']:.4f} | {b['f1']:.4f} |",
            f"| 调优 ({t['threshold']}) | {t['accuracy']:.4f} | {t['precision']:.4f} | {t['recall']:.4f} | {t['f1']:.4f} |",
            f"| 差值 | {report['test']['accuracy_delta']:+.4f} | - | - | {report['test']['f1_delta']:+.4f} |",
        ])


def load_fixture(path: str | Path) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return list(data["items"])


def build_eval_holdout_tools() -> list[LocalFunction]:
    """Expose leakage-check and holdout comparison tools as openJiuwen LocalFunctions."""

    async def _check_leakage(
        train: list[dict[str, Any]], test: list[dict[str, Any]], group_key: str | None = "group_id"
    ) -> dict[str, Any]:
        gk = group_key or "group_id"
        try:
            assert_no_group_leakage(train, test, gk)
            return {"leakage_free": True, "group_key": gk}
        except ValueError as exc:
            return {"leakage_free": False, "group_key": gk, "error": str(exc)}

    async def _compare_splits(
        train: list[dict[str, Any]],
        test: list[dict[str, Any]],
        baseline_threshold: float | None = 0.5,
        candidates: list[float] | None = None,
        group_key: str | None = "group_id",
    ) -> dict[str, Any]:
        return HoldoutEvaluator(
            baseline_threshold=0.5 if baseline_threshold is None else baseline_threshold,
            group_key=group_key or "group_id",
        ).run(train, test, candidates=candidates)

    return [
        LocalFunction(
            card=ToolCard(
                name="eval_check_leakage",
                description="Verify zero group overlap between train and holdout test splits.",
                stateless=True,
                input_params={
                    "type": "object",
                    "properties": {
                        "train": {"type": "array", "items": {"type": "object"}},
                        "test": {"type": "array", "items": {"type": "object"}},
                        "group_key": {"type": "string"},
                    },
                    "required": ["train", "test"],
                },
            ),
            func=_check_leakage,
        ),
        LocalFunction(
            card=ToolCard(
                name="eval_compare_splits",
                description="Tune a threshold on train only and report honest holdout metrics via MetricEvaluator.",
                stateless=True,
                input_params={
                    "type": "object",
                    "properties": {
                        "train": {"type": "array", "items": {"type": "object"}},
                        "test": {"type": "array", "items": {"type": "object"}},
                        "baseline_threshold": {"type": "number"},
                        "candidates": {"type": "array", "items": {"type": "number"}},
                        "group_key": {"type": "string"},
                    },
                    "required": ["train", "test"],
                },
            ),
            func=_compare_splits,
        ),
    ]
