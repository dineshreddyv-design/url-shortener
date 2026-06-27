import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.validation import validate_long_url, UrlValidationError, TokenBucketRateLimiter


class TestUrlValidation(unittest.TestCase):
    def test_valid_https_url_accepted(self):
        url = validate_long_url("https://www.example.com/path?query=1")
        self.assertEqual(url, "https://www.example.com/path?query=1")

    def test_valid_http_url_accepted(self):
        url = validate_long_url("http://example.com")
        self.assertEqual(url, "http://example.com")

    def test_empty_url_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("")

    def test_whitespace_only_url_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("   ")

    def test_url_without_scheme_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("www.example.com")

    def test_javascript_scheme_rejected(self):
        """Security: javascript: URIs are a classic XSS vector if a redirector
        ever echoes them into an href without re-validation downstream."""
        with self.assertRaises(UrlValidationError):
            validate_long_url("javascript:alert(document.cookie)")

    def test_file_scheme_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("file:///etc/passwd")

    def test_ftp_scheme_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("ftp://files.example.com/file.zip")

    def test_localhost_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("http://localhost/admin")

    def test_localhost_with_port_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("http://localhost:8080/admin")

    def test_loopback_ip_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("http://127.0.0.1/secret")

    def test_private_ip_class_a_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("http://10.0.0.5/internal")

    def test_private_ip_class_c_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("http://192.168.1.1/router")

    def test_link_local_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("http://169.254.169.254/latest/meta-data")
        # ^ this specific address is the AWS metadata endpoint — a classic
        # real-world SSRF target. Worth a dedicated test on its own merit.

    def test_url_without_host_rejected(self):
        with self.assertRaises(UrlValidationError):
            validate_long_url("https://")

    def test_excessively_long_url_rejected(self):
        long_url = "https://example.com/" + ("a" * 3000)
        with self.assertRaises(UrlValidationError):
            validate_long_url(long_url)

    def test_public_ip_is_allowed(self):
        # A public IP literal is legitimate (e.g., a server with no domain yet)
        url = validate_long_url("http://93.184.216.34/")
        self.assertEqual(url, "http://93.184.216.34/")

    def test_leading_trailing_whitespace_stripped(self):
        url = validate_long_url("  https://example.com  ")
        self.assertEqual(url, "https://example.com")


class TestTokenBucketRateLimiter(unittest.TestCase):
    def test_allows_requests_under_limit(self):
        limiter = TokenBucketRateLimiter(max_requests=5, window_seconds=60)
        for _ in range(5):
            self.assertTrue(limiter.is_allowed("client-a"))

    def test_blocks_requests_over_limit(self):
        limiter = TokenBucketRateLimiter(max_requests=3, window_seconds=60)
        for _ in range(3):
            limiter.is_allowed("client-b")
        self.assertFalse(limiter.is_allowed("client-b"))

    def test_different_clients_have_independent_limits(self):
        limiter = TokenBucketRateLimiter(max_requests=1, window_seconds=60)
        self.assertTrue(limiter.is_allowed("client-c"))
        self.assertTrue(limiter.is_allowed("client-d"))  # different key, fresh bucket
        self.assertFalse(limiter.is_allowed("client-c"))  # client-c already used its 1

    def test_remaining_count_decreases(self):
        limiter = TokenBucketRateLimiter(max_requests=5, window_seconds=60)
        self.assertEqual(limiter.remaining("client-e"), 5)
        limiter.is_allowed("client-e")
        self.assertEqual(limiter.remaining("client-e"), 4)

    def test_window_expiry_allows_new_requests(self):
        """Uses a near-zero window to test expiry logic without a real sleep
        in the test suite (keeps tests fast and non-flaky)."""
        import time
        limiter = TokenBucketRateLimiter(max_requests=1, window_seconds=0.05)
        self.assertTrue(limiter.is_allowed("client-f"))
        self.assertFalse(limiter.is_allowed("client-f"))
        time.sleep(0.06)
        self.assertTrue(limiter.is_allowed("client-f"))


if __name__ == "__main__":
    unittest.main()
