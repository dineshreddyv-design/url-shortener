"""
api.py — HTTP layer. Thin controllers: parse request, call service, format
response. All business logic lives in services.py so it can be unit-tested
without an HTTP server.

BUG FOUND AND FIXED DURING TESTING (documented per requirement #4 —
traceability of engineering decisions, including self-corrections):
The first version of this module constructed the cache, repositories, and
rate limiter as MODULE-LEVEL singletons. That works fine for a single running
server process, but it silently broke the integration test suite: every
test in the same process shared the same rate limiter and cache instance,
so tests that ran early in the suite consumed the rate limit's quota for
every later test, causing unrelated tests to fail with 429s.

This is a real and instructive bug class — "test pollution via shared global
state" — and the fix is to make all stateful objects request-scoped per
Flask app instance via a factory function (create_app), rather than module
globals. Production code now creates a fresh app (with fresh cache/limiter/
repos) per call to create_app(), and the test suite's create_app(db_path=...)
calls get fully isolated state. The __main__ block creates exactly one app
instance for the real running server, which is the correct production
behavior (a single shared rate limiter and cache for the life of the process).
"""

import logging
import time

from flask import Flask, request, jsonify, redirect

from .cache import InProcessLRUCache
from .db import init_db, UrlRepository, ClickEventRepository
from .services import ShortenerService, AnalyticsService, ShortenerError
from .validation import TokenBucketRateLimiter

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("url-shortener")


def create_app(db_path: str = None, reset_db: bool = False,
                rate_limit_max: int = 20, rate_limit_window: int = 60):
    """Factory function. Each call produces a fully independent app with its
    own cache, repositories, and rate limiter — no shared global state between
    separate create_app() calls. This is what makes the test suite reliable:
    every test class gets a clean slate instead of fighting over shared
    singletons left over from a previous test or a previous run."""

    if db_path:
        from . import db as db_module
        db_module.DB_PATH = db_path
    init_db(reset=reset_db)

    app = Flask(__name__)

    # --- Wiring: constructed fresh per app instance, not at module import time ---
    cache = InProcessLRUCache(max_size=10_000)
    url_repo = UrlRepository()
    click_repo = ClickEventRepository()
    shortener = ShortenerService(url_repo, cache, cache_ttl_seconds=300)
    analytics = AnalyticsService(click_repo, url_repo)

    # Rate limiter: configurable for tests; production default is 20 req/60s
    # per client IP. DECISION: chosen as a reasonable default for a demo; in
    # production this would be reviewed with the security/platform team, and
    # backed by Redis for multi-instance consistency (see validation.py
    # docstring on TokenBucketRateLimiter for the full trade-off discussion).
    rate_limiter = TokenBucketRateLimiter(max_requests=rate_limit_max, window_seconds=rate_limit_window)

    @app.before_request
    def log_request():
        request.start_time = time.time()

    @app.after_request
    def log_response(response):
        duration_ms = (time.time() - getattr(request, "start_time", time.time())) * 1000
        logger.info(
            "%s %s -> %s (%.1fms)",
            request.method, request.path, response.status_code, duration_ms,
        )
        return response

    @app.errorhandler(ShortenerError)
    def handle_shortener_error(err: ShortenerError):
        return jsonify({"error": err.message}), err.status_code

    @app.errorhandler(404)
    def handle_not_found(err):
        return jsonify({"error": "Resource not found."}), 404

    @app.errorhandler(Exception)
    def handle_unexpected(err):
        # SECURITY DECISION: never leak internal exception details/stack traces
        # to the client. Log full detail server-side, return a generic message.
        logger.exception("Unhandled exception")
        return jsonify({"error": "An internal error occurred."}), 500

    def _client_key() -> str:
        """Rate-limit key. Uses X-Forwarded-For if present (common behind a
        proxy/load balancer) else falls back to the direct remote address."""
        return request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")

    @app.route("/api/v1/shorten", methods=["POST"])
    def shorten():
        if not rate_limiter.is_allowed(_client_key()):
            return jsonify({
                "error": "Rate limit exceeded. Please try again later.",
                "remaining": rate_limiter.remaining(_client_key()),
            }), 429

        body = request.get_json(silent=True)
        if not body:
            return jsonify({"error": "Request body must be valid JSON."}), 400

        long_url = body.get("url")
        custom_alias = body.get("custom_alias")
        ttl_seconds = body.get("ttl_seconds")

        if ttl_seconds is not None:
            try:
                ttl_seconds = int(ttl_seconds)
                if ttl_seconds <= 0:
                    return jsonify({"error": "ttl_seconds must be a positive integer."}), 400
            except (TypeError, ValueError):
                return jsonify({"error": "ttl_seconds must be a positive integer."}), 400

        record = shortener.shorten(long_url, custom_alias=custom_alias, ttl_seconds=ttl_seconds)

        base_url = request.host_url.rstrip("/")
        return jsonify({
            "short_code": record.short_code,
            "short_url": f"{base_url}/{record.short_code}",
            "long_url": record.long_url,
            "expires_at": record.expires_at,
        }), 201

    @app.route("/<short_code>", methods=["GET"])
    def resolve(short_code):
        record = shortener.resolve(short_code)

        analytics.record_click(
            short_code,
            referrer=request.headers.get("Referer"),
            user_agent=request.headers.get("User-Agent"),
        )

        return redirect(record.long_url, code=302)

    @app.route("/api/v1/analytics/top", methods=["GET"])
    def top_links():
        """Ambiguous-requirement scenario endpoint — see services.py
        AnalyticsService.get_top_links docstring. Registered BEFORE the
        parameterized /analytics/<short_code> route below — Flask matches
        routes in registration order for equal-specificity paths, and
        '/top' must not be swallowed by the '<short_code>' wildcard."""
        n = request.args.get("n", default=10, type=int)
        n = max(1, min(n, 100))  # clamp to a sane range — basic input hardening
        return jsonify({"top_links": analytics.get_top_links(n)}), 200

    @app.route("/api/v1/analytics/<short_code>", methods=["GET"])
    def get_analytics(short_code):
        stats = analytics.get_stats(short_code)
        return jsonify(stats), 200

    @app.route("/api/v1/<short_code>", methods=["DELETE"])
    def deactivate(short_code):
        success = shortener.deactivate(short_code)
        if not success:
            return jsonify({"error": "Short URL not found."}), 404
        return jsonify({"message": f"'{short_code}' has been deactivated."}), 200

    @app.route("/api/v1/health", methods=["GET"])
    def health():
        """Reliability requirement: a real health check, not just a static 200
        — it verifies the DB connection is actually usable and reports cache
        stats, which is what an on-call engineer or load balancer health
        probe needs."""
        try:
            url_repo.exists("__healthcheck__")
            db_ok = True
        except Exception:
            db_ok = False

        return jsonify({
            "status": "ok" if db_ok else "degraded",
            "db": "ok" if db_ok else "unreachable",
            "cache_stats": cache.stats(),
        }), 200 if db_ok else 503

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="0.0.0.0", port=5000, debug=False)

