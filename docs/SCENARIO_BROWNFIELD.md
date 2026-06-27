# Scenario 2: Brownfield — Adding Analytics, Caching, and Reliability to the Existing System

## 1. Requirement Understanding

**Original requirement:** "...with core APIs, analytics, and reliability
features." Having built the core shorten/redirect flow (Greenfield scenario),
this scenario extends that existing codebase rather than building from
scratch — a brownfield change.

**Normalization:** Three additions to the existing system:
1. Click analytics (capture + retrieval)
2. A caching layer on the hot redirect path
3. Reliability hardening: rate limiting, input validation, graceful
   degradation on cache failure

## 2. Codebase Reasoning (Impact Analysis)

Before writing any code, I traced which existing modules each addition would
touch:

| Addition | Impacted module(s) | Why |
|---|---|---|
| Click analytics | `db.py` (new `ClickEventRepository` + `click_events` table), `services.py` (`AnalyticsService`, new), `api.py` (`resolve()` route — must now also call `record_click()`) | The redirect endpoint is the only place a "click" actually happens, so it's the only call site that needs a new side-effect added. This is a genuinely brownfield change to existing, working code — not a new isolated feature. |
| Caching | `services.py` (`ShortenerService.resolve()` — wrap the DB lookup in `cache_aside()`), new `cache.py` module | The resolve path already existed; this wraps it rather than replacing it. Risk: must not change resolve()'s external behavior/return type, or the existing redirect tests from the Greenfield scenario would break. |
| Rate limiting | `api.py` (`shorten()` route only — analytics/redirect reads are not rate-limited, only the write-heavy shorten endpoint) | Deliberately scoped to the endpoint most exposed to abuse (anyone can call shorten anonymously; redirects are normal traffic). |

**Regression risk identified and mitigated:** Adding the cache layer wraps an
existing, already-tested code path (`resolve()`). I explicitly re-ran the
full Greenfield-scenario test suite after this change to confirm nothing
regressed — this is recorded as a validation step, not assumed safe.

## 3. AI-Assisted Execution

**What AI accelerated:**
- The `InProcessLRUCache` implementation skeleton (OrderedDict-based LRU)
- An initial set of test cases for cache hit/miss/expiry behavior
- A first draft of the rate limiter using a token-bucket algorithm

**A specific AI-suggested test I kept (with reasoning):**
When asked to generate edge-case tests for the rate limiter, Claude proposed
a test for "different clients have independent limits" — verifying that
client A's rate limit consumption doesn't affect client B. I had not
explicitly thought to test this in my own task list, but it directly
validates a correctness property the design *requires* (per-key buckets,
not a single global bucket) and so I kept it. This is recorded in
`AI_INTERACTION_LOG.md`.

**What I rejected:**
The AI's first draft of the cache-aside helper did not handle the case where
the cache backend itself throws an exception (e.g., simulating Redis being
down) — it would have let that exception propagate and crash the redirect
request. I explicitly added a try/except with fallback-to-loader behavior,
because letting a caching *optimization* take down the *core redirect
functionality* is a reliability anti-pattern I was not willing to accept.
This is one of the most important corrections in the whole project — see
`AI_INTERACTION_LOG.md` for the full before/after.

## 4. A Real Bug Found During This Phase

While running the integration test suite, I discovered that the original
single-module-level-singleton design for the Flask app caused tests to
"pollute" each other: the rate limiter was a single shared object for the
whole test process, so early tests consumed the quota that later, unrelated
tests then ran into and failed against. I refactored `api.py` from
module-level globals to a `create_app()` factory function so each test (and,
correctly, each real server process) gets its own isolated state. **This is
a real engineering correction made mid-project, not a hypothetical** — see
the dedicated note in `api.py`'s module docstring and the corresponding entry
in `AI_INTERACTION_LOG.md`.

## 5. Validation

- 10 unit tests for the cache layer (hit/miss, TTL expiry, LRU eviction order,
  failure-degradation behavior).
- 1 integration test (`test_rate_limit_blocks_after_threshold`) driving 21
  requests from a simulated single client and confirming the 21st is blocked
  with a 429.
- Re-ran the full pre-existing test suite from the Greenfield scenario after
  this change — all continued to pass, confirming no regression.
- Manual `curl` testing against a live server instance for the cache-backed
  redirect path.

## 6. Risks, Trade-offs Documented at This Stage

- **Rate limiter scope**: correct algorithm, but per-process — not safe for a
  true multi-instance deployment without a Redis-backed implementation.
  Explicitly documented, not hidden.
- **Synchronous analytics writes**: a click event write happens inline on the
  redirect request path. Under very high load this adds latency to every
  redirect. An async/queued write (e.g., via a background worker or message
  queue) would be the production-scale answer; flagged as a future
  improvement in the Final Engineering Summary rather than implemented here,
  given the assignment's time-box.
