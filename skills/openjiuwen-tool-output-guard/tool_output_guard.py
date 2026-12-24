"""在工具调用结束时同步清理结果和模型消息。"""
import html
import json
import re
from fnmatch import fnmatchcase

from openjiuwen.core.single_agent.rail.base import AgentRail

DENY = ("password", "passwd", "*_password", "authorization", "cookie", "set-cookie",
        "api_key", "apikey", "api-key", "*_key", "secret", "*_secret", "token", "*_token",
        "content_text", "*_content_text", "private", "private_*", "accessToken", "clientSecret")
PATTERNS = (r"(?i)bearer\s+[^\s,;\"']+", r"(?<![a-zA-Z0-9_])sk-[\w-]+", r"AKIA[A-Z0-9]{16}",
            r"""(?i)(?:api[_-]?key|password|token|secret)["']?\s*[:=]\s*["']?[^\s,;"']+""")


class ToolOutputGuardRail(AgentRail):
    def __init__(self, deny_keys=(), patterns=(), wrap_untrusted=False, max_output_bytes=None):
        self.keys = tuple(k.casefold() for k in (*DENY, *deny_keys))
        self.rules = [re.compile(p) for p in (*PATTERNS, *patterns)]
        self.wrap = wrap_untrusted
        if max_output_bytes is not None and (type(max_output_bytes) is not int or max_output_bytes < 11):
            raise ValueError("至少需要 11 字节容纳截断标记")
        self.limit = max_output_bytes
        self.audit_log = []

    def _mask(self, text, audit):
        for i, rule in enumerate(self.rules):
            text, count = rule.subn("[REDACTED]", text)
            if count:
                audit["rules"].append(i)
        return text

    def _clean(self, value, audit):
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                name = str(key)
                if any(fnmatchcase(name.casefold(), pattern) for pattern in self.keys):
                    audit["keys"].append(self._mask(name, audit))
                else:
                    out[self._mask(name, audit)] = self._clean(item, audit)
            return out
        if isinstance(value, (tuple, list)):
            return [self._clean(item, audit) for item in value]
        if isinstance(value, str):
            if value.lstrip().startswith(("{", "[")):
                try:
                    decoded = json.loads(value)
                except ValueError:
                    # 残缺对象可能仍含私密字段。普通方括号日志和链接按文本处理。
                    if "{" in value or re.match(r'^\s*\[\s*["\[]', value):
                        return "[REDACTED]"
                    return self._mask(value, audit)
                return json.dumps(self._clean(decoded, audit), ensure_ascii=False)
            return self._mask(value, audit)
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return "[REDACTED]"

    def _render(self, text, name, audit):
        prefix = suffix = ""
        if self.wrap:
            prefix = f'<untrusted_tool_output tool="{html.escape(name)}">'
            suffix = "</untrusted_tool_output>"
            text = html.escape(text, quote=False)
        raw = text.encode()
        budget = self.limit
        if budget:
            budget -= len((prefix + suffix).encode())
            if len(raw) > budget:
                marker = "[TRUNCATED]"
                if budget < len(marker):
                    audit["truncated_bytes"] = len(raw)
                    return marker
                text = raw[:budget - len(marker)].decode(errors="ignore")
                audit["truncated_bytes"] = len(raw) - len(text.encode())
                text += marker
        return prefix + text + suffix

    async def after_tool_call(self, ctx):
        inputs = ctx.inputs
        msg = getattr(inputs, "tool_msg", None)
        raw = getattr(inputs, "tool_result", None)
        if raw is None:
            raw = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", "")
        audit = {"keys": [], "rules": [], "truncated_bytes": 0}
        try:
            clean = self._clean(raw, audit)
            text = clean if isinstance(clean, str) else json.dumps(clean, ensure_ascii=False)
            content = self._render(text, self._mask(getattr(inputs, "tool_name", "") or "", audit), audit)
        except (ValueError, TypeError, RecursionError):
            clean = content = "[REDACTED]"
        inputs.tool_result = content if self.wrap or audit["truncated_bytes"] or clean is None else clean
        if msg is not None:
            if callable(getattr(msg, "model_copy", None)):
                inputs.tool_msg = msg.model_copy(update={"content": content}, deep=True)
            elif isinstance(msg, dict):
                inputs.tool_msg = {**msg, "content": content}
            else:
                msg.content = content
        self.audit_log.append(audit)
