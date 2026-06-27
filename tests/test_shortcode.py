import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import shortcode


class TestBase62Encoding(unittest.TestCase):
    """Unit tests for the short-code generation logic — the highest-risk,
    most foundational piece of the system. If this breaks, every short URL
    is wrong."""

    def test_encode_zero(self):
        self.assertEqual(shortcode.encode(0), "000000")

    def test_encode_small_number(self):
        self.assertEqual(shortcode.encode(1), "000001")

    def test_encode_pads_to_min_length(self):
        code = shortcode.encode(61)
        self.assertEqual(len(code), shortcode.MIN_CODE_LENGTH)

    def test_encode_decode_roundtrip(self):
        for n in [0, 1, 61, 62, 1000, 999999, 123456789, 3_521_614_606_207]:
            code = shortcode.encode(n)
            self.assertEqual(shortcode.decode(code), n,
                              f"Roundtrip failed for {n}: got code {code}")

    def test_encode_is_deterministic(self):
        """Same input must always produce the same output — this is critical
        because we rely on it for cache key consistency."""
        self.assertEqual(shortcode.encode(42), shortcode.encode(42))

    def test_encode_monotonic_uniqueness(self):
        """No two different IDs should ever produce the same code. This is
        the core collision-freedom guarantee from the design decision."""
        seen = set()
        for n in range(5000):
            code = shortcode.encode(n)
            self.assertNotIn(code, seen, f"Collision detected at n={n}")
            seen.add(code)

    def test_encode_rejects_negative(self):
        with self.assertRaises(ValueError):
            shortcode.encode(-1)

    def test_encode_grows_beyond_min_length_for_large_numbers(self):
        # 62^6 - 1 is the largest number representable in exactly 6 chars
        max_6_char = 62**6 - 1
        self.assertEqual(len(shortcode.encode(max_6_char)), 6)
        self.assertEqual(len(shortcode.encode(max_6_char + 1)), 7)


class TestCustomAliasValidation(unittest.TestCase):
    def test_valid_alias_accepted(self):
        valid, error = shortcode.validate_custom_alias("my-cool_link123")
        self.assertTrue(valid)
        self.assertEqual(error, "")

    def test_too_short_alias_rejected(self):
        valid, error = shortcode.validate_custom_alias("ab")
        self.assertFalse(valid)

    def test_reserved_alias_rejected(self):
        valid, error = shortcode.validate_custom_alias("health")
        self.assertFalse(valid)
        self.assertIn("reserved", error)

    def test_reserved_alias_case_insensitive(self):
        valid, _ = shortcode.validate_custom_alias("API")
        self.assertFalse(valid)

    def test_special_characters_rejected(self):
        valid, error = shortcode.validate_custom_alias("my link!")
        self.assertFalse(valid)

    def test_path_traversal_attempt_rejected(self):
        valid, error = shortcode.validate_custom_alias("../../etc/passwd")
        self.assertFalse(valid)


if __name__ == "__main__":
    unittest.main()
