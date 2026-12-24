# openjiuwen-snapshot-paginator-plugin

面向任意 `openJiuwen` 项目的快照一致分页与安全抓取插件（Apache-2.0，零业务耦合）。

## 核心能力

- **跨页快照一致**：支持 `snapshot_param`（默认 `build_id`）或自定义 `snapshot_header`（如 `If-Match` / `ETag`）。
- **409 自动重启**：检测到快照变更后丢弃当前分页缓冲，按新快照从首页重拉（受 `max_restarts` 限制）。
- **429 Retry-After 退避**：按服务端数值秒数（夹紧在 `[0, max_retry_after]`）退避重试。
- **503 Fail-Closed**：服务端不可用时显式抛 `RuntimeError`，绝不误报“无结果”。
- **SSRF & 边界防护**：阻断明文非回环 HTTP、私网/链路本地/未指定 IP（含 DNS 解析结果检查）、跨域重定向、单响应超限及总条目超限。

## 快速使用

```python
from snapshot_paginator import paginate_snapshot

result = await paginate_snapshot(
    "https://api.example.org/v1/items",
    snapshot_param="snapshot_id",
    limit=50,
    max_items=500,
)
print(result["snapshot_id"], len(result["items"]), result["restarts"])
```
