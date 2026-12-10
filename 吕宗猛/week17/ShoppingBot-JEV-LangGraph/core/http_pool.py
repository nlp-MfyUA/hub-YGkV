"""有界异步 HTTP / OpenAI 客户端连接池：复用 TCP/TLS 连接并防止资源泄漏。"""

from __future__ import annotations

import asyncio
import hashlib
from collections import OrderedDict
from urllib.parse import urlparse

import httpx
from openai import AsyncOpenAI


def should_trust_env(url: str) -> bool:
    """本地回环与阿里云国内端点默认直连，避免被本机代理劫持。"""
    host = (urlparse(url).hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return False
    if host.endswith(".aliyuncs.com") or host.endswith(".aliyun.com"):
        return False
    return True


def _hash_key(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:16]


class AsyncClientPool:
    """基于有界 LRU 的异步客户端缓存池，淘汰或停机时统一释放连接句柄。"""

    def __init__(self, max_clients: int = 16) -> None:
        self._max_clients = max(4, max_clients)
        self._http_clients: OrderedDict[tuple, httpx.AsyncClient] = OrderedDict()
        self._openai_clients: OrderedDict[tuple, tuple[AsyncOpenAI, httpx.AsyncClient]] = (
            OrderedDict()
        )
        self._lock: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _get_lock(self) -> asyncio.Lock:
        """兼容多事件循环（例如测试中多次 asyncio.run），避免绑定已关闭 loop 的旧锁。"""
        loop = asyncio.get_running_loop()
        if self._loop is not loop or self._lock is None:
            self._http_clients.clear()
            self._openai_clients.clear()
            self._loop = loop
            self._lock = asyncio.Lock()
        return self._lock

    async def get_http_client(self, url: str, timeout_sec: float) -> httpx.AsyncClient:
        trust_env = should_trust_env(url)
        key = (trust_env, round(float(timeout_sec), 1))
        evicted: httpx.AsyncClient | None = None
        async with self._get_lock():
            existing = self._http_clients.get(key)
            if existing is not None and not existing.is_closed:
                self._http_clients.move_to_end(key)
                return existing
            client = httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_sec),
                trust_env=trust_env,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
            self._http_clients[key] = client
            if len(self._http_clients) > self._max_clients:
                _, evicted = self._http_clients.popitem(last=False)
        if evicted is not None and not evicted.is_closed:
            await evicted.aclose()
        return client

    async def get_openai_client(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float,
    ) -> AsyncOpenAI:
        cleaned_url = base_url.strip().rstrip("/")
        effective_key = api_key.strip() or "local-no-key"
        trust_env = should_trust_env(cleaned_url)
        key = (cleaned_url, _hash_key(effective_key), round(float(timeout_sec), 1), trust_env)
        evicted_http: httpx.AsyncClient | None = None
        async with self._get_lock():
            existing = self._openai_clients.get(key)
            if existing is not None and not existing[1].is_closed:
                self._openai_clients.move_to_end(key)
                return existing[0]
            http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_sec),
                trust_env=trust_env,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
            openai_client = AsyncOpenAI(
                base_url=cleaned_url,
                api_key=effective_key,
                http_client=http_client,
                max_retries=1,
            )
            self._openai_clients[key] = (openai_client, http_client)
            if len(self._openai_clients) > self._max_clients:
                _, (_, evicted_http) = self._openai_clients.popitem(last=False)
        if evicted_http is not None and not evicted_http.is_closed:
            await evicted_http.aclose()
        return openai_client

    async def close_all(self) -> None:
        if self._lock is None or self._loop is not asyncio.get_running_loop():
            self._http_clients.clear()
            self._openai_clients.clear()
            return
        to_close: list[httpx.AsyncClient] = []
        async with self._lock:
            to_close.extend(self._http_clients.values())
            to_close.extend(http_c for _, http_c in self._openai_clients.values())
            self._http_clients.clear()
            self._openai_clients.clear()
        for client in to_close:
            if not client.is_closed:
                await client.aclose()


http_pool = AsyncClientPool(max_clients=16)
