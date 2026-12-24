# Copyright 2026 kailong Yang (yklbigdata)
# SPDX-License-Identifier: Apache-2.0
"""Safe wrapper around SimpleMemoryIndex and LongTermMemory variables.

Mitigates three real issues observed in openjiuwen 0.1.20.post1–0.1.23:
- #4367: SimpleMemoryIndex silently drops non-24-char IDs from list_memories.
- #4109: Concurrent add/delete coroutines overwrite tracking keys without a lock.
- Unregistered variables passed to LongTermMemory.update_variables are ignored.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from typing import Any

from openjiuwen.core.foundation.store.base_memory_index import MemoryDoc
from openjiuwen.core.foundation.tool import LocalFunction, ToolCard

SLOT_LENGTH = 24
_MAP_PREFIX = "SAFE_ID_MAP/"


def make_slot_id(original_id: str) -> str:
    """Return a deterministic 24-char slot ID for any non-empty memory ID."""
    if not original_id:
        raise ValueError("memory id must be non-empty")
    if len(original_id) == SLOT_LENGTH:
        return original_id
    return "s" + hashlib.sha256(original_id.encode("utf-8")).hexdigest()[: SLOT_LENGTH - 1]


def _decode_kv_text(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).decode("utf-8")
    return str(raw)


class SafeMemoryIndexWrapper:
    """Drop-in wrapper preserving arbitrary IDs and serializing tracking mutations."""

    def __init__(self, index: Any, kv_store: Any | None = None) -> None:
        self._index = index
        self._kv_store = kv_store if kv_store is not None else getattr(index, "_kv_store", None)
        if self._kv_store is None:
            raise ValueError("kv_store is required when index does not expose _kv_store")
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}

    def _lock_for(self, user_id: str, scope_id: str) -> asyncio.Lock:
        key = (user_id, scope_id)
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    @staticmethod
    def _map_key(user_id: str, scope_id: str) -> str:
        return f"{_MAP_PREFIX}{user_id}/{scope_id}"

    async def _load_map(self, user_id: str, scope_id: str) -> dict[str, str]:
        raw = _decode_kv_text(await self._kv_store.get(self._map_key(user_id, scope_id)))
        if not raw:
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}

    async def _save_map(self, user_id: str, scope_id: str, mapping: dict[str, str]) -> None:
        key = self._map_key(user_id, scope_id)
        if not mapping:
            if hasattr(self._kv_store, "delete"):
                await self._kv_store.delete(key)
            else:
                await self._kv_store.set(key, b"{}")
            return
        await self._kv_store.set(key, json.dumps(mapping, ensure_ascii=False).encode("utf-8"))

    @staticmethod
    def _restore_doc(doc: MemoryDoc, mapping: dict[str, str]) -> MemoryDoc:
        orig_id = mapping.get(doc.id, doc.id)
        if orig_id == doc.id:
            return doc
        return doc.model_copy(update={"id": orig_id}) if hasattr(doc, "model_copy") else replace(doc, id=orig_id)

    @staticmethod
    def _wrap_doc(doc: MemoryDoc, slot_id: str) -> MemoryDoc:
        if slot_id == doc.id:
            return doc
        return doc.model_copy(update={"id": slot_id}) if hasattr(doc, "model_copy") else replace(doc, id=slot_id)

    async def add_memories(self, user_id: str, scope_id: str, memories: list[MemoryDoc]) -> None:
        if not memories:
            return
        async with self._lock_for(user_id, scope_id):
            mapping = await self._load_map(user_id, scope_id)
            wrapped: list[MemoryDoc] = []
            for doc in memories:
                slot_id = make_slot_id(doc.id)
                existing = mapping.get(slot_id)
                if existing is not None and existing != doc.id:
                    raise ValueError(f"slot collision between {existing!r} and {doc.id!r}")
                if slot_id != doc.id:
                    mapping[slot_id] = doc.id
                wrapped.append(self._wrap_doc(doc, slot_id))
            await self._index.add_memories(user_id, scope_id, wrapped)
            await self._save_map(user_id, scope_id, mapping)

    async def update_memories(self, user_id: str, scope_id: str, memories: list[MemoryDoc]) -> None:
        if not memories:
            return
        async with self._lock_for(user_id, scope_id):
            mapping = await self._load_map(user_id, scope_id)
            wrapped: list[MemoryDoc] = []
            for doc in memories:
                slot_id = make_slot_id(doc.id)
                existing = mapping.get(slot_id)
                if existing is not None and existing != doc.id:
                    raise ValueError(f"slot collision between {existing!r} and {doc.id!r}")
                if slot_id != doc.id:
                    mapping[slot_id] = doc.id
                wrapped.append(self._wrap_doc(doc, slot_id))
            await self._index.update_memories(user_id, scope_id, wrapped)
            await self._save_map(user_id, scope_id, mapping)

    async def delete_memories(self, user_id: str, scope_id: str, ids: list[str]) -> None:
        if not ids:
            return
        async with self._lock_for(user_id, scope_id):
            mapping = await self._load_map(user_id, scope_id)
            slot_ids = [make_slot_id(mid) for mid in ids]
            await self._index.delete_memories(user_id, scope_id, slot_ids)
            changed = False
            for slot_id in slot_ids:
                if slot_id in mapping:
                    mapping.pop(slot_id, None)
                    changed = True
            if changed:
                await self._save_map(user_id, scope_id, mapping)

    async def get_by_id(self, user_id: str, scope_id: str, mem_id: str) -> MemoryDoc | None:
        slot_id = make_slot_id(mem_id)
        doc = await self._index.get_by_id(user_id, scope_id, slot_id)
        if doc is None:
            return None
        mapping = await self._load_map(user_id, scope_id)
        return self._restore_doc(doc, mapping)

    async def list_memories(
        self,
        user_id: str,
        scope_id: str,
        offset: int = 0,
        limit: int = 100,
        mem_types: list[str] | None = None,
    ) -> list[MemoryDoc]:
        docs = await self._index.list_memories(
            user_id, scope_id, offset=offset, limit=limit, mem_types=mem_types
        )
        mapping = await self._load_map(user_id, scope_id)
        return [self._restore_doc(doc, mapping) for doc in docs]

    async def search(
        self,
        user_id: str,
        scope_id: str,
        query: str,
        mem_types: list[str] | None = None,
        top_k: int = 10,
    ) -> list[tuple[MemoryDoc, float]]:
        hits = await self._index.search(user_id, scope_id, query, mem_types=mem_types, top_k=top_k)
        mapping = await self._load_map(user_id, scope_id)
        return [(self._restore_doc(doc, mapping), score) for doc, score in hits]


async def safe_upsert_variables(
    ltm: Any,
    user_id: str,
    scope_id: str,
    variables: dict[str, str],
) -> dict[str, str]:
    """Register missing variables if needed, update values, and verify readback."""
    if not variables:
        return {}
    normalized = {str(k): str(v) for k, v in variables.items()}
    before = await ltm.get_variables(user_id=user_id, scope_id=scope_id) or {}
    missing = [k for k in normalized if before.get(k) is None]

    if missing:
        vm = getattr(ltm, "variable_manager", None) or getattr(ltm, "_variable_manager", None)
        if vm is not None and hasattr(vm, "add_memories"):
            from openjiuwen.core.memory.manage.mem_model.memory_unit import VariableUnit

            units = [
                VariableUnit(variable_name=key, variable_mem=normalized[key])
                for key in missing
            ]
            await vm.add_memories(user_id=user_id, scope_id=scope_id, memories={"variable": units})

    await ltm.update_variables(normalized, user_id=user_id, scope_id=scope_id)
    after = await ltm.get_variables(user_id=user_id, scope_id=scope_id) or {}
    verified = {k: str(after.get(k, "")) for k in normalized}
    for k, expected in normalized.items():
        if verified[k] != expected:
            raise RuntimeError(f"variable {k!r} did not persist: expected={expected!r}, got={verified[k]!r}")
    return verified


def audit_memory_ids(ids: list[str]) -> dict[str, Any]:
    """Identify memory IDs at risk of silent drop in fixed-width 24-char tracking."""
    at_risk = [
        {"id": mid, "length": len(mid), "mapped_slot_id": make_slot_id(mid)}
        for mid in ids
        if mid and len(mid) != SLOT_LENGTH
    ]
    return {
        "total": len(ids),
        "safe_24_char_count": len(ids) - len(at_risk),
        "at_risk_count": len(at_risk),
        "at_risk": at_risk,
        "issue_ref": "#4367",
    }


def build_memory_safe_tools() -> list[LocalFunction]:
    """Expose diagnostic and slot-mapping checks as real openJiuwen LocalFunctions."""

    async def _audit_ids(ids: list[str]) -> dict[str, Any]:
        return audit_memory_ids(ids)

    async def _map_slot(original_id: str) -> dict[str, Any]:
        slot_id = make_slot_id(original_id)
        return {
            "original_id": original_id,
            "original_length": len(original_id),
            "slot_id": slot_id,
            "slot_length": len(slot_id),
            "needs_mapping": slot_id != original_id,
        }

    return [
        LocalFunction(
            card=ToolCard(
                name="memory_audit_ids",
                description="Audit memory IDs for non-24-char silent-drop risk in SimpleMemoryIndex (#4367).",
                stateless=True,
                input_params={
                    "type": "object",
                    "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
                    "required": ["ids"],
                },
            ),
            func=_audit_ids,
        ),
        LocalFunction(
            card=ToolCard(
                name="memory_map_slot_id",
                description="Deterministically map an arbitrary memory ID to a 24-char safe slot ID.",
                stateless=True,
                input_params={
                    "type": "object",
                    "properties": {"original_id": {"type": "string"}},
                    "required": ["original_id"],
                },
            ),
            func=_map_slot,
        ),
    ]
