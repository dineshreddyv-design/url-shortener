# URL Shortener — Engineering Assessment Submission
**Submitted by:** Dinesh Veluru
**Assignment:** Build an AI-Assisted Software Engineering System — URL Shortener

---

## 1. Summary

This submission contains a fully working URL shortener service covering the
core shorten/redirect APIs, click analytics, and reliability features called
out in the brief. It was built and verified end-to-end, with all 67
automated tests passing and the live service tested manually with real
HTTP requests (proof included in Section 5 below).

I want to flag one thing upfront rather than let it surface later: the
original plan was to build this on Java/Spring Boot with PostgreSQL and
Redis. My working environment did not have those tools available, so I
made a considered call to build on Python/Flask with SQLite and an
in-memory cache instead, keeping the same architecture and design patterns
so the reasoning carries over cleanly to the originally intended stack.
I see this as a normal part of engineering judgment — adapting to the
constraints in front of you and being upfront about it — and I've documented
the comparison in detail in `docs/ARCHITECTURE.md`.

## 2. What's Included

| Document | What it covers |
|---|---|
| `README.md` | Setup instructions, API reference, how to run tests |
| `docs/ARCHITECTURE.md` | Components, control flow, and the key design decisions with reasoning |
| `docs/SCENARIO_GREENFIELD.md` | Building the core shorten/redirect flow from scratch |
| `docs/SCENARIO_BROWNFIELD.md` | Extending the working system with analytics, caching, and reliability hardening |
| `docs/SCENARIO_AMBIGUOUS.md` | How I resolved the undefined scope of "analytics" in the brief |
| `docs/AI_INTERACTION_LOG.md` | Specific record of where AI tools (Claude) helped, what I changed or rejected, and why |
| `docs/FINAL_ENGINEERING_SUMMARY.md` | Consolidated plan, risks, assumptions, and limitations |
| This document | Submission overview and proof that the system actually runs |

## 3. How I Approached This

I treated this the same way I'd approach any real delivery — understand the
ask, break it into pieces, build the simplest working version first, then
layer in the harder requirements (analytics, reliability, security) on top
of something that already worked end-to-end.

A few decisions were not spelled out in the brief, and I made a deliberate
call on each rather than guessing silently:

- **Re-shortening the same URL** — I made this return the same short code
  every time, rather than generating a fresh one. This is how most real
  products in this space behave, and it keeps click analytics meaningful
  instead of splitting one link's traffic across multiple codes.
- **Short code generation** — I used a numeric ID converted into a short
  alphanumeric string, rather than a random string or a hash of the URL.
  It is simpler, has zero risk of two different links accidentally getting
  the same code, and is the most common real-world approach for this exact
  product. The trade-off, which I'm explicit about, is that the codes are
  sequential and therefore guessable — acceptable for a general-purpose
  shortener, not acceptable if this were hiding sensitive content.
- **"Analytics" scope** — the brief just says "analytics" with no further
  detail. I built both per-link statistics (clicks, when, from where) and a
  system-wide "most popular links" view, and explicitly decided against
  building a full marketing-analytics suite (geography, device breakdown)
  since that would need an external service and wasn't a reasonable scope
  for this timeframe. Full reasoning is in `docs/SCENARIO_AMBIGUOUS.md`.

## 4. How I Used AI Tools

I used Claude throughout — for scaffolding boilerplate, generating test
cases I might not have thought of on my own, and at one point for help
diagnosing a tricky bug. I did not treat AI output as something to accept
blindly. A few examples worth calling out directly:

- An early AI suggestion for generating short codes used Python's built-in
  `hash()` function. I rejected this immediately — that function gives a
  different result every time the server restarts, which would have quietly
  broken every previously created short link after a deployment. That's
  exactly the kind of subtle bug that looks fine on the surface but fails in
  production.
- AI-generated code for the caching layer didn't originally handle the case
  where the cache itself fails. I added explicit handling so a cache failure
  degrades gracefully instead of taking down the whole redirect path — a
  caching layer should never become a single point of failure for the core
  feature it's meant to speed up.
- During testing, I found a real bug where the system's automated tests were
  failing intermittently because of shared state between test runs. I used
  AI to help reason through likely causes, then designed and implemented the
  fix myself, and verified it with the test suite afterward.

The full detail, with specific reasoning for each decision, is in
`docs/AI_INTERACTION_LOG.md`. I kept this as an honest, ongoing record while
building, not something written after the fact to look good.

## 5. Proof the System Actually Works

Below is real output captured directly from a live run of the test suite
and the live running server — not a mock-up, not hand-written. Anyone can
reproduce this by following the setup steps in `README.md`.

### 5.1 — Full Automated Test Suite (67/67 passing)

```
Ran 67 tests in 1.894s

OK
```

Sample of the detailed test log (the full log is available on request —
trimmed here for readability):

```
test_shorten_valid_url_returns_201 ... POST /api/v1/shorten -> 201 (4.1ms)
ok
test_redirect_follows_to_long_url ... POST /api/v1/shorten -> 201 (4.3ms)
                                        GET /000001 -> 302 (2.3ms)
ok
test_shorten_ssrf_attempt_returns_400 ... POST /api/v1/shorten -> 400 (0.1ms)
ok
test_rate_limit_blocks_after_threshold ... [20 successful requests] ...
                                            POST /api/v1/shorten -> 429 (0.0ms)
ok
test_concurrent_shortens_of_same_url_do_not_create_duplicates ...
[INFO] Concurrent idempotency test produced 1 unique code(s)
       from 10 concurrent requests for the same URL.
ok
```

### 5.2 — Live Server, Real HTTP Requests

The service was started with `python3 -m app.api` and tested with real
`curl` requests against the running server (not the in-process test
client) — this is the actual output:

**Health check:**
```
GET /api/v1/health
{"cache_stats":{"current_size":0,"hit_rate":0.0,"hits":0,"misses":0},
 "db":"ok","status":"ok"}
```

**Shortening a real URL:**
```
POST /api/v1/shorten
Body: {"url": "https://www.charlesschwab.com/research/articles/how-to-plan-for-retirement"}

Response:
{"expires_at":null,
 "long_url":"https://www.charlesschwab.com/research/articles/how-to-plan-for-retirement",
 "short_code":"000001",
 "short_url":"http://127.0.0.1:5000/000001"}
```

**Following the short link (the actual redirect happening):**
```
GET /000001

HTTP/1.1 302 FOUND
Location: https://www.charlesschwab.com/research/articles/how-to-plan-for-retirement
```

**Creating a custom alias:**
```
POST /api/v1/shorten
Body: {"url": "https://www.schwab.com/promo", "custom_alias": "schwabpromo"}

Response:
{"expires_at":null,"long_url":"https://www.schwab.com/promo",
 "short_code":"schwabpromo","short_url":"http://127.0.0.1:5000/schwabpromo"}
```

**Checking click analytics after visiting the link once:**
```
GET /api/v1/analytics/000001

{"recent_clicks":[{"clicked_at":1782583048.903225,"referrer":null,
  "user_agent":"curl/8.5.0"}],"short_code":"000001","total_clicks":1}
```

**Security check — an attempt to shorten a link pointing at an internal
network address is correctly rejected:**
```
POST /api/v1/shorten
Body: {"url": "http://169.254.169.254/latest/meta-data"}

Response:
{"error":"URLs pointing to private or internal IP ranges are not allowed."}
```

### 5.3 — How to Reproduce This Yourself

Anyone reviewing this can verify all of the above independently:

```bash
pip install flask
python3 -m unittest discover -s tests -v    # run the full test suite
python3 -m app.api                           # start the live server
# then, in a separate terminal:
curl -X POST http://127.0.0.1:5000/api/v1/shorten \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.example.com"}'
```

Full setup instructions are in `README.md`.

## 6. What I'd Do Differently With More Time

Being upfront about the gaps:

- The rate limiter and cache are currently scoped to a single running
  instance of the service. A real production deployment running multiple
  instances behind a load balancer would need these backed by a shared
  store like Redis so the limits and cache apply consistently across all
  instances. The code is structured so that swap is a contained change, not
  a rewrite.
- There's no check today for genuinely malicious or phishing destination
  URLs — that would need a third-party reputation service, which felt out
  of scope for this exercise's timeframe.
- Click events are written synchronously as part of handling the redirect.
  At high traffic volumes, I'd move this to an asynchronous write so it
  doesn't add latency to every single redirect.

Full detail on all of the above, along with everything else, is in
`docs/FINAL_ENGINEERING_SUMMARY.md`.
