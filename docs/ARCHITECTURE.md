# Architecture Overview

## Components

```
┌─────────────┐      ┌──────────────────┐      ┌─────────────────┐
│   Client     │─────▶│   Flask App      │─────▶│  ShortenerService │
│ (curl/browser)│     │   (api.py)       │      │  AnalyticsService │
└─────────────┘      └──────────────────┘      └────────┬─────────┘
                                                          │
                          ┌───────────────────────────────┼──────────────────┐
                          ▼                               ▼                  ▼
                  ┌───────────────┐           ┌──────────────────┐  ┌────────────────┐
                  │ Cache layer    │           │  SQLite (urls)    │  │ shortcode.py    │
                  │ (cache.py)     │           │  (db.py)          │  │ (Base62 encode) │
                  └───────────────┘           └──────────────────┘  └────────────────┘
                                                         │
                                                         ▼
                                              ┌──────────────────┐
                                              │ SQLite            │
                                              │ (click_events)     │
                                              └──────────────────┘
```

## Tools & Stack

- **Language:** Python 3.12
- **Web framework:** Flask (the only third-party dependency)
- **Persistence:** SQLite (file-based, zero external services required)
- **Caching:** In-process LRU cache with TTL (cache-aside pattern)
- **Testing:** Python's built-in `unittest` — no external test framework needed
- **AI assistance:** Claude, used throughout for scaffolding, edge-case test
  generation, and code review — see `AI_INTERACTION_LOG.md` for the detailed,
  traceable record of what was generated, accepted, modified, or rejected.

## Documented Stack Substitution (Important — Read This First)

The original architecture plan, written before implementation began, specified:

| Originally Planned | Actually Implemented | Why |
|---|---|---|
| Java + Spring Boot | Python + Flask | Development environment had no Maven/Gradle and no network access to resolve dependencies. Flask was already available with zero install friction. |
| PostgreSQL | SQLite | No Postgres server available and no network to provision one. SQLite provides the same relational/SQL semantics needed for this service's access patterns (PK lookups, simple aggregates). Schema is written in portable SQL with no SQLite-only syntax beyond `AUTOINCREMENT`. |
| Redis | In-process LRU cache with TTL | No Redis server available. Implemented behind a `CacheBackend` interface (see `cache.py`) so a real Redis-backed implementation is a drop-in swap with zero changes to calling code in `services.py`. |

**This is a genuine engineering constraint, not a corner cut silently.** The
patterns, interfaces, and tests are all written so they map directly onto the
originally-planned stack: the `UrlRepository`/`ClickEventRepository` classes
in `db.py` use standard SQL through a thin abstraction, and `CacheBackend` in
`cache.py` exists specifically as the seam where `redis-py` would plug in.

## Control Flow

**Shorten:** `POST /api/v1/shorten` → rate limit check → URL validation
(scheme allow-list, SSRF/private-IP blocking) → idempotency check (does this
URL already have an active short code?) → insert → Base62-encode the new row's
primary key into a short code → return.

**Redirect:** `GET /{code}` → cache-aside lookup (`cache.get` → on miss,
`db.find_by_short_code` → populate cache) → check active/not-expired → record
a click event (async-free, synchronous write — see trade-off below) → 302
redirect.

**Analytics:** `GET /api/v1/analytics/{code}` → direct DB aggregate query
(`COUNT(*)`, recent events) — no caching on this path, since analytics reads
are lower-frequency and lower-latency-sensitivity than the redirect hot path.

## Key Decisions (Summary — full reasoning in code docstrings)

1. **Short-code generation: Base62 encoding of the DB auto-increment ID**, not
   random generation or hashing. Chosen for zero-collision-by-construction and
   simplicity. Trade-off: codes are sequentially guessable, which is an
   accepted risk for a general-purpose (non-security-sensitive) shortener.
   *(full reasoning: `app/shortcode.py` module docstring)*

2. **Idempotent shortening**: re-shortening the same URL returns the existing
   short code rather than creating a duplicate, unless a custom alias is
   requested. *(full reasoning: `app/services.py` `ShortenerService` docstring)*

3. **Synchronous analytics writes**: click events are written to SQLite
   synchronously on the redirect path, not queued asynchronously. Chosen for
   simplicity within the assignment's time-box; documented as a future
   improvement (an async queue would reduce redirect latency under high load).
   *(full reasoning: `docs/SCENARIO_BROWNFIELD.md`)*

4. **Cache-aside with graceful degradation**: if the cache backend throws an
   exception, the system falls through to the database rather than failing
   the request. Caching is explicitly treated as an optimization, never a
   hard dependency. *(full reasoning: `app/cache.py` `cache_aside()` docstring)*

5. **SSRF/open-redirect defense**: the shorten endpoint validates scheme
   (http/https only), blocks localhost/loopback/private/link-local IP ranges
   (including the AWS metadata endpoint `169.254.169.254`, a classic real-world
   SSRF target). *(full reasoning + tests: `app/validation.py`,
   `tests/test_validation.py`)*

6. **Per-process rate limiting**: a token-bucket limiter correctly implements
   the rate-limiting *algorithm*, but its *scope* is per-process, not
   distributed. Explicitly documented as a known limitation that would need
   a Redis-backed implementation for a true multi-instance deployment.
   *(full reasoning: `app/validation.py` `TokenBucketRateLimiter` docstring)*
