# openjiuwen-memory-safe-plugin

面向任意 `openJiuwen` 项目的记忆索引与变量写入安全插件（Apache-2.0，零业务耦合）。

## 解决的真实社区问题

- **#4367**：`SimpleMemoryIndex` 以固定 24 字符切分追踪键，非 24 字符 ID（如 UUID 或带前缀 ID）写入 KV 后会在 `list_memories` / `get_user_mem_by_page` 中静默消失。
- **#4109**：并发 `add_memories` / `delete_memories` 无锁读写追踪键导致已写入记忆丢失。
- **变量静默无操作**：`LongTermMemory.update_variables` 对尚未注册的新变量不会写入。

## 快速接入

```python
from memory_safe import SafeMemoryIndexWrapper, safe_upsert_variables

safe_index = SafeMemoryIndexWrapper(raw_index, kv_store)
await safe_index.add_memories("user-1", "scope-1", docs)   # 支持任意长度 ID 与并发调用
listed = await safe_index.list_memories("user-1", "scope-1")

await safe_upsert_variables(ltm, "user-1", "scope-1", {"theme": "light"})
```

## 内置 `LocalFunction` 工具

- `memory_audit_ids`：检查一组记忆 ID 中是否存在长度不等于 24 字符的高风险 ID。
- `memory_safe_roundtrip_check`：在独立内存命名空间下校验某组 ID 经包装器写入、列举、删除的往返一致性。
