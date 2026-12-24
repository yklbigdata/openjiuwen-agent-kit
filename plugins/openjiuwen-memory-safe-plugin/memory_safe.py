"""为旧版 SimpleMemoryIndex 的定长追踪键提供持久化 ID 映射和进程内写锁。"""
import asyncio
import hashlib
from weakref import WeakKeyDictionary

from openjiuwen.core.foundation.store.base_memory_index import BaseMemoryIndex
from openjiuwen.core.foundation.tool import LocalFunction, ToolCard

_LOCKS = WeakKeyDictionary()


class SafeMemoryIndexWrapper(BaseMemoryIndex):
    """包装兼容 BaseMemoryIndex 的索引；共享 KV 的包装器在同一事件循环内共享锁。"""

    def __init__(self, index, kv_store=None):
        self.index = index
        self.kv_store = kv_store if kv_store is not None else index._kv_store
        self._locks = _LOCKS.setdefault(self.kv_store, {})

    def __getattr__(self, name):
        return getattr(self.index, name)

    def _lock(self, user_id, scope_id):
        return self._locks.setdefault((user_id, scope_id), asyncio.Lock())

    @staticmethod
    def _slot(user_id, scope_id, original):
        if not isinstance(original, str) or not original:
            raise ValueError("记忆 ID 必须为非空字符串")
        if len(original) == 24:
            return original
        raw = f"{len(user_id)}:{user_id}{len(scope_id)}:{scope_id}{original}".encode()
        return hashlib.sha256(raw).hexdigest()[:24]

    @staticmethod
    def _key(user_id, scope_id, slot):
        return f"safe-id-map/{user_id}/{scope_id}/{slot}"

    async def _lookup(self, user_id, scope_id, original):
        slot = self._slot(user_id, scope_id, original)
        raw = await self.kv_store.get(self._key(user_id, scope_id, slot))
        if raw is not None:
            stored = raw.decode() if isinstance(raw, bytes) else raw
            if stored != original:
                raise ValueError("记忆 ID 槽位冲突")
        elif len(original) != 24 and await self.index.get_by_id(user_id, scope_id, slot) is not None:
            raise ValueError("记忆 ID 与旧版条目槽位冲突")
        return slot, raw is not None

    async def _original(self, user_id, scope_id, doc):
        raw = await self.kv_store.get(self._key(user_id, scope_id, doc.id))
        return doc.model_copy(update={"id": raw.decode() if isinstance(raw, bytes) else raw}) if raw else doc

    def set_storage_codec(self, codec):
        return self.index.set_storage_codec(codec)

    async def _write(self, method, user_id, scope_id, memories):
        if not memories:
            return
        async with self._lock(user_id, scope_id):
            slots = [await self._lookup(user_id, scope_id, doc.id) for doc in memories]
            if len({slot for slot, _ in slots}) != len(slots):
                raise ValueError("批次内记忆 ID 重复")
            for doc, (slot, exists) in zip(memories, slots):
                if not exists and slot != doc.id:
                    await self.kv_store.set(self._key(user_id, scope_id, slot), doc.id.encode())
            converted = [doc.model_copy(update={"id": slot}) for doc, (slot, _) in zip(memories, slots)]
            await getattr(self.index, method)(user_id, scope_id, converted)

    async def add_memories(self, user_id, scope_id, memories):
        await self._write("add_memories", user_id, scope_id, memories)

    async def update_memories(self, user_id, scope_id, memories):
        await self._write("update_memories", user_id, scope_id, memories)

    async def delete_memories(self, user_id, scope_id, ids):
        if not ids:
            return
        async with self._lock(user_id, scope_id):
            slots = [await self._lookup(user_id, scope_id, original) for original in ids]
            await self.index.delete_memories(user_id, scope_id, [slot for slot, _ in slots])
            for slot, mapped in slots:
                if mapped:
                    await self.kv_store.delete(self._key(user_id, scope_id, slot))

    async def get_by_id(self, user_id, scope_id, mem_id):
        slot, _ = await self._lookup(user_id, scope_id, mem_id)
        doc = await self.index.get_by_id(user_id, scope_id, slot)
        return await self._original(user_id, scope_id, doc) if doc else None

    async def list_memories(self, user_id, scope_id, offset=0, limit=100, mem_types=None):
        docs = await self.index.list_memories(user_id, scope_id, offset, limit, mem_types)
        return [await self._original(user_id, scope_id, doc) for doc in docs]

    async def search(self, user_id, scope_id, query, mem_types=None, top_k=10):
        hits = await self.index.search(user_id, scope_id, query, mem_types, top_k)
        return [(await self._original(user_id, scope_id, doc), score) for doc, score in hits]

    async def _clear_maps(self, pairs):
        for user_id, scope_id in pairs:
            await self.kv_store.delete_by_prefix(f"safe-id-map/{user_id}/{scope_id}/")

    async def delete_by_user(self, user_id):
        pairs = [(u, s) for u, s in await self.index.list_user_scopes() if u == user_id]
        async with self._lock(user_id, "*"):
            await self.index.delete_by_user(user_id)
            await self._clear_maps(pairs)

    async def delete_by_scope(self, scope_id):
        pairs = [(u, s) for u, s in await self.index.list_user_scopes() if s == scope_id]
        await self.index.delete_by_scope(scope_id)
        await self._clear_maps(pairs)

    async def delete_by_user_and_scope(self, user_id, scope_id):
        async with self._lock(user_id, scope_id):
            await self.index.delete_by_user_and_scope(user_id, scope_id)
            await self._clear_maps([(user_id, scope_id)])

    async def list_user_scopes(self):
        return await self.index.list_user_scopes()

    async def cleanup_backup(self, backup_id):
        return await self.index.cleanup_backup(backup_id)


async def safe_upsert_variables(ltm, user_id, scope_id, variables):
    """经公开 get/update API 读取；缺项通过 VariableUnit 和管理器注册后再更新。"""
    from openjiuwen.core.memory.manage.mem_model.memory_unit import VariableUnit, MemoryType

    if not variables or any(not isinstance(k, str) or not k or not isinstance(v, str)
                            for k, v in variables.items()):
        raise ValueError("variables 必须包含非空名称与字符串值")
    before = await ltm.get_variables(names=list(variables), user_id=user_id, scope_id=scope_id)
    missing = [VariableUnit(variable_name=k, variable_mem=variables[k]) for k in variables
               if before.get(k) is None]
    if missing:
        if ltm.variable_manager is None:
            raise RuntimeError("请先初始化 LongTermMemory.variable_manager")
        await ltm.variable_manager.add_memories(user_id, scope_id, {MemoryType.VARIABLE.value: missing})
    await ltm.update_variables(variables, user_id=user_id, scope_id=scope_id)
    after = await ltm.get_variables(names=list(variables), user_id=user_id, scope_id=scope_id)
    if any(after.get(k) != value for k, value in variables.items()):
        raise RuntimeError("变量写入回读不一致")
    return after


def memory_tools(index):
    """创建绑定到指定包装索引的两个 openJiuwen LocalFunction 工具。"""
    def audit(ids: list[str]):
        return {"risk_ids": [item for item in ids if len(item) != 24], "count": len(ids)}

    async def roundtrip(user_id: str, scope_id: str, ids: list[str]):
        found = await asyncio.gather(*(index.get_by_id(user_id, scope_id, item) for item in ids))
        return {"ok": all(doc is not None and doc.id == item for doc, item in zip(found, ids)),
                "missing": [item for doc, item in zip(found, ids) if doc is None or doc.id != item]}

    tools = []
    for name, description, func, props in (
        ("memory_audit_ids", "检查非 24 字符记忆 ID", audit, {"ids": {"type": "array", "items": {"type": "string"}}}),
        ("memory_safe_roundtrip_check", "回读记忆并核验原始 ID", roundtrip,
         {"user_id": {"type": "string"}, "scope_id": {"type": "string"},
          "ids": {"type": "array", "items": {"type": "string"}}}),
    ):
        tools.append(LocalFunction(card=ToolCard(name=name, description=description, stateless=False,
                                                input_params={"type": "object", "properties": props,
                                                              "required": list(props)}), func=func))
    return tuple(tools)
