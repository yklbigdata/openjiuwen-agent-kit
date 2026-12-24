# Copyright 2026 kailong Yang (yklbigdata)
# SPDX-License-Identifier: Apache-2.0
import asyncio
import json

import httpx
import pytest

from snapshot_paginator import (
    build_snapshot_paginator_tools,
    paginate_snapshot,
    validate_target_url,
)

URL = "https://api.example.org/v1/items"
PUB_RESOLVER = lambda host: ["93.184.216.34"]  # noqa: E731


def _resp(items, *, snap="v1", cursor=None, has_more=False, status=200, headers=None):
    body = {"build_id": snap, "items": items, "next_cursor": cursor, "has_more": has_more}
    return httpx.Response(status, json=body, headers=headers or {})


def test_normal_multi_page_preserves_snapshot():
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.url.params.get("page"), req.url.params.get("cursor"), req.url.params.get("build_id")))
        if req.url.params.get("cursor") == "c2":
            return _resp([3, 4], snap="v1", has_more=False)
        return _resp([1, 2], snap="v1", cursor="c2", has_more=True)

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await paginate_snapshot(URL, client=c, resolver=PUB_RESOLVER, limit=2)

    out = asyncio.run(check())
    assert out["snapshot_id"] == "v1"
    assert out["items"] == [1, 2, 3, 4]
    assert out["restarts"] == 0
    assert seen == [("1", None, None), (None, "c2", "v1")]


def test_409_restarts_cleanly_without_mixing_snapshots():
    calls = {"n": 0}

    def handler(req: httpx.Request):
        calls["n"] += 1
        b = req.url.params.get("build_id")
        p = req.url.params.get("page")
        if b is None:
            return _resp(["old-1"], snap="v1", has_more=True)
        if b == "v1" and p == "2":
            return httpx.Response(409, json={"build_id": "v2"})
        if b == "v2" and p == "1":
            return _resp(["new-1"], snap="v2", has_more=True)
        return _resp(["new-2"], snap="v2", has_more=False)

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await paginate_snapshot(URL, client=c, resolver=PUB_RESOLVER)

    out = asyncio.run(check())
    assert out["snapshot_id"] == "v2"
    assert out["items"] == ["new-1", "new-2"]
    assert out["restarts"] == 1


def test_429_honors_retry_after_and_503_fails_closed():
    slept = []
    state = {"hit": False}

    def handler_429(req: httpx.Request):
        if not state["hit"]:
            state["hit"] = True
            return httpx.Response(429, headers={"Retry-After": "12"})
        return _resp(["ok"])

    async def fake_sleep(sec):
        slept.append(sec)

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler_429)) as c:
            out = await paginate_snapshot(
                URL, client=c, resolver=PUB_RESOLVER, max_retry_after=2.5, sleep=fake_sleep
            )
            assert out["items"] == ["ok"] and out["retries_429"] == 1
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as c:
            with pytest.raises(RuntimeError, match="503"):
                await paginate_snapshot(URL, client=c, resolver=PUB_RESOLVER)

    asyncio.run(check())
    assert slept == [2.5]


def test_ssrf_cross_origin_redirect_and_limits():
    with pytest.raises(ValueError, match="https"):
        validate_target_url("http://example.com/api", resolver=PUB_RESOLVER)
    with pytest.raises(ValueError, match="私网"):
        validate_target_url("https://169.254.169.254/latest/meta-data", resolver=PUB_RESOLVER)
    with pytest.raises(ValueError, match="私网"):
        validate_target_url(URL, resolver=lambda host: ["10.0.0.5"])

    async def check():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(302, headers={"location": "https://evil.example/steal"})
            )
        ) as c:
            with pytest.raises(ValueError, match="跨域重定向"):
                await paginate_snapshot(URL, client=c, resolver=PUB_RESOLVER)

        big = json.dumps({"build_id": "v1", "items": ["x" * 200]}).encode()
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(200, content=big))
        ) as c:
            with pytest.raises(ValueError, match="上限"):
                await paginate_snapshot(URL, client=c, resolver=PUB_RESOLVER, max_response_bytes=50)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: _resp([1, 2, 3]))
        ) as c:
            with pytest.raises(ValueError, match="超限"):
                await paginate_snapshot(URL, client=c, resolver=PUB_RESOLVER, max_items=2)

    asyncio.run(check())


def test_snapshot_header_and_restart_exhaustion_and_tool():
    def handler(req: httpx.Request):
        if req.url.params.get("page") == "2":
            return httpx.Response(409, headers={"ETag": "v2"})
        return _resp([1], has_more=True, headers={"ETag": "v1"})

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with pytest.raises(RuntimeError, match="重启次数耗尽"):
                await paginate_snapshot(
                    URL,
                    client=c,
                    resolver=PUB_RESOLVER,
                    snapshot_header="If-Match",
                    snapshot_response_header="ETag",
                    max_restarts=0,
                )

    asyncio.run(check())
    tools = build_snapshot_paginator_tools()
    assert [t.card.name for t in tools] == ["fetch_snapshot_pages"]
