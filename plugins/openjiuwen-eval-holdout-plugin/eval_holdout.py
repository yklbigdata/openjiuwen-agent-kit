"""按组隔离训练和留出集，使用 openJiuwen MetricEvaluator 评估二元阈值。"""
import json
import random
from collections import defaultdict

from openjiuwen.agent_evolving.dataset.case import Case
from openjiuwen.agent_evolving.evaluator.evaluator import MetricEvaluator
from openjiuwen.agent_evolving.evaluator.metrics.base import Metric
from openjiuwen.core.foundation.tool import LocalFunction, ToolCard


def assert_no_group_leakage(train, test, group_key):
    left = {item[group_key] for item in train}
    right = {item[group_key] for item in test}
    if left & right:
        raise AssertionError(f"留出集存在分组泄漏: {sorted(left & right, key=str)}")


def group_split(items, group_key, train_ratio=0.65, seed=42):
    if not 0 < train_ratio < 1:
        raise ValueError("train_ratio 必须在 0 与 1 之间")
    groups = defaultdict(list)
    for item in items:
        groups[item[group_key]].append(item)
    if len(groups) < 2:
        raise ValueError("至少需要两个不同分组")
    keys = sorted(groups, key=str)
    random.Random(seed).shuffle(keys)
    boundary = max(1, min(len(keys) - 1, round(len(keys) * train_ratio)))
    train = [item for key in keys[:boundary] for item in groups[key]]
    test = [item for key in keys[boundary:] for item in groups[key]]
    assert_no_group_leakage(train, test, group_key)
    return train, test


class Accuracy(Metric):
    @property
    def name(self):
        return "accuracy"

    def compute(self, prediction, label, **kwargs):
        return float(prediction['positive'] == label['positive'])


class HoldoutEvaluator:
    """传入数据集和候选阈值；训练集选阈值，留出集只用于最终比较。"""

    def __init__(self, group_key, thresholds, baseline_threshold=0.5, train_ratio=0.65, seed=42):
        if not thresholds or any(not 0 <= value <= 1 for value in [*thresholds, baseline_threshold]):
            raise ValueError("阈值必须为 [0, 1] 的非空列表")
        self.group_key = group_key
        self.thresholds = list(thresholds)
        self.baseline_threshold = baseline_threshold
        self.train_ratio = train_ratio
        self.seed = seed
        self.evaluator = MetricEvaluator(Accuracy())

    def _score(self, rows, threshold):
        cases = [Case(case_id=str(n), inputs={'confidence': row['confidence']},
                      label={'positive': row['positive']}) for n, row in enumerate(rows)]
        predicts = [{'positive': row['confidence'] >= threshold} for row in rows]
        return sum(item.score for item in self.evaluator.batch_evaluate(cases, predicts)) / len(rows)

    def evaluate(self, items):
        train, test = group_split(items, self.group_key, self.train_ratio, self.seed)
        assert_no_group_leakage(train, test, self.group_key)
        train_scores = {threshold: self._score(train, threshold) for threshold in self.thresholds}
        tuned = max(self.thresholds, key=lambda threshold: (train_scores[threshold], -threshold))
        report = {
            'group_key': self.group_key, 'train_count': len(train), 'test_count': len(test),
            'train_groups': len({row[self.group_key] for row in train}),
            'test_groups': len({row[self.group_key] for row in test}),
            'baseline': {'threshold': self.baseline_threshold, 'train_score': self._score(train, self.baseline_threshold),
                         'test_score': self._score(test, self.baseline_threshold)},
            'tuned': {'threshold': tuned, 'train_score': train_scores[tuned], 'test_score': self._score(test, tuned)},
        }
        markdown = ('| 方法 | 阈值 | 训练准确率 | 留出准确率 |\n|---|---:|---:|---:|\n' +
                    ''.join(f'| {name} | {entry["threshold"]:.2f} | {entry["train_score"]:.3f} | '
                            f'{entry["test_score"]:.3f} |\n' for name, entry in
                            (('baseline', report['baseline']), ('tuned', report['tuned']))))
        return {'json': report, 'markdown': markdown}

    def to_json(self, items):
        return json.dumps(self.evaluate(items)['json'], ensure_ascii=False, indent=2)


def eval_tools():
    def check(train: list[dict], test: list[dict], group_key: str):
        assert_no_group_leakage(train, test, group_key)
        return {'no_leakage': True}

    def compare(items: list[dict], group_key: str, thresholds: list[float], baseline_threshold: float = 0.5):
        return HoldoutEvaluator(group_key, thresholds, baseline_threshold).evaluate(items)

    return tuple(LocalFunction(card=ToolCard(name=name, description=description, stateless=False,
                          input_params={'type': 'object', 'properties': properties, 'required': required}), func=func)
                 for name, description, func, properties, required in (
                     ('eval_check_leakage', '检查训练与测试的实体分组是否重叠', check,
                      {'train': {'type': 'array'}, 'test': {'type': 'array'}, 'group_key': {'type': 'string'}},
                      ['train', 'test', 'group_key']),
                     ('eval_compare_splits', '对比训练调优与留出集准确率', compare,
                      {'items': {'type': 'array'}, 'group_key': {'type': 'string'},
                       'thresholds': {'type': 'array', 'items': {'type': 'number'}},
                       'baseline_threshold': {'type': 'number'}}, ['items', 'group_key', 'thresholds'])))
