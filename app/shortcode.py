"""
shortcode.py — Short code generation.

ENGINEERING DECISION (documented per requirement #1 — ambiguity resolution):
Three approaches were considered for generating short codes:

  1. Random string generation + collision check on insert
     - Pro: simple, no information leakage about volume
     - Con: requires a collision-check loop (probabilistic), wasted DB round-trips
       as the keyspace fills up

  2. Hash-based (e.g., MD5/SHA of the long URL, truncated)
     - Pro: deterministic — same URL always maps to the same code "for free"
     - Con: collisions on truncated hashes are a real risk at scale, and the
       assignment doesn't require idempotent same-URL-same-code behavior (in
       fact I decided AGAINST that — see "Idempotency" decision below)

  3. Base62 encoding of the auto-increment primary key  <- CHOSEN
     - Pro: zero collision risk by construction (DB PK is unique by definition),
       no retry loop needed, codes are short and monotonically increasing in
       length only after ~3.5 trillion entries (62^6)
     - Con: sequential IDs are "guessable" / enumerable, which would be a
       problem for a security-sensitive shortener (e.g., one hiding unlisted
       content). EXPLICIT ASSUMPTION: this is a general-purpose link shortener,
       not a capability-URL system, so guessability of sequence is an accepted
       trade-off. Documented in ASSUMPTIONS.md.

Chose option 3. It is the simplest to reason about, has no collision-retry
complexity, and is the most common production pattern for this exact problem
(bit.ly-style shorteners).
"""

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
_BASE = len(_ALPHABET)
MIN_CODE_LENGTH = 6


def encode(number: int) -> str:
    """Encode a non-negative integer into a Base62 string, left-padded with
    the alphabet's zero character to MIN_CODE_LENGTH so codes look uniform
    early in the ID space (e.g., id=1 -> '000001' instead of '1')."""
    if number < 0:
        raise ValueError("Cannot encode a negative number")
    if number == 0:
        digits = [_ALPHABET[0]]
    else:
        digits = []
        n = number
        while n > 0:
            digits.append(_ALPHABET[n % _BASE])
            n //= _BASE
        digits.reverse()
    code = "".join(digits)
    if len(code) < MIN_CODE_LENGTH:
        code = _ALPHABET[0] * (MIN_CODE_LENGTH - len(code)) + code
    return code


def decode(code: str) -> int:
    """Inverse of encode() — not currently used by the API, but provided for
    completeness/testability and because a future debugging or admin tool
    would need it."""
    number = 0
    for char in code:
        number = number * _BASE + _ALPHABET.index(char)
    return number


# --- Custom alias validation -------------------------------------------------
# DECISION: custom aliases must not collide with the Base62 alphabet's
# namespace in a way that creates ambiguity, and must be constrained to avoid
# obviously unsafe values (path traversal characters, reserved routes).
RESERVED_ALIASES = {"api", "health", "static", "favicon.ico", "admin"}
import re
_ALIAS_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,32}$")


def validate_custom_alias(alias: str) -> tuple[bool, str]:
    if alias.lower() in RESERVED_ALIASES:
        return False, f"'{alias}' is a reserved path and cannot be used as an alias."
    if not _ALIAS_PATTERN.match(alias):
        return False, "Alias must be 3-32 characters, alphanumeric, '_' or '-' only."
    return True, ""
