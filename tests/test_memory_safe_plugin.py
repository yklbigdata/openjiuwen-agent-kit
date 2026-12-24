import asyncio
from uuid import uuid4

from openjiuwen.core.foundation.store.base_memory_index import MemoryDoc
from openjiuwen.core.foundation.store.index.simple_memory_index import SimpleMemoryIndex
from openjiuwen.core.memory.manage.index.variable_manager import VariableManager
from openjiuwen.core.memory.long_term_memory import LongTermMemory
from memory_safe import SafeMemoryIndexWrapper, safe_upsert_variables, memory_tools


class KV:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        await asyncio.sleep(0)
        return self.data.get(key)

    async def set(self, key, value, **kwargs):
        await asyncio.sleep(0)
        self.data[key] = value

    async def exclusive_set(self, key, value, expiry=None):
        if key in self.data:
            return False
        self.data[key] = value
        return True

    async def delete(self, key):
        self.data.pop(key, None)

    async def mget(self, keys):
        return [self.data.get(k) for k in keys]

    async def get_by_prefix(self, prefix):
        return {k: v for k, v in self.data.items() if k.startswith(prefix)}

    async def delete_by_prefix(self, prefix):
        for k in list(self.data):
            if k.startswith(prefix):
                del self.data[k]

    async def batch_delete(self, keys):
        for key in keys:
            self.data.pop(key, None)


class Vector:
    def __init__(self):
        self.cols = {}

    async def collection_exists(self, name):
        return name in self.cols

    async def create_collection(self, name, schema):
        self.cols[name] = {}

    async def list_collection_names(self):
        return list(self.cols)

    async def add_docs(self, name, docs):
        for doc in docs:
            self.cols[name][doc['id']] = doc

    async def delete_docs_by_ids(self, name, ids):
        for id_ in ids:
            self.cols[name].pop(id_, None)

    async def delete_collection(self, name):
        self.cols.pop(name, None)


class Embedding:
    async def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]


def run(coro):
    return asyncio.run(coro)


def make_index():
    kv = KV()
    return SimpleMemoryIndex(kv, Vector(), Embedding()), kv


def test_raw_index_loses_34_character_id():
    async def check():
        raw, _ = make_index()
        await raw.add_memories('u', 's', [MemoryDoc(id='x' * 34, text='content', type='note')])
        assert await raw.get_by_id('u', 's', 'x' * 34) is not None
        assert not await raw.list_memories('u', 's')
    run(check())


def test_all_id_lengths_and_legacy_update_delete():
    async def check():
        raw, kv = make_index()
        old = 'l' * 24
        await raw.add_memories('u', 's', [MemoryDoc(id=old, text='legacy', type='note')])
        safe = SafeMemoryIndexWrapper(raw, kv)
        ids = ['a' * 34, 'b' * 64, 'c' * 100]
        await safe.add_memories('u', 's', [MemoryDoc(id=i, text=i, type='note') for i in ids])
        restored = SafeMemoryIndexWrapper(raw, kv)
        assert {doc.id for doc in await restored.list_memories('u', 's')} == set(ids + [old])
        for id_ in ids + [old]:
            assert (await restored.get_by_id('u', 's', id_)).id == id_
            await restored.update_memories('u', 's', [MemoryDoc(id=id_, text='updated', type='note')])
            assert (await restored.get_by_id('u', 's', id_)).text == 'updated'
            assert id_ in {doc.id for doc in await restored.list_memories('u', 's')}
            await restored.delete_memories('u', 's', [id_])
            assert await restored.get_by_id('u', 's', id_) is None
        assert await restored.list_memories('u', 's') == []
    run(check())


def test_twenty_concurrent_writes():
    async def check():
        raw, kv = make_index()
        safe = SafeMemoryIndexWrapper(raw, kv)
        ids = [str(i).zfill(34) for i in range(20)]
        await asyncio.gather(*(safe.add_memories('u', 's', [MemoryDoc(id=i, text=i, type='note')]) for i in ids))
        assert {doc.id for doc in await safe.list_memories('u', 's')} == set(ids)
        audit, roundtrip = memory_tools(safe)
        assert audit.card.name == 'memory_audit_ids'
        assert roundtrip.card.name == 'memory_safe_roundtrip_check'
        assert (await roundtrip.invoke({'user_id': 'u', 'scope_id': 's', 'ids': ids}))['ok']
    run(check())


def test_variables_registered_before_update():
    async def check():
        kv = KV()
        ltm = LongTermMemory()
        ltm.kv_store = kv
        ltm.variable_manager = VariableManager(kv, b'0' * 32)
        class Search:
            async def get_user_variable(self, user_id, scope_id, name):
                return (await ltm.variable_manager.query_variable(user_id, scope_id, name))[name]
        ltm.search_manager = Search()
        assert await safe_upsert_variables(ltm, 'u', 's', {'theme': 'blue'}) == {'theme': 'blue'}
        assert await safe_upsert_variables(ltm, 'u', 's', {'theme': 'green'}) == {'theme': 'green'}
        assert await safe_upsert_variables(ltm, 'u', 's', {'theme': ''}) == {'theme': ''}
    run(check())
