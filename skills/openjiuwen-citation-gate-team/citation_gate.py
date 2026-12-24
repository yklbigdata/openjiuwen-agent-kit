"""双角色离线引用审核。只向模型传递工具判定。"""
import argparse
import asyncio
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from openjiuwen.core.foundation.llm.schema.message import AssistantMessage
from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
from openjiuwen.core.foundation.tool import LocalFunction, ToolCard
from openjiuwen.core.single_agent import ReActAgentConfig
from openjiuwen.core.single_agent.agents.react_agent import ReActAgent
from openjiuwen.core.single_agent.rail.base import AgentRail
from openjiuwen.core.single_agent.schema.agent_card import AgentCard

DEFAULT = {"official_doc": 3, "blog": 2, "forum": 1, "release_blog": 2,
           "forum_post": 1, "peer_reviewed": 3, "preprint": 2, "commentary": 1,
           "policy_doc": 3, "internal_wiki": 2, "chat_note": 1}
NEW = re.compile(r"最新|新增|首次|突破|新发布|\b(?:breakthrough|new release|latest|first|new)\b", re.I)
TOP = re.compile(r"官方|一手|权威|同行评审|\b(?:peer[- ]reviewed|primary|authoritative|official)\b", re.I)


def present(value):
    return isinstance(value, str) and bool(value.strip())


def valid_url(url):
    if not present(url) or re.search(r'[\s\\\x00-\x1f<>"\x7f]|%(?![\da-fA-F]{2})', url):
        return False
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode()
        return (parts.scheme in ("http", "https") and parts.username is None
                and parts.port != 0 and bool(host)
                and (":" in host or all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                        for label in host.split("."))))
    except (ValueError, UnicodeError):
        return False


def verify_citation(candidate, evidence):
    if not present(candidate.get("text")):
        return "候选正文为空"
    if not evidence or not present(evidence.get("text")):
        return "证据缺失、重复或为空"
    if not valid_url(candidate.get("source_url")):
        return "来源链接无效"
    if candidate["source_url"] != evidence.get("url"):
        return "来源链接与证据编号不匹配"
    return ""


def features(text):
    tokens = re.findall(r"[a-z]+|[\u3400-\u9fff]|\d+(?:\.\d+)*", NEW.sub(" ", text.lower()))
    numbers = {word for word in tokens if word[0].isdigit()}
    return set(tokens) - numbers, numbers


def old_fact(text, prior):
    words, numbers = features(text)
    for fact in prior:
        known, digits = features(fact)
        if numbers == digits and known and len(words & known) >= 0.65 * len(known):
            return True
    return False


def inspect_source_tier(candidate, evidence, tiers, prior):
    tier = evidence.get("tier") if evidence else None
    actual = tiers.get(tier) if present(tier) else None
    if actual is None:
        return "证据层级未知"
    claim = candidate.get("claimed_tier", evidence["tier"])
    text = candidate.get("text")
    if not present(claim) or not present(text):
        return "声明层级或正文格式无效"
    if claim not in tiers or tiers[claim] > actual or (TOP.search(text) and actual < max(tiers.values())):
        return "来源层级未知或被夸大"
    if NEW.search(text) and old_fact(text, prior):
        return "已知事实被描述为新进展"
    return ""


class CitationGateRail(AgentRail):
    def __init__(self, rows):
        self.rows = rows
        self.allowed = []

    async def after_tool_call(self, ctx):
        self.allowed = [not verify_citation(c, e) for c, e in self.rows]


class RuleModel:
    """固定调用一次本角色工具，禁止自由生成票数或来源。"""
    def __init__(self, name):
        self.name = name
        self.called = False

    async def invoke(self, messages, **kwargs):
        if self.called:
            return AssistantMessage(content="完成", finish_reason="stop")
        self.called = True
        call = ToolCall(id=uuid4().hex, type="function", name=self.name, arguments="{}")
        return AssistantMessage(content="", tool_calls=[call], finish_reason="tool_calls")


async def review(role, name, check, rows):
    reasons = []

    def vote():
        reasons.extend(check(c, e) for c, e in rows)
        return {"votes": ["reject" if reason else "accept" for reason in reasons]}

    agent = ReActAgent(card=AgentCard(id=uuid4().hex, name=role, description=role))
    agent.configure(ReActAgentConfig(model_name="offline", max_iterations=3))
    tool = LocalFunction(card=ToolCard(name=name, description=role, stateless=False,
                                      input_params={"type": "object", "properties": {}}), func=vote)
    agent.ability_manager.add_ability(tool.card, tool)
    try:
        agent.set_llm(RuleModel(name))
        rail = CitationGateRail(rows)
        await agent.register_rail(rail)
        result = await agent.invoke({"query": role, "conversation_id": uuid4().hex})
    finally:
        agent.ability_manager.remove_ability(name)
    if result.get("output") != "完成" or len(reasons) != len(rows) or len(rail.allowed) != len(rows):
        raise RuntimeError("审核未完成")
    return reasons, rail.allowed


async def evaluate(evidence_items, candidates, source_tiers=None, prior_facts=None):
    tiers = DEFAULT if source_tiers is None else source_tiers
    prior = [] if prior_facts is None else prior_facts
    try:
        if not tiers or any(not present(k) or type(v) is not int for k, v in tiers.items()):
            raise ValueError("层级配置无效")
        if not isinstance(prior, list) or not all(map(present, prior)):
            raise ValueError("已知事实无效")
        index = {}
        for item in evidence_items:
            key = item.get("id") if isinstance(item, dict) else None
            if present(key):
                index[key] = item if key not in index else None
        rows = []
        for candidate in candidates:
            row = candidate if isinstance(candidate, dict) else {}
            key = row.get("evidence_id")
            rows.append((row, index.get(key) if present(key) else None))
        verified, first = await review("citation-verifier", "verify_citation", verify_citation, rows)
        critiques, second = await review("novelty-tier-critic", "inspect_source_tier",
                                          lambda c, e: inspect_source_tier(c, e, tiers, prior), rows)
    except Exception as error:
        return [{"accepted": False, "rail_ok": False, "verifier": "reject", "critic": "reject",
                 "reasons": ["审核失败 " + type(error).__name__]} for _ in candidates]
    results = []
    for (candidate, evidence), v, c, a, b in zip(rows, verified, critiques, first, second, strict=True):
        reasons = [reason for reason in (v, c) if reason]
        if not (a and b):
            reasons.append("引用完整性检查失败")
        result = {"accepted": not reasons, "rail_ok": a and b, "reasons": reasons,
                  "verifier": "reject" if v else "accept", "critic": "reject" if c else "accept"}
        if not reasons:
            result.update({k: candidate[k] for k in ("text", "evidence_id", "source_url")})
            result["tier"] = evidence["tier"]
        results.append(result)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    payload = json.loads(parser.parse_args().file.read_text(encoding="utf-8"))
    print(json.dumps(asyncio.run(evaluate(**payload)), ensure_ascii=False, indent=2))
