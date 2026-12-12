"""A bounded thread-to-async queue for one session's SSE consumer."""
import asyncio
import logging
import threading
from collections import deque


class SessionEvents:
    def __init__(self, capacity=512):
        self._capacity = capacity
        self._items = deque()
        self._lock = threading.Lock()
        self._waiters = {}
        self._dropped = 0

    def put(self, event):
        with self._lock:
            if len(self._items) >= self._capacity:
                discard = next((i for i, item in enumerate(self._items)
                                if item["type"] == "local.ping" or
                                (item.get("event") or {}).get("type") == "response.output_audio.delta"), 0)
                del self._items[discard]
                self._dropped += 1
                if self._dropped == 1 or self._dropped % 100 == 0:
                    logging.getLogger(__name__).warning("SSE 队列已满，累计丢弃 %s 个旧事件", self._dropped)
            self._items.append(event)
            waiters, self._waiters = self._waiters, {}
        for wake, loop in waiters.items():
            if not loop.is_closed():
                loop.call_soon_threadsafe(wake.set)

    async def get(self):
        loop = asyncio.get_running_loop()
        wake = asyncio.Event()
        try:
            while True:
                with self._lock:
                    if self._items:
                        return self._items.popleft()
                    wake.clear()
                    self._waiters[wake] = loop
                await wake.wait()
        finally:
            with self._lock:
                self._waiters.pop(wake, None)
