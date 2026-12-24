# Copyright 2026 kailong Yang (yklbigdata)
# SPDX-License-Identifier: Apache-2.0
"""Snapshot-consistent, SSRF-safe async paginator plugin for openJiuwen."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx
from openjiuwen.core.foundation.tool import LocalFunction, ToolCard

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def _default_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None)
    return list({info[4][0] for info in infos if info and info[4]})


def _is_forbidden_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_target_url(
    url: str,
    *,
    allow_loopback_http: bool = True,
    resolver: Callable[[str], list[str]] | None = None,
) -> tuple[str, str]:
    """Validate URL scheme, host, and resolved IPs against SSRF rules.

    Returns ``(scheme, netloc)`` representing the pinned origin.
    """
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not host or parsed.username or parsed.password:
        raise ValueError("URL 必须包含合法主机名且不得携带内嵌凭据")
    if scheme == "http":
        if not (allow_loopback_http and host in _LOOPBACK_HOSTS):
            raise ValueError("仅允许 https 或显式启用的回环 http 地址")
        return scheme, parsed.netloc
    if scheme != "https":
        raise ValueError(f"不支持的 URL 协议: {scheme!r}")

    # Direct IP literal check
    try:
        if _is_forbidden_ip(host):
            raise ValueError(f"目标地址属于私网/保留地址: {host}")
        return scheme, parsed.netloc
    except ValueError as exc:
        if "私网" in str(exc):
            raise

    resolve_fn = resolver or _default_resolver
    for addr in resolve_fn(host):
        if _is_forbidden_ip(addr):
            raise ValueError(f"目标域名解析到私网/保留地址: {host} -> {addr}")
    return scheme, parsed.netloc


def _parse_retry_after(value: str | None, max_retry_after: float) -> float:
    if not value:
        return min(1.0, max_retry_after)
    try:
        seconds = float(value.strip())
    except ValueError:
        return min(1.0, max_retry_after)
    return max(0.0, min(seconds, max_retry_after))


async def paginate_snapshot(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    snapshot_param: str | None = "build_id",
    snapshot_header: str | None = None,
    snapshot_response_header: str | None = None,
    snapshot_key: str = "build_id",
    items_key: str = "items",
    next_cursor_key: str = "next_cursor",
    cursor_param: str = "cursor",
    has_more_key: str = "has_more",
    page_param: str = "page",
    limit: int = 50,
    max_pages: int = 20,
    max_items: int = 1000,
    max_response_bytes: int = 2 * 1024 * 1024,
    max_restarts: int = 2,
    max_429_retries: int = 3,
    max_retry_after: float = 5.0,
    timeout: float = 15.0,
    allow_loopback_http: bool = True,
    client: httpx.AsyncClient | None = None,
    resolver: Callable[[str], list[str]] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Fetch paginated JSON under one pinned snapshot with strict safety guards."""
    origin = validate_target_url(url, allow_loopback_http=allow_loopback_http, resolver=resolver)
    base_params = dict(params or {})
    owns_client = client is None
    http = client or httpx.AsyncClient(follow_redirects=False, timeout=timeout)

    restarts = 0
    retries_429 = 0
    snapshot_id: str | None = None
    try:
        while True:
            items: list[Any] = []
            cursor: str | None = None
            page = 1
            pages_fetched = 0

            while pages_fetched < max_pages:
                req_params = {**base_params, "limit": limit}
                headers: dict[str, str] = {}
                if cursor is not None:
                    req_params[cursor_param] = cursor
                elif cursor_param == "cursor" and has_more_key != "has_more":
                    req_params[page_param] = page
                else:
                    req_params[page_param] = page

                if snapshot_id is not None:
                    if snapshot_header:
                        headers[snapshot_header] = snapshot_id
                    elif snapshot_param:
                        req_params[snapshot_param] = snapshot_id

                resp = await http.get(url, params=req_params, headers=headers, follow_redirects=False)

                if resp.is_redirect:
                    location = resp.headers.get("location", "")
                    loc_parsed = urlparse(location)
                    if loc_parsed.netloc and (loc_parsed.scheme.lower(), loc_parsed.netloc) != origin:
                        raise ValueError(f"拒绝跨域重定向: {location}")
                    raise ValueError(f"拒绝未预期的重定向响应: {resp.status_code} {location}")

                if len(resp.content) > max_response_bytes:
                    raise ValueError(f"响应大小超过上限 {max_response_bytes} 字节")

                if resp.status_code == 409:
                    if restarts >= max_restarts:
                        raise RuntimeError(f"快照变更（409）重启次数耗尽（max_restarts={max_restarts}）")
                    restarts += 1
                    new_snap = (
                        resp.headers.get(snapshot_response_header)
                        if snapshot_response_header
                        else None
                    )
                    if not new_snap:
                        try:
                            err_body = resp.json()
                            if isinstance(err_body, dict) and err_body.get(snapshot_key):
                                new_snap = str(err_body[snapshot_key])
                        except Exception:  # noqa: BLE001
                            new_snap = None
                    snapshot_id = new_snap
                    break

                if resp.status_code == 429:
                    if retries_429 >= max_429_retries:
                        raise RuntimeError(f"触发限流（429）且重试次数耗尽（max_429_retries={max_429_retries}）")
                    retries_429 += 1
                    delay = _parse_retry_after(resp.headers.get("Retry-After"), max_retry_after)
                    await sleep(delay)
                    continue

                if resp.status_code == 503 or resp.status_code >= 500:
                    raise RuntimeError(f"服务端不可用（HTTP {resp.status_code}），拒绝返回空结果")

                if resp.status_code >= 400:
                    raise RuntimeError(f"请求失败（HTTP {resp.status_code}）")

                payload = resp.json()
                if not isinstance(payload, dict):
                    raise ValueError("分页响应必须是 JSON 对象")

                header_snap = (
                    resp.headers.get(snapshot_response_header)
                    if snapshot_response_header
                    else None
                )
                body_snap = payload.get(snapshot_key)
                returned_snap = str(header_snap or body_snap) if (header_snap or body_snap) else None
                if snapshot_id is None and returned_snap is not None:
                    snapshot_id = returned_snap
                elif snapshot_id is not None and returned_snap is not None and returned_snap != snapshot_id:
                    if restarts >= max_restarts:
                        raise RuntimeError(f"快照漂移重启次数耗尽（max_restarts={max_restarts}）")
                    restarts += 1
                    snapshot_id = returned_snap
                    break

                batch = payload.get(items_key, [])
                if not isinstance(batch, list):
                    raise ValueError(f"字段 {items_key!r} 必须是数组")
                items.extend(batch)
                if len(items) > max_items:
                    raise ValueError(f"分页条目超限（>{max_items}）")

                pages_fetched += 1
                next_cursor = payload.get(next_cursor_key)
                has_more = bool(payload.get(has_more_key))
                if next_cursor:
                    cursor = str(next_cursor)
                    page += 1
                elif has_more:
                    page += 1
                else:
                    return {
                        "snapshot_id": snapshot_id,
                        "items": items,
                        "pages_fetched": pages_fetched,
                        "restarts": restarts,
                        "retries_429": retries_429,
                    }
            else:
                return {
                    "snapshot_id": snapshot_id,
                    "items": items,
                    "pages_fetched": pages_fetched,
                    "restarts": restarts,
                    "retries_429": retries_429,
                    "truncated_by_max_pages": True,
                }
    finally:
        if owns_client:
            await http.aclose()


def build_snapshot_paginator_tools() -> list[LocalFunction]:
    """Expose snapshot-consistent pagination as an openJiuwen LocalFunction."""

    async def _fetch_pages(
        url: str,
        snapshot_param: str = "build_id",
        limit: int = 50,
        max_pages: int = 10,
        max_items: int = 500,
    ) -> dict[str, Any]:
        return await paginate_snapshot(
            url,
            snapshot_param=snapshot_param,
            limit=limit,
            max_pages=max_pages,
            max_items=max_items,
        )

    return [
        LocalFunction(
            card=ToolCard(
                name="fetch_snapshot_pages",
                description="Fetch paginated read-only JSON under one pinned snapshot with 409 restart, 429 backoff, 503 fail-closed, and SSRF protection.",
                stateless=True,
                input_params={
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                        "snapshot_param": {"type": "string"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                        "max_pages": {"type": "integer", "minimum": 1, "maximum": 50},
                        "max_items": {"type": "integer", "minimum": 1, "maximum": 5000},
                    },
                    "required": ["url"],
                },
            ),
            func=_fetch_pages,
        )
    ]
