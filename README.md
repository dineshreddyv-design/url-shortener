# URL Shortener — AI-Assisted Engineering Assessment

A working URL shortener service with core APIs, click analytics, and reliability
features, built per the take-home assignment brief. Implemented in Python
(Flask + SQLite) — see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the
documented reasoning behind this stack choice, including an explicit,
defended substitution from the originally-planned Java/Spring Boot/Postgres/
Redis stack.

## Quick Start

**Requirements:** Python 3.10+ (no other dependencies — this project
deliberately uses only the Python standard library plus Flask, to keep setup
friction at zero).

```bash
# 1. Install the one dependency
pip install flask

# 2. Run the test suite (67 tests, should all pass)
cd url-shortener
python3 -m unittest discover -s tests -v

# 3. Run the server
python3 -m app.api
# Server starts on http://0.0.0.0:5000

# 4. Try it out
curl -X POST http://127.0.0.1:5000/api/v1/shorten \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.example.com/some/long/path"}'

# Response:
# {"short_code":"000001","short_url":"http://127.0.0.1:5000/000001", ...}

curl -i http://127.0.0.1:5000/000001
# Returns a 302 redirect to the original URL

curl http://127.0.0.1:5000/api/v1/analytics/000001
# {"short_code":"000001","total_clicks":1, ...}
```

## API Reference

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/v1/shorten` | Create a short URL. Body: `{"url": "...", "custom_alias": "optional", "ttl_seconds": optional}` |
| `GET` | `/{short_code}` | Redirect to the original URL (302). Records a click event. |
| `GET` | `/api/v1/analytics/{short_code}` | Per-link click stats. |
| `GET` | `/api/v1/analytics/top?n=10` | Aggregate top-N most-clicked links (see ambiguous-scenario doc). |
| `DELETE` | `/api/v1/{short_code}` | Deactivate a short URL. |
| `GET` | `/api/v1/health` | Health check — verifies DB connectivity, reports cache stats. |

## Project Structure

```
url-shortener/
├── app/
│   ├── api.py          # Flask routes (thin controllers)
│   ├── services.py     # Business logic (ShortenerService, AnalyticsService)
│   ├── db.py            # Persistence layer (SQLite repositories)
│   ├── cache.py          # Cache-aside layer (in-process LRU, Redis-swappable)
│   ├── shortcode.py     # Base62 short-code generation
│   └── validation.py    # URL validation, SSRF defense, rate limiting
├── tests/
│   ├── test_shortcode.py     # 14 unit tests
│   ├── test_validation.py    # 23 unit tests
│   ├── test_cache.py         # 10 unit tests
│   └── test_integration.py   # 20 integration tests
└── docs/
    ├── ARCHITECTURE.md
    ├── SCENARIO_GREENFIELD.md
    ├── SCENARIO_BROWNFIELD.md
    ├── SCENARIO_AMBIGUOUS.md
    ├── AI_INTERACTION_LOG.md
    └── FINAL_ENGINEERING_SUMMARY.md
```

## Testing Approach

67 tests total, all passing:
- **Unit tests** (47): short-code generation/encoding correctness and
  collision-freedom, URL validation security checks (SSRF, scheme blocking),
  rate limiter behavior, cache TTL/LRU/failure-degradation behavior.
- **Integration tests** (20): full HTTP request/response cycles through Flask's
  test client — shorten, redirect, analytics, rate limiting, health, and a
  concurrency edge case for the idempotency decision.

Run with: `python3 -m unittest discover -s tests -v`

## Known Limitations

See [`docs/FINAL_ENGINEERING_SUMMARY.md`](docs/FINAL_ENGINEERING_SUMMARY.md)
for the full, honest list. Headline items:
- In-memory rate limiter and cache are per-process, not distributed (documented
  trade-off — see ARCHITECTURE.md)
- No malicious-URL reputation checking (would require an external API,
  out of scope for this time-box)
- SQLite under heavy true concurrency can permit rare duplicate inserts for
  the idempotency path — documented and tested explicitly, not hidden
