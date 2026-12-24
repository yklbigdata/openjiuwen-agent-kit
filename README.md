# openjiuwen-agent-kit

面向任意 `openJiuwen` 项目的独立开源通用生态套件（Apache-2.0，零特定业务耦合），同时支持 **Agentic Hub Git 源批量导入（`skills/`）** 与 **插件/专家团独立 ZIP 上传（`plugins/`、`skills/`）**。

## 资产总览（3 个 Skill/专家团 + 3 个通用 `agent-plugin` 插件）

### Skills / SwarmSkill（`skills/`，支持 Git 源批量接入）

| 资产 | 类型 | 解决的通用问题 |
|---|---|---|
| `openjiuwen-citation-gate-team` | SwarmSkill / 专家团（`agent_group`） | 纯 `openjiuwen` 双 `ReActAgent` 逐句共识门禁，内置软件发布说明、学术文献综述、企业知识库问答 3 领域夹具 |
| `openjiuwen-tool-output-guard` | Skill / `AgentRail`（`plugin`） | 零 `harness` 依赖挂普通 `ReActAgent`：嵌套敏感键递归剥离、正则脱敏、`tool_result` + `tool_msg.content` 双写同步（防 `#4368`）、不可信边界标签与字节上限审计 |
| `openjiuwen-compat-preflight` | Skill + 零依赖诊断 CLI | 一键探测 `#4193`/`#4366`、`#4382`（`LogExportResult`）、`#4367`、`#4368` 及 `LongTermMemory.update_variables` 兼容性 |

### Plugins（`plugins/`，严格对齐 `agent-plugin` 规范，`package_type: "plugin"`）

| 插件 | 解决的真实社区问题 |
|---|---|
| `openjiuwen-memory-safe-plugin` | 确定性 24 字符槽位映射解决 `SimpleMemoryIndex` 变长 ID 静默丢弃（`#4367`），按 `(user, scope)` 加锁避免并发覆盖（`#4109`），并提供 `safe_upsert_variables` 自动补注册缺失变量 |
| `openjiuwen-eval-holdout-plugin` | 按组防泄漏切分 + 直接调用 `openjiuwen.agent_evolving.MetricEvaluator`（避开 `#4366` RSI 缺包），内置客服工单与企业文档 2 个通用夹具 |
| `openjiuwen-snapshot-paginator-plugin` | 跨页快照一致（`build_id` / `If-Match` + `ETag`）、`409` 自动重启、`429 Retry-After` 退避、`503` fail-closed，以及 SSRF / 跨域重定向 / 响应与条目上限防护 |

## 接入 Agentic Hub

1. **Git 源批量接入 Skills**：在 [Agentic Hub](https://agentichub.openjiuwen.com/) →「个人中心 → Git 源 → 从 Git 仓库批量接入」填入：
   - 仓库 URL（https）：`https://github.com/yklbigdata/openjiuwen-agent-kit.git`
   - 分支或 tag：`main`
   - 技能根目录：`skills`
2. **上传 `agent-plugin` / 专家团 ZIP**：运行 `python scripts/pack_and_verify.py --output ../kit-dist`，在「+ 发布 → 插件 / 专家团」上传对应 ZIP（根目录含裸包 `manifest.json`，排除 `SKILL.md` 以免类型冲突）。

## 本地验证

```sh
python -m pip install '.[agents]' pytest
python -m pytest tests -v
python scripts/pack_and_verify.py --output ../kit-dist
python skills/openjiuwen-compat-preflight/compat_preflight.py --json
```

按 Apache-2.0 发布，全文见 [LICENSE](LICENSE)（`Copyright 2026 kailong Yang (yklbigdata)`）。
