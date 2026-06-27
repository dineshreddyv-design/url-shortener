import sys
import os
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.cache import InProcessLRUCache, cache_aside


class TestInProcessLRUCache(unittest.TestCase):
    def test_set_then_get_returns_value(self):
        cache = InProcessLRUCache()
        cache.set("key1", "value1", ttl_seconds=60)
        self.assertEqual(cache.get("key1"), "value1")

    def test_get_missing_key_returns_none(self):
        cache = InProcessLRUCache()
        self.assertIsNone(cache.get("nonexistent"))

    def test_expired_entry_returns_none(self):
        cache = InProcessLRUCache()
        cache.set("key1", "value1", ttl_seconds=0.05)
        time.sleep(0.06)
        self.assertIsNone(cache.get("key1"))

    def test_invalidate_removes_entry(self):
        cache = InProcessLRUCache()
        cache.set("key1", "value1", ttl_seconds=60)
        cache.invalidate("key1")
        self.assertIsNone(cache.get("key1"))

    def test_lru_eviction_when_over_capacity(self):
        """This is the test that actually proves the 'LRU' part of the name —
        not just a TTL cache. Critical to verify since the production swap
        to Redis would rely on this eviction semantic being correct."""
        cache = InProcessLRUCache(max_size=3)
        cache.set("a", 1, ttl_seconds=60)
        cache.set("b", 2, ttl_seconds=60)
        cache.set("c", 3, ttl_seconds=60)
        cache.set("d", 4, ttl_seconds=60)  # should evict "a" (least recently used)
        self.assertIsNone(cache.get("a"))
        self.assertEqual(cache.get("b"), 2)
        self.assertEqual(cache.get("d"), 4)

    def test_get_refreshes_lru_order(self):
        cache = InProcessLRUCache(max_size=2)
        cache.set("a", 1, ttl_seconds=60)
        cache.set("b", 2, ttl_seconds=60)
        cache.get("a")  # touch "a" so it's no longer the LRU candidate
        cache.set("c", 3, ttl_seconds=60)  # should evict "b", not "a"
        self.assertEqual(cache.get("a"), 1)
        self.assertIsNone(cache.get("b"))

    def test_stats_tracks_hits_and_misses(self):
        cache = InProcessLRUCache()
        cache.get("miss1")
        cache.set("hit1", "v", ttl_seconds=60)
        cache.get("hit1")
        stats = cache.stats()
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["misses"], 1)
        self.assertEqual(stats["hit_rate"], 0.5)


class TestCacheAsideHelper(unittest.TestCase):
    def test_cache_miss_calls_loader_and_populates_cache(self):
        cache = InProcessLRUCache()
        call_count = {"n": 0}

        def loader():
            call_count["n"] += 1
            return "loaded-value"

        result = cache_aside(cache, "key1", 60, loader)
        self.assertEqual(result, "loaded-value")
        self.assertEqual(call_count["n"], 1)

        # Second call should hit the cache, NOT call the loader again
        result2 = cache_aside(cache, "key1", 60, loader)
        self.assertEqual(result2, "loaded-value")
        self.assertEqual(call_count["n"], 1, "Loader should not be called again on cache hit")

    def test_cache_failure_falls_back_to_loader(self):
        """Reliability test: simulates a broken cache backend (as if Redis
        were down) and verifies the system degrades gracefully instead of
        raising an exception up to the caller."""
        class BrokenCache:
            def get(self, key):
                raise ConnectionError("simulated cache outage")
            def set(self, key, value, ttl_seconds):
                raise ConnectionError("simulated cache outage")

        broken = BrokenCache()
        result = cache_aside(broken, "key1", 60, lambda: "fallback-value")
        self.assertEqual(result, "fallback-value")

    def test_loader_returning_none_is_not_cached(self):
        cache = InProcessLRUCache()
        cache_aside(cache, "key1", 60, lambda: None)
        # Internal store should not have an entry for a None result
        self.assertIsNone(cache.get("key1"))


if __name__ == "__main__":
    unittest.main()
