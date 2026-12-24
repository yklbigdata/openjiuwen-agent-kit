# 记忆安全读写插件

适用于 `openjiuwen>=0.1.20.post1` 的旧版 `SimpleMemoryIndex`：它用每 24 字符一槽的追踪键保存 ID，长 ID 在列表中丢失（社区 #4367）；并发写入追踪键存在读改写竞争（#4109）。包装器持久化原始 ID 映射，按 `(user_id, scope_id)` 在**单进程、同事件循环**串行化写操作。跨进程同时写入需要由部署方提供分布式锁；此实现不修复已被旧版索引写坏的追踪键。旧版 24 字符 ID 原样保留；任何哈希槽位冲突均拒绝写入。

三行接入（`raw` 为已初始化的 `SimpleMemoryIndex`）：

```python
from memory_safe import SafeMemoryIndexWrapper, memory_tools, safe_upsert_variables
safe = SafeMemoryIndexWrapper(raw)  # 可赋给已配置的 ltm.memory_index
await safe.add_memories(user_id, scope_id, memories)  # ID 保留原值
```

`memory_tools(safe)` 返回 `memory_audit_ids` 与 `memory_safe_roundtrip_check` 两个真实 `LocalFunction`；注册到 Agent 的 `ability_manager` 即可使用。`safe_upsert_variables(ltm, user_id, scope_id, variables)` 在 `update_variables` 前注册缺失项，并回读核验，避免未注册变量静默不写。包装器依赖底层 `get_by_id`、`list_memories` 等兼容 API 和可持久化 KV 的 `get/set/delete/delete_by_prefix`；必须复用同一 KV 实例以共享进程内锁。`safe-id-map/` 前缀需跟随原始数据备份和迁移。
