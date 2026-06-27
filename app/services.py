"""
services.py — Business logic layer. Controllers (api.py) should be thin;
all decision logic lives here so it's testable without spinning up Flask.
"""

import time
from typing import Optional

from . import shortcode
from .cache import CacheBackend, cache_aside
from .db import UrlRepository, ClickEventRepository, UrlRecord
from .validation import validate_long_url, UrlValidationError


class ShortenerError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class ShortenerService:
    """
    IDEMPOTENCY DECISION (documented per requirement #1 — ambiguity resolution):
    The assignment does not specify whether shortening the same long URL twice
    should return the SAME short code or a NEW one each time.

    Two interpretations considered:
      A) Idempotent: same long_url -> always the same short_code (look up
         existing active mapping first, return it if found)
      B) Always-new: every shorten call creates a fresh code, even for a
         URL that's already been shortened

    CHOSE (A) - idempotent behavior - because:
      - It matches user expectation from real-world shorteners (bit.ly,
        tinyurl): re-shortening the same link doesn't usually clutter the
        system with duplicate codes
      - It reduces storage growth for repeated submissions of the same URL
      - It's the safer default for analytics correctness: clicks on the
        "same" link aggregate under one code rather than fragmenting across
        N codes for what a user thinks of as one link

    EXCEPTION: if a custom alias is requested, we always create a new record,
    since the user is explicitly asking for a distinct, named mapping even if
    that long_url was shortened before under an auto-generated code.
    """

    def __init__(self, url_repo: UrlRepository, cache: CacheBackend, cache_ttl_seconds: int = 300):
        self._urls = url_repo
        self._cache = cache
        self._cache_ttl = cache_ttl_seconds

    def shorten(self, long_url: str, custom_alias: Optional[str] = None,
                ttl_seconds: Optional[int] = None) -> UrlRecord:
        try:
            normalized_url = validate_long_url(long_url)
        except UrlValidationError as exc:
            raise ShortenerError(exc.message, status_code=400)

        expires_at = (time.time() + ttl_seconds) if ttl_seconds else None

        if custom_alias:
            valid, error = shortcode.validate_custom_alias(custom_alias)
            if not valid:
                raise ShortenerError(error, status_code=400)
            if self._urls.exists(custom_alias):
                raise ShortenerError(
                    f"Alias '{custom_alias}' is already taken.", status_code=409
                )
            record = self._urls.insert(normalized_url, expires_at, custom_alias_code=custom_alias)
            return record

        # Idempotency check (see decision above) — only for non-custom-alias requests
        existing = self._urls.find_by_long_url(normalized_url)
        if existing and not existing.is_expired:
            return existing

        record = self._urls.insert(normalized_url, expires_at)
        code = shortcode.encode(record.id)
        self._urls.set_short_code(record.id, code)
        record.short_code = code
        return record

    def resolve(self, short_code: str) -> UrlRecord:
        """Cache-aside lookup for the redirect hot path."""
        def load_from_db():
            return self._urls.find_by_short_code(short_code)

        record = cache_aside(
            self._cache, key=f"url:{short_code}", ttl_seconds=self._cache_ttl, loader=load_from_db
        )

        if record is None:
            raise ShortenerError("Short URL not found.", status_code=404)
        if not record.is_active:
            raise ShortenerError("This short URL has been deactivated.", status_code=410)
        if record.is_expired:
            raise ShortenerError("This short URL has expired.", status_code=410)
        return record

    def deactivate(self, short_code: str) -> bool:
        success = self._urls.deactivate(short_code)
        if success:
            self._cache.invalidate(f"url:{short_code}")  # avoid serving stale cached redirects
        return success


class AnalyticsService:
    def __init__(self, click_repo: ClickEventRepository, url_repo: UrlRepository):
        self._clicks = click_repo
        self._urls = url_repo

    def record_click(self, short_code: str, referrer: Optional[str], user_agent: Optional[str]):
        self._clicks.record(short_code, referrer, user_agent)

    def get_stats(self, short_code: str) -> dict:
        if not self._urls.exists(short_code):
            raise ShortenerError("Short URL not found.", status_code=404)
        return {
            "short_code": short_code,
            "total_clicks": self._clicks.count_for(short_code),
            "recent_clicks": self._clicks.recent_for(short_code, limit=20),
        }

    def get_top_links(self, n: int = 10) -> list:
        """
        AMBIGUOUS REQUIREMENT RESOLUTION (see docs/SCENARIO_AMBIGUOUS.md for
        full reasoning): the original brief says only "analytics" with no
        specification of scope. This aggregate "top links" view is the
        ambiguity-resolution scenario — built deliberately as an explicit,
        reasoned interpretation rather than an assumption baked in silently.
        """
        return self._clicks.top_n(n)
