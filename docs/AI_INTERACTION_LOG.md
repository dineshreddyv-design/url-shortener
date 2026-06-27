# AI Interaction Log

This log records specific AI-assisted engineering decisions across the
project: what was asked, what was generated, what was accepted, modified, or
rejected, and why. This is maintained as a real record of what happened
during development, not reconstructed after the fact.

**Tools used:** Claude (primary), used for code generation, test case
brainstorming, and design discussion throughout.

**Secure usage note:** No proprietary business logic, customer data, or
sensitive context was included in any prompt — all prompts were scoped to
the specific, generic technical problem at hand (e.g., "generate a Base62
encoder," not broader business context). In a real enterprise deployment of
this discipline, the same principle would apply at team scale: enterprise-
licensed AI tooling only, a documented policy on what categories of code are
appropriate for AI assistance, and no customer or proprietary data in prompts.

---

### [Greenfield / Task 3] Short-code generation

**Prompt intent:** Generate a Base62 encoder/decoder for converting database
auto-increment integer IDs into short alphanumeric codes.
**Constraints given:** Must be collision-free for sequential integer IDs, no
external dependencies, must handle IDs up to at least the billions.

**AI output:** A working `encode()`/`decode()` pair using a 62-character
alphabet.

**Action taken: ACCEPTED with modification.**
**Rationale:** The generated `encode()` did not pad short codes to a uniform
minimum length — `encode(1)` produced `"1"` rather than a consistent
`"000001"`. I added the padding logic. Uniform-length codes are a deliberate
product/UX decision (a real shortener's codes look intentional, not
inconsistent), so I treated this as my decision to add, not an AI
afterthought to silently accept or silently skip.

**A separate, earlier prompt in this same task: REJECTED entirely.**
In an exploratory prompt, I asked the AI for "a simple way to generate a
short code from a URL," without yet having decided on the Base62-of-PK
strategy. It suggested using Python's built-in `hash()` function on the URL
string. I rejected this immediately on review: `hash()` in Python is
randomized per-process by default (a deliberate security feature, PYTHONHASHSEED),
meaning the same URL would hash to a *different* value every time the server
restarts — which would silently break every previously issued short code
across a server restart. This is a subtle, dangerous correctness bug that
would not be obvious from a quick read of the generated code, and is exactly
the kind of risk that "disciplined prompting with iterative refinement"
is meant to catch.

---

### [Brownfield / Task 6] Cache-aside failure handling

**Prompt intent:** Generate a cache-aside helper function: check cache, on
miss call a loader function, populate cache, return value.

**AI output:** A correct happy-path implementation with no error handling
around the cache backend calls themselves.

**Action taken: REJECTED the initial version, required a revision.**
**Rationale:** The generated version would let an exception from the cache
backend (e.g., a connection failure, which is realistic for a real Redis
deployment) propagate up and fail the entire request — meaning a *caching
optimization* could take down the *core redirect functionality* it was
supposed to only accelerate. I explicitly asked for and verified a revision
that catches exceptions from `cache.get()`/`cache.set()` and falls through to
the loader, logging a warning rather than failing the request. This decision
is documented in the `cache_aside()` docstring in `app/cache.py` and is
covered by a dedicated test (`test_cache_failure_falls_back_to_loader`)
using a deliberately broken mock cache backend.

---

### [Brownfield / Task 7] Rate limiter edge-case tests

**Prompt intent:** Generate unit tests for a token-bucket rate limiter,
covering edge cases I might not think of unprompted.

**AI output:** 5 proposed test cases, including one verifying that
"different clients have independent rate limit buckets."

**Action taken: ACCEPTED 4 of 5, with one important catch.**
**Rationale:** I had not explicitly listed "verify per-key isolation" in my
own task breakdown — I was focused on the single-client threshold behavior.
This AI-proposed test caught a real design requirement (buckets must be
keyed per-client, not global) that my own test plan would have left
unverified. I kept this test because it validates a property the
implementation genuinely needs, not because the AI suggested it.

One of the 5 proposed tests used `time.sleep(60)` to test window expiry at
the real configured 60-second window — I rejected this as written because it
would make the test suite slow and environment-dependent. I rewrote it using
a rate limiter instantiated with a much shorter window (50ms) specifically
for the test, which tests the same expiry *logic* without the real-time cost.

---

### [Process-level / Mid-project] Module-level singleton bug

**Context:** This wasn't a single prompt/response interaction but a
debugging session where I used AI assistance to help diagnose a test
failure pattern (tests failing with unrelated 429 rate-limit errors).

**What happened:** I described the symptom (tests unrelated to rate limiting
were failing with 429s) and asked for likely causes. The AI correctly
identified shared module-level state as the likely culprit and suggested the
factory-function refactor pattern (`create_app()`).

**Action taken: ACCEPTED the diagnosis and the general refactor pattern,
implemented it myself.** This is recorded in detail in `api.py`'s module
docstring and in `SCENARIO_BROWNFIELD.md`. I consider this one of the most
valuable moments of AI assistance in the whole project — not code
generation, but accelerated root-cause diagnosis of a real bug, which is
arguably a higher-value use of AI assistance for a Sr. Manager-level
engineer than boilerplate generation.

---

### [Post-submission / Cross-platform validation] Windows file-lock bug on test cleanup

**Context:** After initial development and testing (Linux), I had the
person I built this for run the test suite on their own Windows machine to
validate the setup instructions actually work end-to-end for someone else,
on a different OS — exactly the kind of validation step requirement #6
("validation and risk control") calls for. It failed immediately with:
`PermissionError: The process cannot access the file because it is being
used by another process` on a temp `.db` file during test teardown.

**Diagnosis:** I used AI assistance to reason through likely causes, since I
couldn't reproduce the failure directly (no Windows machine in my own dev
environment). The diagnosis: SQLite on Windows holds an OS-level file lock
more strictly than on Linux/Mac, where a file can be unlinked while a handle
to it is technically still open. Two compounding issues were identified:
(1) the original `close_all_connections` equivalent only closed the
*current thread's* connection, not connections opened by other threads
during the test (Flask's test client can touch the DB from a different
internal thread); (2) even after `.close()`, a lingering `Cursor` object
not yet garbage-collected can keep Windows' file handle open for a moment.

**Action taken: ACCEPTED the diagnosis, implemented both fixes myself.**
1. `db.py` now tracks every connection opened by any thread in a shared list
   (`_all_connections`) and `close_all_connections()` closes all of them,
   not just the calling thread's.
2. `close_all_connections()` explicitly calls `gc.collect()` after closing,
   to force release of any lingering Windows file handles held by
   not-yet-collected Cursor objects.
3. Added a retry loop (`_safe_unlink`) in the test teardown as a second,
   independent safety net — 5 attempts with a 50ms backoff — so even if a
   lock is held for a brief moment longer than expected, the test doesn't
   fail outright.

**Why this matters for the assignment specifically:** This is a genuine,
real cross-platform reliability bug that only manifested when the code was
run in an environment different from where it was developed and tested —
exactly the kind of risk a Sr. Manager engineering leader is expected to
anticipate and validate for, not just "it works on my machine." It's also a
direct, concrete example of using AI for accelerated diagnosis of an
environment-specific bug I could not personally reproduce, with the actual
fix designed and verified by me before being accepted.



Across this project: AI was highly effective for **boilerplate, test-case
enumeration, and diagnostic reasoning**, and required **active human
correction at every point where a subtle correctness, reliability, or
security property was at stake** (hash stability, failure-mode handling,
test flakiness, shared-state bugs). This pattern — lean on AI for breadth
and speed, apply engineering judgment at every point of real risk — is
exactly the operating model I would establish for a team adopting these
tools at scale, not just for this individual exercise.
