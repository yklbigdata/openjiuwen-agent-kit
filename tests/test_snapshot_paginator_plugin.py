import asyncio
import json

import httpx
import pytest
from snapshot_paginator import paginate_snapshot, snapshot_tool


def run(coro):
    return asyncio.run(coro)


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


RESOLVER = lambda host: ['93.184.215.14']
URL = 'https://example.com/data'


def reply(items, more=False, snapshot='v1', status=200, headers=None):
    return httpx.Response(status, json={'items': items, 'has_more': more},
                          headers={'X-Snapshot-Id': snapshot, **(headers or {})})


def test_multiple_pages_and_local_function():
    def handler(request):
        assert request.url.params.get('snapshot_id') == ('v1' if request.url.params['page'] == '2' else None)
        return reply([int(request.url.params['page'])], more=request.url.params['page'] == '1')
    async def check():
        async with client(handler) as transport:
            assert await paginate_snapshot(URL, client=transport, resolver=RESOLVER) == [1, 2]
            tool = snapshot_tool(client=transport, resolver=RESOLVER)
            assert await tool.invoke({'url': URL}) == [1, 2]
    run(check())


def test_409_discards_partial_pages_and_restarts():
    seen = []
    def handler(request):
        page = request.url.params['page']
        version = request.url.params.get('snapshot_id')
        seen.append((page, version))
        if page == '2' and version == 'v1':
            return reply([], status=409, snapshot='v2')
        return reply([version or 'v1'], more=page == '1', snapshot=version or 'v1')
    async def check():
        async with client(handler) as transport:
            assert await paginate_snapshot(URL, client=transport, resolver=RESOLVER) == ['v2', 'v2']
    run(check())
    assert seen == [('1', None), ('2', 'v1'), ('1', 'v2'), ('2', 'v2')]


def test_429_retry_after_clamp_and_503_fail_closed():
    waits = []
    count = 0
    def handler(request):
        nonlocal count
        count += 1
        return httpx.Response(429, headers={'Retry-After': '50'}) if count == 1 else reply([1])
    async def pause(seconds):
        waits.append(seconds)
    async def check():
        async with client(handler) as transport:
            assert await paginate_snapshot(URL, client=transport, resolver=RESOLVER, sleep=pause, max_retry_after=2) == [1]
        async with client(lambda request: httpx.Response(503)) as transport:
            with pytest.raises(httpx.HTTPStatusError):
                await paginate_snapshot(URL, client=transport, resolver=RESOLVER)
    run(check())
    assert waits == [2]


def test_ssrf_redirect_and_limits():
    async def check():
        async with client(lambda request: reply([1])) as transport:
            for url in ('http://' + '.'.join(['10', '0', '0', '1']) + '/data',
                        'http://' + '.'.join(['192', '168', '1', '5']) + '/data',
                        'http://' + '.'.join(['169', '254', '169', '254']) + '/data',
                        'https://' + '.'.join(['10', '0', '0', '1']) + '/data'):
                with pytest.raises(ValueError):
                    await paginate_snapshot(url, client=transport)
        async with client(lambda request: httpx.Response(302, headers={'Location': 'https://other.example/data'})) as transport:
            with pytest.raises(ValueError, match='重定向'):
                await paginate_snapshot(URL, client=transport, resolver=RESOLVER)
        async with client(lambda request: reply(['x' * 100])) as transport:
            with pytest.raises(ValueError, match='字节超限'):
                await paginate_snapshot(URL, client=transport, resolver=RESOLVER, max_response_bytes=20)
    run(check())


def test_custom_snapshot_header_and_restart_limit():
    seen = []
    def handler(request):
        page = request.url.params['page']
        seen.append((page, request.headers.get('if-match')))
        if page == '2':
            return reply([], status=409, headers={'ETag': 'v2'})
        return reply([1], more=True, headers={'ETag': 'v1'})
    async def check():
        async with client(handler) as transport:
            with pytest.raises(RuntimeError, match='重启次数耗尽'):
                await paginate_snapshot(URL, client=transport, resolver=RESOLVER,
                                        snapshot_header='If-Match', snapshot_response_header='ETag',
                                        max_restarts=0)
    run(check())
    assert seen == [('1', None), ('2', 'v1')]


def test_resolved_private_destination_and_total_limit():
    async def check():
        async with client(lambda request: reply([1, 2])) as transport:
            with pytest.raises(ValueError, match='私网'):
                await paginate_snapshot(URL, client=transport, resolver=lambda host: ['127.0.0.1'])
            with pytest.raises(ValueError, match='条目超限'):
                await paginate_snapshot(URL, client=transport, resolver=RESOLVER, max_items=1)
    run(check())
