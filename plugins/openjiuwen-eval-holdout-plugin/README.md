# 分组留出评测插件

`group_split` 按实体、文档或会话 ID 切分；`assert_no_group_leakage` 拒绝重叠。`HoldoutEvaluator` 对 `confidence` / `positive` 二元数据只在训练集选阈值，再用 `openjiuwen.agent_evolving.evaluator.evaluator.MetricEvaluator`、`Case`、`Metric` 计算训练与留出准确率，输出 JSON 对象和 Markdown 表格；留出集不参与选阈值。`eval_tools()` 返回 `eval_check_leakage` 与 `eval_compare_splits` 两个 `LocalFunction`。`fixtures/` 提供两个无业务关联的离线示例。

```python
from eval_holdout import HoldoutEvaluator
report = HoldoutEvaluator('document_id', [0.3, 0.5, 0.7]).evaluate(rows)
print(report['markdown'])
```

不导入 `openjiuwen.rsi`（社区 #4193、#4366）。但当前版本 `openjiuwen.agent_evolving` 自身导入链仍会加载 `opentelemetry.exporter`，单装 `openjiuwen>=0.1.20.post1` 不够；需额外安装 `opentelemetry-exporter-otlp-proto-common`（或安装仓库 `.[agents]`）。这属于上游打包依赖缺口，不应宣称零附加依赖开箱可用。评估只覆盖输入样本的准确率，不代表线上生产效果；分组键需由调用方提供真实实体标识。
