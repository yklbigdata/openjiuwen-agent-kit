# Copyright 2026 kailong Yang (yklbigdata)
# SPDX-License-Identifier: Apache-2.0
import asyncio
from pathlib import Path

import pytest

from eval_holdout import (
    HoldoutEvaluator,
    ThresholdAccuracyMetric,
    assert_no_group_leakage,
    build_eval_holdout_tools,
    group_split,
    load_fixture,
)

FIXTURES = Path(__file__).resolve().parents[1] / "plugins" / "openjiuwen-eval-holdout-plugin" / "fixtures"


def test_group_split_prevents_leakage_and_detector_catches_overlap():
    items = load_fixture(FIXTURES / "ticket_routing_eval.json")
    train, test = group_split(items, group_key="group_id", train_ratio=0.65, seed=7)
    assert train and test
    assert_no_group_leakage(train, test, "group_id")

    leaked = test + [train[0]]
    with pytest.raises(ValueError, match="组泄漏"):
        assert_no_group_leakage(train, leaked, "group_id")


@pytest.mark.parametrize("fixture_name", ["ticket_routing_eval.json", "doc_retrieval_eval.json"])
def test_holdout_evaluator_runs_real_metric_evaluator(fixture_name):
    items = load_fixture(FIXTURES / fixture_name)
    train, test = group_split(items, group_key="group_id", train_ratio=0.65, seed=42)
    report = HoldoutEvaluator(baseline_threshold=0.5).run(
        train, test, candidates=[0.5, 0.6, 0.65, 0.7, 0.75, 0.8]
    )
    assert report["leakage_free"] is True
    assert report["evaluator_backend"] == "openjiuwen.agent_evolving.evaluator.evaluator.MetricEvaluator"
    assert report["test"]["tuned"]["accuracy"] >= report["test"]["baseline"]["accuracy"]
    md = HoldoutEvaluator.to_markdown(report)
    assert "留出集评测对比报告" in md and "零组泄漏" in md


def test_threshold_selection_only_sees_train():
    train = [
        {"id": "1", "group_id": "g1", "score": 0.9, "label": True},
        {"id": "2", "group_id": "g1", "score": 0.6, "label": False},
        {"id": "3", "group_id": "g2", "score": 0.8, "label": True},
        {"id": "4", "group_id": "g2", "score": 0.5, "label": False},
    ]
    test_a = [
        {"id": "5", "group_id": "g3", "score": 0.95, "label": False},
        {"id": "6", "group_id": "g4", "score": 0.1, "label": True},
    ]
    test_b = [
        {"id": "5", "group_id": "g3", "score": 0.95, "label": True},
        {"id": "6", "group_id": "g4", "score": 0.1, "label": False},
    ]
    ev = HoldoutEvaluator(baseline_threshold=0.5)
    r_a = ev.run(train, test_a, candidates=[0.5, 0.7, 0.85])
    r_b = ev.run(train, test_b, candidates=[0.5, 0.7, 0.85])
    assert r_a["selected_threshold"] == r_b["selected_threshold"]


def test_eval_holdout_tools():
    assert ThresholdAccuracyMetric().compute(True, True) == 1.0
    tools = build_eval_holdout_tools()
    assert {t.card.name for t in tools} == {"eval_check_leakage", "eval_compare_splits"}
    items = load_fixture(FIXTURES / "ticket_routing_eval.json")
    train, test = group_split(items, group_key="group_id")
    res = asyncio.run(tools[0].invoke({"train": train, "test": test}))
    assert res["leakage_free"] is True
