# Copyright 2026 kailong Yang (yklbigdata)
# SPDX-License-Identifier: Apache-2.0
import asyncio
from datetime import datetime, timezone

import pytest
from openjiuwen.core.foundation.store.base_memory_index import MemoryDoc
from openjiuwen.core.foundation.store.index.simple_memory_index import SimpleMemoryIndex
from openjiuwen.core.memory.manage.mem_model.memory_unit import VariableUnit

from memory_safe import (
    SLOT_LENGTH,
    SafeMemoryIndexWrapper,
    audit_memory_ids,
    build_memory_safe_tools,
    make_slot_id,
    safe_upsert_variables,
)


class _KV:
    def __init__(self):
        self.data = {}

    async def set(self, k, v):
        self.data[str(k)] = v if isinstance(v, bytes) else str(v).encode("utf-8")

    async def get(self, k):
        return self.data.get(str(k))

    async def mget(self, keys):
        return [self.data.get(str(k)) for k in keys]

    async def delete(self, k):
        self.data.pop(str(k), None)

    async def get_by_prefix(self, prefix):
        return {k: v for k, v in self.data.items() if k.startswith(prefix)}


class _Vec:
    def __init__(self):
        self.docs = {}

    async def collection_exists(self, name, **kw):
        return name in self.docs

    async def create_collection(self, name, schema, **kw):
        self.docs.setdefault(name, [])

    async def add_docs(self, name, docs, **kw):
        self.docs.setdefault(name, []).extend(docs)

    async def delete_docs_by_ids(self, name, ids, **kw):
        if name in self.docs:
            id_set = set(ids)
            self.docs[name] = [d for d in self.docs[name] if d.get("id") not in id_set]

    async def list_collection_names(self):
        return list(self.docs)

    async def search(self, *a, **kw):
        return []


class _Emb:
    async def embed_documents(self, texts, **kw):
        return [[0.0, 0.0, 0.0, 0.0] for _ in texts]

    async def embed_query(self, text, **kw):
        return [0.0, 0.0, 0.0, 0.0]


class _FakeVM:
    def __init__(self, store):
        self.store = store

    async def add_memories(self, user_id, scope_id, memories, **kw):
        for unit in memories.get("variable", []):
            assert isinstance(unit, VariableUnit)
            self.store[(user_id, scope_id, unit.variable_name)] = unit.variable_mem


class _FakeLTM:
    def __init__(self):
        self.store = {}
        self.variable_manager = _FakeVM(self.store)

    async def get_variables(self, user_id, scope_id):
        return {k: v for (u, s, k), v in self.store.items() if u == user_id and s == scope_id}

    async def update_variables(self, variables, user_id="__default__", scope_id="__default__"):
        # Mirror upstream behavior: ignore unregistered keys.
        for k, v in variables.items():
            if (user_id, scope_id, k) in self.store:
                self.store[(user_id, scope_id, k)] = v


def test_raw_index_drops_long_id_while_wrapper_roundtrips_all_lengths():
    async def check():
        kv = _KV()
        raw = SimpleMemoryIndex(kv, _Vec(), _Emb())
        now = datetime.now(timezone.utc)
        long_id = "note-" + "x" * 29  # 34 chars
        uuid_id = "550e8400-e29b-41d4-a716-446655440000"  # 36 chars
        huge_id = "kb-record-" + "z" * 90  # 100 chars
        exact_id = "m" * 24

        # Baseline reproduction against bare SimpleMemoryIndex
        await raw.add_memories("bare", "s", [MemoryDoc(id=long_id, text="bare", type="episodic", timestamp=now)])
        assert await raw.list_memories("bare", "s") == []

        safe = SafeMemoryIndexWrapper(raw, kv)
        ids = [exact_id, long_id, uuid_id, huge_id]
        await safe.add_memories(
            "u1", "s1",
            [MemoryDoc(id=mid, text=f"text-{i}", type="episodic", timestamp=now) for i, mid in enumerate(ids)],
        )
        listed = await safe.list_memories("u1", "s1", limit=20)
        assert {d.id for d in listed} == set(ids)
        assert (await safe.get_by_id("u1", "s1", huge_id)).id == huge_id

        await safe.update_memories(
            "u1", "s1",
            [MemoryDoc(id=uuid_id, text="updated", type="episodic", timestamp=now)],
        )
        assert (await safe.get_by_id("u1", "s1", uuid_id)).text == "updated"

        await safe.delete_memories("u1", "s1", [long_id, huge_id])
        remaining = await safe.list_memories("u1", "s1", limit=20)
        assert {d.id for d in remaining} == {exact_id, uuid_id}

    asyncio.run(check())


def test_concurrent_writes_lose_zero_entries():
    async def check():
        kv = _KV()
        raw = SimpleMemoryIndex(kv, _Vec(), _Emb())
        safe = SafeMemoryIndexWrapper(raw, kv)
        now = datetime.now(timezone.utc)
        ids = [f"concurrent-doc-{i:03d}-payload" for i in range(20)]
        await asyncio.gather(*(
            safe.add_memories("cu", "cs", [MemoryDoc(id=mid, text=mid, type="episodic", timestamp=now)])
            for mid in ids
        ))
        listed = await safe.list_memories("cu", "cs", limit=50)
        assert {d.id for d in listed} == set(ids)

    asyncio.run(check())


def test_safe_upsert_variables_registers_updates_and_accepts_empty_string():
    async def check():
        ltm = _FakeLTM()
        assert await safe_upsert_variables(ltm, "u", "s", {"theme": "dark"}) == {"theme": "dark"}
        assert await safe_upsert_variables(ltm, "u", "s", {"theme": ""}) == {"theme": ""}
        assert await ltm.get_variables("u", "s") == {"theme": ""}

    asyncio.run(check())


def test_audit_and_tools():
    res = audit_memory_ids(["a" * 24, "short", "uuid-1234567890-abcdef123456"])
    assert res["total"] == 3
    assert res["safe_24_char_count"] == 1
    assert res["at_risk_count"] == 2
    assert len(make_slot_id("short")) == SLOT_LENGTH
    tools = build_memory_safe_tools()
    assert {t.card.name for t in tools} == {"memory_audit_ids", "memory_map_slot_id"}
    out = asyncio.run(tools[0].invoke({"ids": ["short"]}))
    assert out["at_risk_count"] == 1
