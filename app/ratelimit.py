"""A tiny in-memory rate limiter (per process).

Good enough for one small server. If you later run several instances, use
edge rate limits or a shared store such as Redis instead.
"""
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self):
        self._hits = defaultdict(deque)

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        queue = self._hits[key]
        while queue and now - queue[0] > window_seconds:
            queue.popleft()
        if len(queue) >= limit:
            return False
        queue.append(now)
        if len(self._hits) > 5000:  # keep memory bounded
            self._prune(now, window_seconds)
        return True

    def count(self, key: str, window_seconds: int) -> int:
        """How many hits are still inside the window (does not add a hit)."""
        now = time.monotonic()
        queue = self._hits.get(key)
        if not queue:
            return 0
        while queue and now - queue[0] > window_seconds:
            queue.popleft()
        return len(queue)

    def _prune(self, now: float, window_seconds: int) -> None:
        for key in [k for k, q in self._hits.items() if not q or now - q[-1] > window_seconds]:
            del self._hits[key]

    def clear(self) -> None:
        self._hits.clear()


limiter = RateLimiter()
