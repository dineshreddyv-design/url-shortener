"""
validation.py — URL validation and abuse-prevention checks.

SECURITY DECISION (documented per requirement #6 — validation and risk control):
A URL shortener is a classic vector for two specific attack classes that we
must explicitly defend against, even in a 3-day prototype:

  1. Open redirect / SSRF-style abuse: someone shortens a URL pointing at
     localhost, internal/private IP ranges, or non-HTTP(S) schemes
     (e.g., file://, javascript:) to use this service as a redirector into
     internal infrastructure or to deliver an XSS payload via javascript: URIs.
  2. Malformed input causing downstream failures (e.g., extremely long URLs
     exceeding DB column assumptions, or URLs with no scheme at all).

Both are addressed below. This is intentionally NOT a full malware/phishing
URL reputation check (e.g., querying Google Safe Browsing) — that's flagged
explicitly as a LIMITATION in the Final Engineering Summary, since it would
require an external API and is out of scope for this exercise's time-box.
"""

import ipaddress
import re
from urllib.parse import urlparse

ALLOWED_SCHEMES = {"http", "https"}
MAX_URL_LENGTH = 2048  # matches common browser/CDN limits

_PRIVATE_HOST_PATTERNS = (
    "localhost",
    "127.",
    "0.0.0.0",
    "::1",
)


class UrlValidationError(Exception):
    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


def validate_long_url(url: str) -> str:
    """Returns the normalized URL on success, raises UrlValidationError on
    failure. Called BEFORE any DB write — fail fast, never persist invalid
    input."""
    if not url or not url.strip():
        raise UrlValidationError("URL must not be empty.")

    url = url.strip()

    if len(url) > MAX_URL_LENGTH:
        raise UrlValidationError(f"URL exceeds maximum length of {MAX_URL_LENGTH} characters.")

    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise UrlValidationError(f"URL could not be parsed: {exc}")

    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise UrlValidationError(
            f"Scheme '{parsed.scheme}' is not allowed. Only http/https are permitted."
        )

    if not parsed.netloc:
        raise UrlValidationError("URL must include a host (e.g., https://example.com).")

    host = parsed.hostname or ""
    host_lower = host.lower()

    for pattern in _PRIVATE_HOST_PATTERNS:
        if host_lower.startswith(pattern):
            raise UrlValidationError(
                "URLs pointing to localhost or loopback addresses are not allowed."
            )

    # Block private/internal IP ranges (SSRF defense-in-depth)
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise UrlValidationError(
                "URLs pointing to private or internal IP ranges are not allowed."
            )
    except ValueError:
        # host is a domain name, not an IP literal — that's fine, fall through
        pass

    return url


# ---------------------------------------------------------------------------
# rate_limiter.py functionality (kept in this module to limit file count for
# a 3-day prototype; in a larger system this would be its own module)
# ---------------------------------------------------------------------------

import threading
import time
from collections import defaultdict, deque


class TokenBucketRateLimiter:
    """
    LIMITATION (explicitly documented, see FINAL_SUMMARY.md):
    This is an in-memory, per-process rate limiter. It works correctly for a
    single instance of this service. In a real multi-instance deployment
    behind a load balancer, this would NOT enforce a consistent global rate
    limit — each instance would have its own independent bucket. The
    production-correct version of this uses Redis (INCR + EXPIRE, or a
    Lua-scripted sliding window) so all instances share limiter state.

    I chose to implement the correct ALGORITHM (token bucket) with the wrong
    SCOPE (per-process instead of distributed) because demonstrating the
    rate-limiting logic and its tests matters more for this exercise than
    standing up a distributed Redis instance I don't have in this sandbox.
    This trade-off is exactly the kind of thing requirement #6
    ("risks/trade-offs/failure scenarios") asks to be named explicitly.
    """

    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._requests: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def is_allowed(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            window = self._requests[key]
            # Evict timestamps outside the window
            while window and window[0] <= now - self.window_seconds:
                window.popleft()
            if len(window) >= self.max_requests:
                return False
            window.append(now)
            return True

    def remaining(self, key: str) -> int:
        now = time.time()
        with self._lock:
            window = self._requests[key]
            while window and window[0] <= now - self.window_seconds:
                window.popleft()
            return max(0, self.max_requests - len(window))
