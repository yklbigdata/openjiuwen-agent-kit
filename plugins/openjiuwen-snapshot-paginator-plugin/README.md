# 安全快照分页插件

`paginate_snapshot` 异步读取 REST 分页响应 `{ "items": [...], "has_more": bool }`。首响应必须返回 `X-Snapshot-Id`；后续按 `snapshot_id` 查询参数带回快照，或通过 `snapshot_header` 使用 `If-Match` 等 Header；可自定义 `snapshot_response_header`。409 带新快照时丢弃已收集项并从第一页重试；429 依 `Retry-After`（秒数，夹紧）退避；503/其他 5xx 抛出异常。`snapshot_tool()` 返回可注册的 `fetch_snapshot_pages` `LocalFunction`。

```python
from snapshot_paginator import paginate_snapshot, snapshot_tool
items = await paginate_snapshot('https://example.com/api/items')
tool = snapshot_tool()
```

依赖 `httpx`（仓库 `.[agents]` 包含）。只允许 HTTPS 或本机 HTTP，禁止重定向；公网 DNS 在请求前检查，拒绝私网和链路本地目标，限制单响应字节、总条目与页数。**已知边界**：系统 DNS 在校验与实际连接之间可能变化（DNS rebinding）；处理不可信域名时应在可信传输层额外固定解析目标，不能单靠调用前检查保障连接 IP。HTTP 429 的日期格式 `Retry-After` 使用默认 1 秒而非解析 HTTP-date；本插件只保证数字秒数。
