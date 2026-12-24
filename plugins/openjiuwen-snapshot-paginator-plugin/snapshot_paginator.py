"""带快照一致性、有限重试与 URL 边界的异步 REST 分页读取。"""
import asyncio
import ipaddress
import json
import socket
from urllib.parse import urlsplit

import httpx
from openjiuwen.core.foundation.tool import LocalFunction, ToolCard


def _public_ips(host):
    return [record[4][0] for record in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]


def validate_url(url, resolver=_public_ips):
    parts = urlsplit(url)
    if parts.username or parts.password or parts.fragment or parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('不允许的请求 URL')
    host = parts.hostname.lower().rstrip('.')
    if parts.scheme == 'http' and host not in ('localhost', '127.0.0.1'):
        raise ValueError('只允许 HTTPS 或本机 HTTP')
    if host == 'localhost':
        return
    addresses = [host] if _is_ip(host) else resolver(host)
    if not addresses or any(not ipaddress.ip_address(value).is_global for value in addresses):
        if not (parts.scheme == 'http' and host == '127.0.0.1'):
            raise ValueError('拒绝私网或非公网目标')


def _is_ip(host):
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


async def paginate_snapshot(url, *, client=None, snapshot_param='snapshot_id', snapshot_header=None,
                            snapshot_response_header='X-Snapshot-Id', page_param='page',
                            max_restarts=2, max_retries=3, max_retry_after=5.0,
                            max_response_bytes=1_000_000, max_items=10_000, max_pages=100,
                            resolver=_public_ips, sleep=asyncio.sleep):
    """响应格式为 {items: [...], has_more: bool}，首次响应必须带快照 Header。"""
    validate_url(url, resolver)
    if any(type(n) is not int or n < 0 for n in (max_restarts, max_retries)) or any(
        type(n) is not int or n <= 0 for n in (max_response_bytes, max_items, max_pages)
    ) or max_retry_after < 0:
        raise ValueError('分页预算无效')
    own = client is None
    if own:
        client = httpx.AsyncClient(follow_redirects=False, timeout=10)
    try:
        snapshot = None
        restarts = 0
        while True:
            items = []
            page = 1
            while page <= max_pages:
                params = {page_param: page}
                headers = {}
                if snapshot:
                    if snapshot_header:
                        headers[snapshot_header] = snapshot
                    else:
                        params[snapshot_param] = snapshot
                for attempt in range(max_retries + 1):
                    async with client.stream('GET', url, params=params, headers=headers, follow_redirects=False) as response:
                        if response.is_redirect:
                            raise ValueError('禁止重定向（包括跨域重定向）')
                        if response.status_code == 429:
                            if attempt == max_retries:
                                raise RuntimeError('429 重试次数耗尽')
                            try:
                                delay = float(response.headers.get('Retry-After', '1'))
                            except ValueError:
                                delay = 1.0
                            if delay != delay or delay < 0:
                                delay = 1.0
                            delay = min(delay, max_retry_after)
                            await sleep(delay)
                        elif response.status_code == 409:
                            replacement = response.headers.get(snapshot_response_header)
                            if not replacement or replacement == snapshot:
                                raise RuntimeError('409 未提供新快照')
                            if restarts >= max_restarts:
                                raise RuntimeError('快照重启次数耗尽')
                            snapshot = replacement
                            restarts += 1
                            break
                        else:
                            response.raise_for_status()  # 503/5xx 不能解释为空页
                            raw = bytearray()
                            async for chunk in response.aiter_bytes():
                                raw.extend(chunk)
                                if len(raw) > max_response_bytes:
                                    raise ValueError('响应字节超限')
                            current = response.headers.get(snapshot_response_header)
                            if not current or (snapshot and current != snapshot):
                                raise RuntimeError('快照响应不一致')
                            snapshot = current
                            payload = json.loads(raw)
                            batch = payload['items']
                            if not isinstance(batch, list) or type(payload['has_more']) is not bool:
                                raise ValueError('分页响应格式无效')
                            if len(items) + len(batch) > max_items:
                                raise ValueError('总条目超限')
                            items.extend(batch)
                            if not payload['has_more']:
                                return items
                            if not batch:
                                raise ValueError('空页仍声明有更多数据')
                            page += 1
                            break
                else:
                    continue
                if response.status_code == 409:
                    break
            else:
                raise ValueError('页数超限')
    finally:
        if own:
            await client.aclose()


def snapshot_tool(**options):
    async def fetch_snapshot_pages(url: str):
        return await paginate_snapshot(url, **options)
    return LocalFunction(card=ToolCard(name='fetch_snapshot_pages', description='安全读取一致快照的分页数据',
                         stateless=False, input_params={'type': 'object', 'properties': {'url': {'type': 'string'}},
                                                         'required': ['url']}), func=fetch_snapshot_pages)
