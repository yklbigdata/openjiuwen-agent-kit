---
name: openjiuwen-snapshot-paginator-plugin
description: 面向任意 REST/知识库/搜索 Agent 的快照一致分页客户端与工具：保持 snapshot_id/ETag，遇 409 自动重启，429 遵守 Retry-After，503 显式 fail-closed，内置 SSRF、跨域重定向与响应上限防护。
---

# openJiuwen 安全快照分页插件

当 Agent 需要跨多页读取外部只读 API（检索、工单、日志、目录、知识库）时使用本插件：

1. 全程传递同一个 `snapshot_id`（支持查询参数或 `If-Match`/`ETag` Header），遇到 `409` 快照变更时自动丢弃半截分页并按新快照从第 1 页重启。
2. 遇到 `429` 读取并夹紧 `Retry-After` 后重试；遇到 `503` / 其他 `5xx` 明确抛出异常，绝不当作空列表成功返回。
3. 默认仅允许 `https://` 或回环地址，解析 DNS 并阻断私网/链路本地 SSRF 地址，拒绝跨域重定向，并强制单响应字节与总条目上限。
4. 通过 `build_snapshot_paginator_tools()` 将 `fetch_snapshot_pages` 挂到任意 `ReActAgent`。
