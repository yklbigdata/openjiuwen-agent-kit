import importlib.metadata
import json
import subprocess
import sys

import pytest
import compat_preflight as cli


def invoke(*args, isolated=False):
    command = [sys.executable]
    if isolated:
        command.append("-S")
    return subprocess.run([*command, cli.__file__, *args], capture_output=True, text=True, timeout=330)


def test_live_json():
    result = invoke("--json")
    rows = json.loads(result.stdout)
    assert len(rows) == 8
    assert all(set(row) == {"name", "status", "evidence", "related_issue", "remediation"} for row in rows)
    assert all(row["status"] in ("ok", "warn", "fail") and row["evidence"] for row in rows)
    assert rows[1]["evidence"] == importlib.metadata.version("openjiuwen")
    assert all(issue in str(rows) for issue in ("#4193", "#4366", "#4382", "#4367", "#4368"))
    assert "34 字符" in rows[5]["evidence"]
    assert "tool_msg.content 同步=" in rows[6]["evidence"]
    assert "未注册变量写入=" in rows[7]["evidence"]
    assert result.returncode == int(any(row["status"] == "fail" for row in rows))


def test_live_markdown():
    result = invoke("--strict")
    assert result.stdout.startswith("# openJiuwen 兼容性诊断")
    assert importlib.metadata.version("openjiuwen") in result.stdout
    assert len(result.stdout.splitlines()) == 12
    assert result.returncode == int("| warn |" in result.stdout or "| fail |" in result.stdout)


def test_no_sdk():
    result = invoke("--json", isolated=True)
    assert result.returncode == 1
    assert json.loads(result.stdout)[1]["status"] == "fail"


@pytest.mark.parametrize("status,normal,strict", [("ok", 0, 0), ("warn", 0, 1), ("fail", 1, 1)])
def test_exit(status, normal, strict):
    assert cli.exit_code([dict(status=status)], False) == normal
    assert cli.exit_code([dict(status=status)], True) == strict


def test_timeout(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("probe", 60)
    monkeypatch.setattr(subprocess, "run", timeout)
    assert cli.isolate("rsi")[0] == "fail"


def test_relative_import_path(monkeypatch, tmp_path):
    module = tmp_path / "local" / "openjiuwen"
    module.mkdir(parents=True)
    (module / "__init__.py").touch()
    (module / "rsi.py").touch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", "local")
    assert cli.isolate("rsi")[0] == "ok"
