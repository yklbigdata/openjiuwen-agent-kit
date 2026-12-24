# 工具输出护栏

与面向 DeepAgent 的 SensitiveDataSanitize 相比，本护栏直接继承核心 AgentRail，在 AFTER_TOOL_CALL 同时更新 tool_result 与 tool_msg.content。只需安装 openjiuwen>=0.1.20.post1。在异步函数中导入后注册到已有 ReActAgent。

```python
from tool_output_guard import ToolOutputGuardRail
await agent.register_rail(ToolOutputGuardRail(wrap_untrusted=True, max_output_bytes=4096))
```

deny_keys 追加大小写不敏感的通配键，例如 *_secret、*_token 和 *_content_text。patterns 追加正则表达式。默认递归处理字典、列表和 JSON 字符串，剥离私密键并替换匹配的文本。工具返回值是消息重建的数据源，原有自定义渲染会被替换。

wrap_untrusted 转义内容中的尖括号并包裹边界，仍需模型遵循不执行工具文本指令的约束。max_output_bytes 至少 11，包含边界与截断标记。空间不足以容纳完整边界时仅返回 [TRUNCATED]。包裹或截断后结果为文本。保留实例可读取 audit_log，其中包含命中键、从零开始的规则序号和截去的正文字节数。规则匹配范围由配置决定，护栏作用于模型输入，工具自身及框架日志需另行管理。
