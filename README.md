# openJiuwen 通用智能体工具包

独立公开源码仓库，Apache-2.0；三项既有 Skill / SwarmSkill 和三项新 `agent-plugin` 均可跨项目复用。CI `verify` 在 Python 3.12 运行单测、卫生检查与六个独立 ZIP 的打包校验；平台实际审核结果以 Agentic Hub 为准。

## 两种接入方式

- **Git 源批量接入**：在 [Agentic Hub](https://agentichub.openjiuwen.com/) 「个人中心 → Git 源 → 从 Git 仓库批量接入」选本仓库、`main` 分支，技能根目录填 `skills`。保留原有三个资产及其 Skill / SwarmSkill 分类。
- **插件页签上传**：执行 `python scripts/pack_and_verify.py --output /tmp/agentichub_dist`，在插件页签分别上传 `plugins/` 下三个插件的独立 ZIP；现有工具输出护栏和兼容性预检也可作为插件独立上传。引用核验专家团 ZIP 在专家团页签上传。每个 ZIP 根目录含 `manifest.json`，清单位于 `SHA256SUMS`。

## 资产

| 目录 | 用途 |
|---|---|
| `skills/openjiuwen-citation-gate-team` | 两个专家角色核验引用和来源层级 |
| `skills/openjiuwen-tool-output-guard` | 在下一轮模型读取前脱敏工具结果 |
| `skills/openjiuwen-compat-preflight` | 离线检查运行时兼容性 |
| `plugins/openjiuwen-memory-safe-plugin` | 修复旧版记忆索引变长 ID 丢失（#4367）及单进程并发追踪键覆盖（#4109），并核验变量写入 |
| `plugins/openjiuwen-eval-holdout-plugin` | 分组切分，阻止留出集泄漏并诚实报告阈值调优；不导入 `rsi`（#4193 / #4366） |
| `plugins/openjiuwen-snapshot-paginator-plugin` | 一致快照分页、有限重试、失败关闭和 SSRF 边界 |

## 本地验证

```sh
python -m pip install '.[agents]' pytest
pytest -v tests
python scripts/pack_and_verify.py --output /tmp/agentichub_dist
cd /tmp/agentichub_dist && sha256sum -c SHA256SUMS
```

`.[agents]` 补装 `httpx` 和 `opentelemetry-exporter-otlp-proto-common`。当前上游 `openjiuwen.agent_evolving` 会间接导入后者；仅安装 `openjiuwen>=0.1.20.post1` 时评测插件无法导入。内存包装器的写锁仅对同进程同事件循环有效；分页插件的 DNS 校验不能替代连接层固定解析，见各插件 README。

按 Apache-2.0 发布，全文见 LICENSE。再分发保留许可证、适用署名并标注修改。
