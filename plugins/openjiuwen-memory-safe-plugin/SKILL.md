---
name: openjiuwen-memory-safe-plugin
description: 包裹 SimpleMemoryIndex 与 LongTermMemory 变量写入：通过确定性 24 字符槽位映射解决变长 ID 静默丢弃（#4367），通过按 (user, scope) 锁避免并发追踪键覆盖（#4109），并在 update_variables 前自动补注册缺失变量。
---

# openJiuwen 记忆安全插件

当项目使用 `SimpleMemoryIndex` 或 `LongTermMemory.update_variables`（尤其 `openjiuwen 0.1.20.post1–0.1.23`）时，优先接入本插件提供的包装器与工具函数：

1. 使用 `SafeMemoryIndexWrapper(index, kv_store)` 包裹原有 `SimpleMemoryIndex`，确保任意长度 ID（UUID、前缀键、超长键）都能完整写入、列举、检索、更新与删除。
2. 并发执行 `add_memories` / `delete_memories` / `update_memories` 时由按 `(user_id, scope_id)` 粒度的 `asyncio.Lock` 串行化，防止追踪键覆盖丢失。
3. 使用 `safe_upsert_variables(ltm, user_id, scope_id, variables)` 替代裸调 `update_variables`，自动补注册缺失变量并回读核验（支持空字符串值）。
4. 使用 `build_memory_safe_tools(...)` 将 `memory_audit_ids` 与 `memory_safe_roundtrip_check` 两个 `LocalFunction` 工具挂到任意 `ReActAgent`。
