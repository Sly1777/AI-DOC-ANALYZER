import threading
import time
from collections import deque


class RateLimiter:
    """Sliding time window, per client and across all clients. Single process only."""

    def __init__(self, per_client: int, total: int, window: float = 60.0, clock=time.monotonic):
        self.per_client = per_client
        self.total = total
        self.window = window
        self._clock = clock
        # (time, client) of allowed requests, oldest first. Never longer than `total`.
        self._hits: deque[tuple[float, str]] = deque()
        self._lock = threading.Lock()

    def check(self, client: str) -> int:
        """Record a request. Returns 0 if allowed, otherwise the seconds to wait."""
        with self._lock:
            now = self._clock()
            while self._hits and self._hits[0][0] <= now - self.window:
                self._hits.popleft()

            mine = [t for t, c in self._hits if c == client]
            if len(mine) >= self.per_client:
                oldest = mine[0]
            elif len(self._hits) >= self.total:
                oldest = self._hits[0][0]
            else:
                self._hits.append((now, client))
                return 0
            return int(oldest + self.window - now) + 1
