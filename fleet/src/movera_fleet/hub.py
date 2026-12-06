"""Is parcaciklari arasi olay dagitici: senkron (tick is parcacigi) yayinci -> asyncio aboneler.

Her abone kendi olay dongusune bagli sinirli bir kuyruga sahiptir; yavas abone eski mesajlari
kaybeder (canli veri), yayinciyi asla bloklamaz.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any


class Subscription:
    def __init__(self, hub: Hub, maxsize: int):
        self.hub = hub
        self.loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize)

    def _put(self, msg: dict[str, Any]) -> None:
        if self.queue.full():
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self.queue.put_nowait(msg)

    def offer(self, msg: dict[str, Any]) -> None:
        try:
            self.loop.call_soon_threadsafe(self._put, msg)
        except RuntimeError:  # dongu kapandi
            self.hub.unsubscribe(self)

    async def get(self) -> dict[str, Any]:
        return await self.queue.get()

    def close(self) -> None:
        self.hub.unsubscribe(self)


class Hub:
    def __init__(self) -> None:
        self._subs: set[Subscription] = set()
        self._lock = threading.Lock()
        self.retained: dict[str, dict[str, Any]] = {}

    def subscribe(self, maxsize: int = 256, replay: bool = True) -> Subscription:
        sub = Subscription(self, maxsize)
        with self._lock:
            self._subs.add(sub)
            retained = list(self.retained.values()) if replay else []
        for msg in retained:
            sub._put(msg)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            self._subs.discard(sub)

    def publish(self, msg: dict[str, Any], retain: str | None = None) -> None:
        with self._lock:
            if retain:
                self.retained[retain] = msg
            subs = list(self._subs)
        for s in subs:
            s.offer(msg)

    def __len__(self) -> int:
        return len(self._subs)
