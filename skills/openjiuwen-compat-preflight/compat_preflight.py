"""仅使用标准库启动独立探测，SDK 导入和运行日志留在子进程。"""
import argparse
import asyncio
import importlib.metadata
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import tempfile


async def rsi():
    import openjiuwen.rsi
    return "ok", "import openjiuwen.rsi 成功"


async def telemetry():
    from opentelemetry.sdk._logs import export
    exists = hasattr(export, "LogExportResult")
    return ("ok" if exists else "warn"), f"LogExportResult={exists}"


async def memory():
    from unittest.mock import AsyncMock
    from openjiuwen.core.foundation.store.kv.in_memory_kv_store import InMemoryKVStore
    from openjiuwen.core.foundation.store.index.simple_memory_index import SimpleMemoryIndex, MemoryDoc

    counts = {}
    for size in (24, 34):
        vector = AsyncMock()
        vector.collection_exists.return_value = True
        model = AsyncMock()
        model.embed_documents.return_value = [[1.0, 0.0]]
        index = SimpleMemoryIndex(InMemoryKVStore(), vector, model)
        doc = MemoryDoc(id="a" * size, text="测试", type="fact")
        await index.add_memories("test", "scope", [doc])
        docs = await index.list_memories("test", "scope")
        counts[size] = len(docs)
        if docs and docs[0].id != doc.id:
            return "fail", f"{size} 字符 ID 回读不一致"
    status = "fail" if counts[24] != 1 else "warn" if counts[34] != 1 else "ok"
    return status, f"分别写入 1 条，24 字符返回 {counts[24]} 条，34 字符返回 {counts[34]} 条"


async def variables():
    from openjiuwen.core.foundation.store.kv.in_memory_kv_store import InMemoryKVStore
    from openjiuwen.core.memory.long_term_memory import LongTermMemory
    from openjiuwen.core.memory.manage.index.variable_manager import VariableManager

    store = InMemoryKVStore()
    manager = VariableManager(store, b"")
    receiver = manager
    if not hasattr(manager, "update_variables"):
        receiver = LongTermMemory()
        receiver.kv_store = store
        receiver.variable_manager = manager
    await receiver.update_variables(variables={"probe": "value"}, user_id="test", scope_id="scope")
    value = await manager.query_variable("test", "scope", "probe")
    saved = value.get("probe") == "value"
    return ("ok" if saved else "warn"), f"{type(receiver).__name__}.update_variables 未注册变量写入={saved}"


async def rewrite():
    from openjiuwen.core.foundation.llm.schema.message import AssistantMessage
    from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
    from openjiuwen.core.foundation.tool import LocalFunction, ToolCard
    from openjiuwen.core.single_agent import ReActAgentConfig
    from openjiuwen.core.single_agent.agents.react_agent import ReActAgent
    from openjiuwen.core.single_agent.rail.base import AgentRail, ToolCallInputs
    from openjiuwen.core.single_agent.schema.agent_card import AgentCard

    class Change(AgentRail):
        triggered = False

        async def after_tool_call(self, ctx):
            self.triggered = True
            ctx.inputs.tool_result = "after_probe"

    class Observe:
        content = None
        called = False

        async def invoke(self, messages, **kwargs):
            if self.called:
                last = messages[-1]
                self.content = last["content"] if isinstance(last, dict) else last.content
                return AssistantMessage(content="完成", finish_reason="stop")
            self.called = True
            call = ToolCall(id="one", type="function", name="probe", arguments="{}")
            return AssistantMessage(content="", tool_calls=[call], finish_reason="tool_calls")

    helper = hasattr(ToolCallInputs, "rewrite_tool_result")
    agent = ReActAgent(card=AgentCard(id="probe", name="probe", description="本地探测"))
    agent.configure(ReActAgentConfig(model_name="offline", max_iterations=3))
    tool = LocalFunction(card=ToolCard(name="probe", description="测试", stateless=False,
                                      input_params={"type": "object", "properties": {}}),
                         func=lambda: "before_probe")
    agent.ability_manager.add_ability(tool.card, tool)
    model = Observe()
    agent.set_llm(model)
    rail = Change()
    await agent.register_rail(rail)
    await agent.invoke({"query": "测试", "conversation_id": "probe"})
    evidence = f"rewrite_tool_result={helper}"
    if not rail.triggered or model.content not in ("before_probe", "after_probe"):
        return "fail", evidence + "，未观察到预期的第二轮工具消息"
    synced = model.content == "after_probe"
    return ("ok" if synced and helper else "warn"), evidence + f"，tool_msg.content 同步={synced}"


PROBES = {
    "rsi": (rsi, "#4193 / #4366", "检查 RSI 可选依赖和 opentelemetry.exporter 安装情况"),
    "日志导出": (telemetry, "#4382", "按使用方依赖约束选择仍提供该符号的 SDK，或升级使用方"),
    "SimpleMemoryIndex": (memory, "#4367", "旧索引使用经回读验证的固定长度 ID"),
    "工具结果": (rewrite, "#4368", "在 after_tool_call 同时改写结果与工具消息"),
    "变量": (variables, "", "先注册变量，再更新并回读"),
}


def worker(name):
    try:
        return asyncio.run(PROBES[name][0]())
    except Exception as error:
        evidence = type(error).__name__
        if isinstance(error, ImportError):
            evidence += " " + str(error.name)
        if "opentelemetry.exporter" in str(error):
            evidence += " 缺少 opentelemetry.exporter"
        return "fail", evidence


def isolate(name):
    try:
        command = [sys.executable]
        if sys.flags.no_site:
            command.append("-S")
        command.extend([str(Path(__file__).resolve()), "--probe", name])
        env = os.environ.copy()
        if env.get("PYTHONPATH"):
            paths = env["PYTHONPATH"].split(os.pathsep)
            env["PYTHONPATH"] = os.pathsep.join(os.path.abspath(p) for p in paths)
        with tempfile.TemporaryDirectory() as directory:
            child = subprocess.run(command, cwd=directory, env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, timeout=60, check=True)
        line = next(x for x in reversed(child.stdout.splitlines()) if x.startswith(b"RESULT="))
        status, evidence = json.loads(line[7:])
        if status not in ("ok", "warn", "fail") or not isinstance(evidence, str):
            raise ValueError()
        return status, evidence
    except Exception as error:
        return "fail", "子进程异常 " + type(error).__name__


def diagnose():
    checks = []

    def add(name, status, evidence, issue="", fix=""):
        checks.append(dict(name=name, status=status, evidence=evidence,
                           related_issue=issue, remediation=fix if status != "ok" else ""))

    add("Python", "ok" if sys.version_info >= (3, 11) else "warn", platform.python_version(),
        fix="建议使用 Python 3.11 或更高版本")
    for package in ("openjiuwen", "opentelemetry-sdk"):
        try:
            add(package, "ok", importlib.metadata.version(package))
        except Exception as error:
            add(package, "fail" if package == "openjiuwen" else "warn", type(error).__name__,
                fix="检查当前解释器及依赖安装")
    for name, (_, issue, fix) in PROBES.items():
        add(name, *isolate(name), issue, fix)
    return checks


def markdown(checks):
    lines = ["# openJiuwen 兼容性诊断", "", "| 检查 | 状态 | 证据 | 关联问题 | 建议 |",
             "|---|---|---|---|---|"]
    for check in checks:
        lines.append("| " + " | ".join(check.values()) + " |")
    return "\n".join(lines)


def exit_code(checks, strict):
    return int(any(c["status"] == "fail" or (strict and c["status"] == "warn") for c in checks))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", choices=PROBES, help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true", help="输出 JSON 数组")
    parser.add_argument("--strict", action="store_true", help="警告也返回 1")
    args = parser.parse_args()
    if args.probe:
        print("RESULT=" + json.dumps(worker(args.probe)))
    else:
        report = diagnose()
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else markdown(report))
        sys.exit(exit_code(report, args.strict))
