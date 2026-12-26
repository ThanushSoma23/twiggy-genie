"""Configurable, bounded sliding-window rate limiter for API abuse protection.

NOTE ON DEPLOYMENT TOPOLOGY:
The default `SlidingWindowRateLimiter` is thread-safe and memory-bounded (LRU key
cap + expired timestamp pruning) for single-worker deployments such as Render Free
(`--workers 1`). Its counters live in process memory and reset on worker restart.
For multi-worker or horizontally scaled production deployments, implement the
`RateLimiter` protocol backed by a shared store (e.g., Redis / Upstash) and pair
with edge rate limiting (e.g., Cloudflare WAF).
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of checking a single request against a rate-limit bucket."""

    allowed: bool
    limit: int
    remaining: int
    window_seconds: int
    retry_after_seconds: int


class RateLimiter(Protocol):
    """Protocol implemented by in-memory or distributed (Redis/etc.) rate limiters."""

    def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision: ...


class SlidingWindowRateLimiter:
    """Thread-safe, memory-bounded sliding-window rate limiter."""

    def __init__(
        self,
        *,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_keys < 1:
            raise ValueError("max_keys must be at least 1.")
        self.max_keys = max_keys
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, tuple[deque[float], int]] = OrderedDict()

    def _prune_bucket(self, timestamps: deque[float], *, cutoff: float) -> None:
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

    def _prune_expired_locked(self, now: float) -> None:
        expired_keys = [
            key
            for key, (timestamps, win) in self._buckets.items()
            if not timestamps or timestamps[-1] <= now - win
        ]
        for key in expired_keys:
            del self._buckets[key]

    def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        """Record a hit if allowed, or reject with exact `retry_after_seconds`."""
        now = self._clock()
        cutoff = now - window_seconds

        with self._lock:
            entry = self._buckets.get(key)
            if entry is not None:
                timestamps, _ = entry
                self._prune_bucket(timestamps, cutoff=cutoff)
                self._buckets.move_to_end(key)
                self._buckets[key] = (timestamps, window_seconds)
            else:
                if len(self._buckets) >= self.max_keys:
                    self._prune_expired_locked(now)
                while len(self._buckets) >= self.max_keys:
                    self._buckets.popitem(last=False)
                timestamps = deque()
                self._buckets[key] = (timestamps, window_seconds)

            if len(timestamps) >= limit:
                oldest = timestamps[0]
                retry_after = max(1, math.ceil((oldest + window_seconds) - now))
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    window_seconds=window_seconds,
                    retry_after_seconds=retry_after,
                )

            timestamps.append(now)
            remaining = max(0, limit - len(timestamps))
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=remaining,
                window_seconds=window_seconds,
                retry_after_seconds=0,
            )

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()

    def key_count(self) -> int:
        with self._lock:
            return len(self._buckets)
