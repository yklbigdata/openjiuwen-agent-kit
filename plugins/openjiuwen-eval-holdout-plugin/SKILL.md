---
name: openjiuwen-eval-holdout-plugin
description: 基于 openjiuwen.agent_evolving.MetricEvaluator（绕开 #4366 openjiuwen.rsi 缺包陷阱），提供按组防泄漏切分、仅训练集阈值搜索与留出集基线/调优诚实对比报告。
---

# openJiuwen 防泄漏留出集评测插件

适用于所有需要校准分类/检索/门禁置信度阈值的 openJiuwen 项目（工单分诊、文档检索、意图路由、质量门禁等）：

1. 先用 `group_split(items, group_key)` 按实体/文档/会话组切分，绝不把同一组数据同时放入训练集和测试集。
2. 调参仅读取 `train`，最终结论只汇报留出集 `test` 上的 `baseline vs tuned`。
3. 直接调用 `openjiuwen.agent_evolving.evaluator.evaluator.MetricEvaluator`，避免默认安装下导入 `openjiuwen.rsi` 触发 `#4193` / `#4366`。
4. 可通过 `build_eval_holdout_tools()` 将 `eval_check_leakage` 与 `eval_compare_splits` 挂到任意 `ReActAgent`。
