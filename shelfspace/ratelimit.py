"""Per-client token bucket, in memory. Protects the demo's database writes from one noisy client."""

from __future__ import annotations

from collections import OrderedDict


class RateLimiter:
    def __init__(self, rate: float, burst: float, max_clients: int = 10_000):
        self.rate, self.burst, self.max_clients = rate, burst, max_clients
        self._b: OrderedDict[str, tuple[float, float]] = OrderedDict()  # key -> (tokens, last)

    def allow(self, key: str, now: float) -> bool:
        if self.rate <= 0:
            return True
        tokens, last = self._b.pop(key, (self.burst, now))
        tokens = min(self.burst, tokens + (now - last) * self.rate)
        ok = tokens >= 1
        self._b[key] = (tokens - 1 if ok else tokens, now)
        if len(self._b) > self.max_clients:
            self._b.popitem(last=False)
        return ok
