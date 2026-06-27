"""
cache.py — Cache-aside layer.

ENGINEERING DECISION: In the target architecture (see ARCHITECTURE.md) this is
Redis. In this environment (no network access to provision Redis), I implemented
an in-process TTL+LRU cache behind the same interface a Redis-backed
implementation would expose (get/set/invalidate). This keeps the call sites
(ShortenerService) completely decoupled from the caching technology — swapping
to `redis-py` later means only this file changes.

This is deliberately a real cache-aside implementation, not a stub:
 - TTL expiry is enforced
 - LRU eviction caps memory use
 - Thread-safe (Flask dev server uses threads)
 - Exposes hit/miss counters for the analytics/observability requirement
"""

import threading
import time
from collections import OrderedDict
from typing import Optional, Callable, Any


class CacheBackend:
    """Minimal interface — this is the seam for a future Redis swap."""

    def get(self, key: str) -> Optional[Any]:
        raise NotImplementedError

    def set(self, key: str, value: Any, ttl_seconds: int):
        raise NotImplementedError

    def invalidate(self, key: str):
        raise NotImplementedError


class InProcessLRUCache(CacheBackend):
    def __init__(self, max_size: int = 10_000):
        self._max_size = max_size
        self._store: "OrderedDict[str, tuple[Any, float]]" = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self.misses += 1
                return None
            value, expires_at = entry
            if time.time() > expires_at:
                # Expired — treat as miss, evict lazily
                del self._store[key]
                self.misses += 1
                return None
            self._store.move_to_end(key)  # LRU touch
            self.hits += 1
            return value

    def set(self, key: str, value: Any, ttl_seconds: int):
        with self._lock:
            self._store[key] = (value, time.time() + ttl_seconds)
            self._store.move_to_end(key)
            while len(self._store) > self._max_size:
                self._store.popitem(last=False)  # evict least-recently-used

    def invalidate(self, key: str):
        with self._lock:
            self._store.pop(key, None)

    def stats(self) -> dict:
        total = self.hits + self.misses
        hit_rate = (self.hits / total) if total > 0 else 0.0
        return {
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(hit_rate, 4),
            "current_size": len(self._store),
        }


def cache_aside(cache: CacheBackend, key: str, ttl_seconds: int, loader: Callable[[], Any]):
    """Standard cache-aside helper: check cache, fall back to loader on miss,
    populate cache, return value.

    RELIABILITY DECISION (documented): if the cache backend raises an exception
    (e.g., a real Redis connection failure in production), we must not let that
    take down the redirect path — caching is an optimization, not a dependency.
    We catch and fall through to the loader, logging the degradation."""
    try:
        cached = cache.get(key)
        if cached is not None:
            return cached
    except Exception as exc:  # pragma: no cover - defensive, see docstring
        print(f"[WARN] Cache read failed for key={key}: {exc}. Falling back to source of truth.")

    value = loader()

    if value is not None:
        try:
            cache.set(key, value, ttl_seconds)
        except Exception as exc:  # pragma: no cover
            print(f"[WARN] Cache write failed for key={key}: {exc}. Continuing without cache.")

    return value
