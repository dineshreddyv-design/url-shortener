# Scenario 1: Greenfield — Building the Core Shorten/Redirect Flow

## 1. Requirement Understanding

**Original requirement:** "Build a URL shortener service from scratch with
core APIs."

**Interpretation and normalization:** This breaks into two atomic capabilities
that have a clear dependency order:
1. Given a long URL, produce a short code and persist the mapping.
2. Given a short code, resolve it back to the long URL and redirect.

**Ambiguities identified at this stage (resolved here, fully reasoned in
their own documents):**
- *Short code generation strategy* — not specified. → Resolved: Base62
  encoding of the DB primary key (see `ARCHITECTURE.md` decision #1).
- *What happens if the same URL is shortened twice?* — not specified. →
  Resolved: idempotent by default (see `services.py` docstring).
- *Custom aliases* — not explicitly requested in the brief, but a very common
  real-world feature for this exact product category, and cheap to add given
  the chosen architecture. Included as a reasonable scope addition, clearly
  optional via the API (`custom_alias` field), not a forced requirement.

## 2. Task Decomposition

| # | Task | Depends on |
|---|---|---|
| 1 | Persistence schema (`urls` table) | — |
| 2 | URL validation (scheme, basic shape) | — |
| 3 | Short-code generation (Base62) | Task 1 (needs a row ID to encode) |
| 4 | `ShortenerService.shorten()` — orchestrates 2+3 | Tasks 2, 3 |
| 5 | `POST /api/v1/shorten` endpoint | Task 4 |
| 6 | `ShortenerService.resolve()` | Task 1 |
| 7 | `GET /{code}` redirect endpoint | Task 6 |
| 8 | Unit tests for encode/decode correctness | Task 3 |
| 9 | Integration test for shorten→redirect round trip | Tasks 5, 7 |

## 3. AI-Assisted Execution

**What AI accelerated:**
- Initial Flask route boilerplate (error handlers, JSON response shaping)
- The first draft of the Base62 `encode()`/`decode()` pair
- Test case enumeration for `test_shortcode.py` (edge cases like zero,
  negative numbers, and the exact boundary where code length grows from 6 to
  7 characters at `62^6`)

**What I reviewed and changed:**
- The AI's first draft of `encode()` did not left-pad short codes, so `id=1`
  encoded to `"1"` instead of a uniform-length `"000001"`. I added the padding
  logic myself because uniform-length codes are a deliberate product decision
  (they look more consistent/professional in a real shortener), not just a
  cosmetic afterthought — this is documented as a design choice in the
  module, not left as an unexplained change.
- The AI suggested using Python's built-in `hash()` for short-code generation
  in an early exploratory prompt. I rejected this immediately — `hash()` is
  not guaranteed to be stable across Python process restarts (it's salted by
  default for security reasons), which would silently break every previously
  issued short code on a server restart. This is exactly the kind of subtle
  correctness bug that AI assistance can introduce if accepted without review.

*(See `AI_INTERACTION_LOG.md` for the full prompt-level detail.)*

## 4. Validation

- 7 unit tests on `encode()`/`decode()` covering zero, determinism,
  collision-freedom across 5,000 sequential IDs, and the length-boundary case.
- 1 integration test (`test_redirect_follows_to_long_url`) verifying the full
  HTTP round trip: shorten → 302 redirect → correct `Location` header.
- Manual verification: ran the live Flask dev server and hit it with real
  `curl` requests (not just the test client) to confirm the HTTP layer itself
  behaves correctly end-to-end, not just the in-process test harness.

## 5. Risks Identified at This Stage

- Sequential, guessable short codes (accepted trade-off — documented).
- No protection yet against malicious/abusive URLs — addressed in the
  Brownfield scenario, where validation hardening was added as an iteration
  on this initial greenfield base.
