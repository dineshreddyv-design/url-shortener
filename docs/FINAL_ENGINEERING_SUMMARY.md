# Final Engineering Summary — URL Shortener

## 1. Plan & Rationale

**Problem normalization:** Build a URL shortener with three capability
layers: (a) core shorten/redirect, (b) analytics, (c) reliability features —
covering greenfield, brownfield, and ambiguous-requirement engineering
situations, with disciplined, traceable AI-assisted execution throughout.

**Tech stack and why:** Python + Flask + SQLite, with an in-process
cache-aside layer in place of Redis. This is a **documented substitution**
from an originally-planned Java/Spring Boot/Postgres/Redis stack, made
because the development environment had no network access to resolve Maven/
Gradle dependencies or provision Postgres/Redis servers. The substitution
preserves every architectural pattern (repository pattern for persistence,
cache-aside with a swappable backend interface, the same API contract) so
the engineering reasoning transfers directly to the originally-planned stack.
This trade-off is treated as a first-class engineering decision, not a
hidden shortcut — see `ARCHITECTURE.md` for the full comparison table.

**Decomposition approach:** Each of the three required scenarios
(greenfield/brownfield/ambiguous) was planned as its own dependency-ordered
task list before implementation began, documented in full in their
respective `SCENARIO_*.md` files.

## 2. Artifacts Produced

- ✅ Working prototype — runs end-to-end via `python3 -m app.api`, verified
  with both the automated test suite and manual `curl` testing against a
  live server process.
- ✅ Architecture overview (`docs/ARCHITECTURE.md`)
- ✅ Three scenario write-ups: greenfield, brownfield, ambiguous
  (`docs/SCENARIO_*.md`)
- ✅ AI Interaction Log with specific accept/reject decisions and rationale
  (`docs/AI_INTERACTION_LOG.md`)
- ✅ 67 automated tests (47 unit, 20 integration), all passing
- ✅ Setup instructions (`README.md`), verified by running them fresh

## 3. Risks, Trade-offs, and Validation

| Risk | Decision / Mitigation |
|---|---|
| Sequential short codes are guessable | Accepted trade-off for a general-purpose (non-security-sensitive) shortener. Documented in `shortcode.py`. |
| Rate limiter is per-process, not distributed | Documented limitation. Algorithm (token bucket) is correct; scope would need a Redis-backed implementation for multi-instance deployment. |
| Synchronous analytics writes add latency to the redirect path | Accepted for this scope; async/queued writes flagged as the production-scale improvement. |
| Cache backend failure could break redirects | Mitigated — `cache_aside()` explicitly catches exceptions and falls through to the database; covered by a dedicated test with a deliberately broken mock cache. |
| Open redirect / SSRF via the shorten endpoint | Mitigated — scheme allow-list (http/https only) and private/loopback/link-local IP blocking, including the AWS metadata endpoint. Covered by 9 dedicated security tests. |
| Concurrent identical-URL shorten requests could race | Tested explicitly (`test_concurrent_shortens_of_same_url_do_not_create_duplicates`) under SQLite; documented as a known limitation that a unique constraint + retry, or Postgres-level transaction isolation, would fully close in production. |

**Validation performed:**
- 67/67 automated tests passing (run via `python3 -m unittest discover -s tests`)
- Manual end-to-end verification via `curl` against a live running server
  (not just the in-process test client)
- Setup instructions in `README.md` were followed fresh, exactly as written,
  to confirm they work without hidden steps
- **Cross-platform validation**: the test suite was also run on Windows
  (not just the Linux development environment), which surfaced and led to
  the fix of a real SQLite file-locking bug in test cleanup — see
  `AI_INTERACTION_LOG.md` for the full diagnosis and fix. This is exactly
  the kind of validation gap a single-environment dev/test loop would have
  missed entirely.

## 4. Assumptions

- This is a general-purpose link shortener, not a capability-URL system, so
  sequentially-guessable short codes are an acceptable trade-off.
- "Analytics" (per the ambiguous-scenario reasoning) means per-link click
  detail plus aggregate cross-link statistics — not full marketing analytics
  (geography, device breakdown), which would require an external service.
- Re-shortening an already-shortened URL should be idempotent (return the
  existing code) unless a custom alias is explicitly requested.
- A 20-requests-per-60-seconds rate limit on the shorten endpoint is a
  reasonable demo default, not a production-tuned value (would be set with
  real traffic data and security/platform team input in practice).

## 5. Limitations (Stated Honestly)

- **Not horizontally scalable as-is**: the in-process cache and rate limiter
  would not behave correctly across multiple server instances without
  swapping to Redis-backed implementations (the seams for this swap exist
  and are documented, but the swap itself was not implemented in this
  sandboxed environment).
- **No malicious-URL reputation checking** (e.g., phishing/malware URL
  blocklist) — would require an external API, explicitly out of scope for
  this exercise's time-box.
- **No load/performance testing performed** — functional correctness and
  security validation were prioritized over performance benchmarking given
  the assignment's time constraints.
- **SQLite, not the originally-planned PostgreSQL** — adequate for this
  prototype's scale and a documented, reasoned substitution, but a real
  production deployment would use Postgres as originally planned.
- **Analytics writes are synchronous** — acceptable at prototype scale, would
  need to move to an async/queued write path under production load.

## 6. AI Usage Reflection

AI assistance (Claude) was used throughout — for boilerplate generation,
edge-case test enumeration, and notably for accelerated root-cause diagnosis
of a real bug found during testing (module-level state pollution across
tests). The pattern that emerged: AI was highly effective for breadth and
speed on well-specified sub-problems, and required active human correction
at every point where a subtle correctness, security, or reliability property
was actually at stake (a hash-stability bug, a failure-handling gap, a
test-flakiness risk, and the shared-state bug). Every such correction is
individually documented with rationale in `AI_INTERACTION_LOG.md`, rather
than summarized away.

If I were scaling this discipline to a team, the operating model would be:
AI handles the first draft and the breadth of edge-case coverage; the
engineer's explicit, reviewable judgment is applied at every point of real
risk — exactly the model demonstrated end-to-end in this submission.
