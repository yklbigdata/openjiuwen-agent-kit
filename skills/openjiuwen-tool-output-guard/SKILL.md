---
name: openjiuwen-tool-output-guard
description: 在工具调用后同步脱敏结果和模型消息
---

# 工具输出护栏

在 ReActAgent 首次调用前注册 ToolOutputGuardRail，按工具字段配置 deny_keys。按需启用边界和字节预算，检查 audit_log 中的规则记录。
