import asyncio
import json
from pathlib import Path

import pytest
import citation_gate as gate


@pytest.mark.parametrize("domain", ["software_release_notes", "academic_lit_review", "enterprise_kb_qa"])
def test_domains(domain, monkeypatch):
    registered = []
    register = gate.ReActAgent.register_rail

    async def observe(agent, rail):
        await register(agent, rail)
        registered.append((agent.card.name, rail))

    monkeypatch.setattr(gate.ReActAgent, "register_rail", observe)
    path = Path(gate.__file__).parent / "fixtures" / (domain + ".json")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["evidence_items"][0]["private"] = data["candidates"][0]["note"] = "不可输出"
    results = asyncio.run(gate.evaluate(**data))
    assert [name for name, rail in registered if isinstance(rail, gate.AgentRail) and rail.allowed] == [
        "citation-verifier", "novelty-tier-critic"]
    assert [r["accepted"] for r in results] == [True, True] + [False] * 6
    assert results[0]["source_url"] == data["evidence_items"][0]["url"]
    assert "不可输出" not in str(results)
    for r in results:
        assert r["accepted"] == (r["verifier"] == r["critic"] == "accept" and r["rail_ok"])
        assert bool(r["reasons"]) != r["accepted"]
    assert results[3]["verifier"] == "reject"
    assert all(r["critic"] == "reject" and r["rail_ok"] for r in results[4:])


def test_custom_and_closed(monkeypatch):
    evidence = dict(id="x", url="http://example.org", text="Alpha 12", tier="memo")
    candidate = dict(text="Alpha 12", evidence_id="x", source_url=evidence["url"])
    rows = [candidate] + [dict(candidate, text=word + " Alpha 12") for word in
                          ("peer-reviewed", "primary", "authoritative", "new release", "新增")]
    results = asyncio.run(gate.evaluate([evidence], rows, {"memo": 1, "paper": 2}, ["Alpha 12"]))
    assert [r["accepted"] for r in results] == [True] + [False] * 5
    assert not asyncio.run(gate.evaluate([evidence, evidence], [candidate], {"memo": 1}))[0]["accepted"]

    async def broken(*args):
        raise RuntimeError("不可输出")

    monkeypatch.setattr(gate, "review", broken)
    failed = asyncio.run(gate.evaluate([evidence], [candidate], {"memo": 1}))[0]
    assert not failed["accepted"] and "不可输出" not in str(failed)


@pytest.mark.parametrize("url", ["", " ", "file:///x", "http://", "https://[", "https://a b", "http://a:99999"])
def test_invalid_url(url):
    assert not gate.valid_url(url)


def test_invalid_row_does_not_block_batch():
    evidence = dict(id="x", url="https://example.org", text="公开", tier="blog")
    valid = dict(text="公开", evidence_id="x", source_url=evidence["url"])
    rows = [dict(valid, claimed_tier=[]), dict(valid, evidence_id={}), dict(valid, text=4), valid]
    results = asyncio.run(gate.evaluate([evidence], rows))
    assert [r["accepted"] for r in results] == [False, False, False, True]
