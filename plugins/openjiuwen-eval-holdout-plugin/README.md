# openjiuwen-eval-holdout-plugin

面向任意 `openJiuwen` 项目的防泄漏分组评测与阈值调优插件（Apache-2.0，零业务耦合）。

## 为什么需要本插件

- 随机切分样本容易让同一文档/工单/会话同时进入训练集与测试集，虚高指标。
- `openjiuwen==0.1.20.post1` 默认安装下导入 `openjiuwen.rsi` 会因缺少 `opentelemetry.exporter` 失败（`#4193` / `#4366`）。本插件直接调用 `openjiuwen.agent_evolving.evaluator.evaluator.MetricEvaluator`（注：干净 Linux 环境若 `openjiuwen==0.1.20.post1` 仍触发 `otlp_codec.py:14` 缺包，请补充安装 `openjiuwen[observability]` 与 `opentelemetry-exporter-otlp-proto-common`，并约束 `opentelemetry-sdk<1.46` 以避开 `#4382`）。

## 快速使用

```python
from eval_holdout import HoldoutEvaluator, group_split

train, test = group_split(items, group_key="group_id", train_ratio=0.65, seed=42)
report = HoldoutEvaluator(baseline_threshold=0.50).run(train, test, candidates=[0.4, 0.5, 0.6, 0.7])
print(HoldoutEvaluator.to_markdown(report))
```

## 通用领域夹具

- `fixtures/ticket_routing_eval.json`：客服工单自动分诊置信度阈值调优
- `fixtures/doc_retrieval_eval.json`：企业文档检索相关性阈值调优
