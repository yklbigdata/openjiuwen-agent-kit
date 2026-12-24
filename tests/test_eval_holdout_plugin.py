import json
from pathlib import Path

import pytest
from openjiuwen.agent_evolving.evaluator.evaluator import MetricEvaluator
from eval_holdout import HoldoutEvaluator, assert_no_group_leakage, eval_tools, group_split

FIXTURES = Path(__file__).resolve().parents[1] / 'plugins/openjiuwen-eval-holdout-plugin/fixtures'


@pytest.mark.parametrize('name,group', [('ticket_routing_eval', 'customer_id'), ('doc_retrieval_eval', 'document_id')])
def test_real_metric_evaluator_and_reports(name, group, monkeypatch):
    items = json.loads((FIXTURES / (name + '.json')).read_text())
    calls = []
    original = MetricEvaluator.batch_evaluate
    def record(self, cases, predictions, **kwargs):
        calls.append(len(cases))
        return original(self, cases, predictions, **kwargs)
    monkeypatch.setattr(MetricEvaluator, 'batch_evaluate', record)
    evaluator = HoldoutEvaluator(group, [0.25, 0.45, 0.65, 0.8])
    result = evaluator.evaluate(items)
    assert calls and sum(calls) > len(items)
    assert result['json']['train_count'] + result['json']['test_count'] == len(items)
    assert json.loads(evaluator.to_json(items))['tuned']['test_score'] >= 0
    assert '| baseline |' in result['markdown'] and '| tuned |' in result['markdown']
    train, test = group_split(items, group)
    assert_no_group_leakage(train, test, group)
    with pytest.raises(AssertionError, match='分组泄漏'):
        assert_no_group_leakage(train, test + [train[0]], group)


def test_tuning_does_not_see_test(monkeypatch):
    items = json.loads((FIXTURES / 'ticket_routing_eval.json').read_text())
    evaluator = HoldoutEvaluator('customer_id', [0.2, 0.5, 0.9])
    first = evaluator.evaluate(items)['json']['tuned']['threshold']
    train, test = group_split(items, 'customer_id')
    for row in test:
        row['positive'] = not row['positive']
    assert evaluator.evaluate(items)['json']['tuned']['threshold'] == first
    assert len(train) > 0
    assert [tool.card.name for tool in eval_tools()] == ['eval_check_leakage', 'eval_compare_splits']
