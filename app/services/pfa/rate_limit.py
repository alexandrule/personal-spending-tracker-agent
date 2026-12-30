"""Per-chat rate limit so one chat cannot flood the public bot (single process, in memory)."""

import time
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Literal

WINDOW_SECONDS = 60.0


class ChatRateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._hits: dict[int, deque[float]] = defaultdict(deque)
        self._notified: dict[int, float] = {}

    def check(self, chat_id: int) -> Literal["ok", "notify", "drop"]:
        """"ok": handle it. "notify": drop it and tell the chat once. "drop": drop silently."""
        now = self._clock()
        hits = self._hits[chat_id]
        while hits and now - hits[0] >= WINDOW_SECONDS:
            hits.popleft()
        if len(hits) < self.per_minute:
            hits.append(now)
            if len(self._hits) > 10_000:
                self._forget_idle(now)
            return "ok"
        last = self._notified.get(chat_id)
        if last is None or now - last >= WINDOW_SECONDS:
            self._notified[chat_id] = now
            return "notify"
        return "drop"

    def _forget_idle(self, now: float) -> None:
        for chat_id in [c for c, h in self._hits.items() if not h or now - h[-1] >= WINDOW_SECONDS]:
            self._hits.pop(chat_id, None)
            self._notified.pop(chat_id, None)
