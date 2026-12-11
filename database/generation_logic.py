"""Deterministic, database-independent helpers for clean synthetic profiles.

These helpers only produce format-valid synthetic values.  They do not claim
that an identifier is issued, assigned, or valid in a government or financial
system.  Callers own source-pool selection, state/location sampling, and
provenance rows.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from random import Random
from typing import Final


_PHONE_AREA_RE: Final = re.compile(r"^[2-9][0-9]{2}$")
_USERNAME_RE: Final = re.compile(r"^[A-Za-z0-9_.]{6,24}$")
_IPV4_RE: Final = re.compile(
    r"^(0|[1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-5])"
    r"(\.(0|[1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-5])){3}$"
)
IDENTIFIER_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    "ssn": re.compile(r"^[0-9]{9}$"),
    "passport": re.compile(r"^[A-Z][0-9]{8}$"),
    "bank_account": re.compile(r"^[0-9]{8,17}$"),
    "credit_card": re.compile(r"^[0-9]{12,19}$"),
    "medical_record": re.compile(r"^MRN[A-Z0-9]{8}$"),
    "health_insurance_member": re.compile(r"^H[A-Z0-9]{11}$"),
}


def add_years(value: date, years: int) -> date:
    """Add calendar years, mapping February 29 to February 28 explicitly."""
    target_year = value.year + years
    if not 1 <= target_year <= 9999:
        raise ValueError("resulting year is outside datetime.date range")
    try:
        return value.replace(year=target_year)
    except ValueError:
        # The only invalid replacement for a valid date is February 29 into a
        # non-leap year.  Preserve the explicit end-of-February convention.
        if value.month == 2 and value.day == 29:
            return date(target_year, 2, 28)
        raise


def dob_bounds(reference_date: date) -> tuple[date, date]:
    """Return inclusive DOB bounds for ages 18 through 80 on a reference date."""
    youngest = add_years(reference_date, -18)
    oldest_excluded = add_years(reference_date, -81)
    return oldest_excluded + timedelta(days=1), youngest


def generate_date_of_birth(reference_date: date, rng: Random) -> date:
    """Sample a DOB uniformly by calendar day within the allowed age bounds."""
    lower, upper = dob_bounds(reference_date)
    return lower + timedelta(days=rng.randrange((upper - lower).days + 1))


def reserved_phone(area_code: str, rng: Random | None = None, index: int | None = None) -> str:
    """Return ``area_code-555-01xx`` as canonical ten digits.

    555-0100 through 555-0199 is a reserved fictional subscriber block.  The
    area code is only a formatting input; no state or ZIP relationship is
    inferred here.  Supply either an explicit index (0..99) or an RNG.
    """
    if not _PHONE_AREA_RE.fullmatch(area_code):
        raise ValueError("area_code must match [2-9][0-9]{2}")
    if index is None:
        if rng is None:
            raise TypeError("provide rng or index")
        index = rng.randrange(100)
    if not 0 <= index < 100:
        raise ValueError("reserved phone index must be between 0 and 99")
    return f"{area_code}55501{index:02d}"


def generate_street_number(rng: Random) -> str:
    """Generate the canonical unpadded decimal street number 1..10999."""
    return str(rng.randint(1, 10_999))


def generate_passport_number(rng: Random) -> str:
    """Generate a synthetic US-shaped passport number (letter + 8 digits)."""
    return chr(ord("A") + rng.randrange(26)) + f"{rng.randrange(100_000_000):08d}"


@dataclass(frozen=True)
class PassportDates:
    issue_date: date
    expiration_date: date


def generate_passport_dates(reference_date: date, date_of_birth: date, rng: Random) -> PassportDates:
    """Generate an adult passport interval valid on the reference date.

    The helper accepts only the study's adult DOB range. Issue is on/after the
    holder's 18th birthday and no more than ten calendar years before the
    reference date; expiration is exactly ten calendar years after issue.
    January 1, 2022 is the study's conservative floor for the next-generation
    book design introduced in 2021, not a claimed official launch date.
    """
    if date_of_birth > reference_date:
        raise ValueError("date_of_birth cannot be after reference_date")
    lower_dob, upper_dob = dob_bounds(reference_date)
    if not lower_dob <= date_of_birth <= upper_dob:
        raise ValueError("date_of_birth must be within the study's ages 18..80")
    earliest_issue = max(add_years(date_of_birth, 18),
                         add_years(reference_date, -10) + timedelta(days=1), date(2022, 1, 1))
    if earliest_issue > reference_date:
        raise ValueError('reference date precedes the study passport issuance window')
    issue = earliest_issue + timedelta(days=rng.randrange((reference_date - earliest_issue).days + 1))
    return PassportDates(issue, add_years(issue, 10))


def make_username(first_name: str, last_name: str, suffix: str = "") -> str:
    """Make a stable ASCII username suitable for the canonical DB regex."""
    def clean(value: str) -> str:
        normalized = unicodedata.normalize("NFKD", value)
        return "".join(ch.lower() for ch in normalized if not unicodedata.combining(ch) and ch.isascii() and ch.isalnum())

    base = ".".join(part for part in (clean(first_name), clean(last_name)) if part)
    tail = clean(suffix)
    username = base + ("." + tail if tail else "")
    username = username[:24]
    if len(username) < 6:
        username = (username + "user01")[:6]
    if not _USERNAME_RE.fullmatch(username):
        raise ValueError("names do not yield a canonical username")
    return username


def documentation_ipv4(rng: Random) -> str:
    """Choose an address from an RFC 5737 documentation /24 block."""
    network = ("192.0.2", "198.51.100", "203.0.113")[rng.randrange(3)]
    return f"{network}.{rng.randrange(1, 255)}"


def generate_from_pattern(pattern: str, rng: Random) -> str:
    """Generate from a deliberately small, auditable pattern grammar.

    Supported atoms are literal ASCII characters, ``[A-Z]``, ``[0-9]``, and
    ``[A-Z0-9]``; each atom may have a bounded ``{n}`` or ``{n,m}`` repeat.
    Anchors are accepted for convenience. Unsupported regex syntax raises
    ``ValueError`` instead of being evaluated as code.
    """
    if pattern.startswith("^"):
        pattern = pattern[1:]
    if pattern.endswith("$"):
        pattern = pattern[:-1]
    atoms: list[tuple[str, int, int]] = []
    i = 0
    while i < len(pattern):
        if pattern[i] == "\\":
            raise ValueError("escaped regex syntax is unsupported")
        if pattern.startswith("[A-Z]", i):
            atom, i = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", i + 5
        elif pattern.startswith("[0-9]", i):
            atom, i = "0123456789", i + 5
        elif pattern.startswith("[A-Z0-9]", i):
            atom, i = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", i + 8
        elif pattern[i].isascii() and pattern[i].isalnum():
            atom, i = pattern[i], i + 1
        else:
            raise ValueError(f"unsupported pattern syntax at position {i}")
        minimum = maximum = 1
        if i < len(pattern) and pattern[i] == "{":
            end = pattern.find("}", i + 1)
            if end < 0:
                raise ValueError("unterminated repeat")
            repeat = pattern[i + 1:end]
            parts = repeat.split(",")
            if len(parts) not in (1, 2) or not all(part.isdigit() for part in parts):
                raise ValueError("repeat must be {n} or {n,m}")
            minimum = int(parts[0])
            maximum = int(parts[-1])
            if minimum > maximum or maximum > 1000:
                raise ValueError("repeat bounds are invalid")
            i = end + 1
        atoms.append((atom, minimum, maximum))
    return "".join(rng.choice(chars) for chars, minimum, maximum in atoms for _ in range(rng.randint(minimum, maximum)))


def generate_ssn(rng: Random) -> str:
    """Generate a synthetic SSN-shaped value avoiding schema-reserved groups."""
    while True:
        value = generate_from_pattern("[0-9]{9}", rng)
        if value[:3] not in {"000", "666"} and value[0] != "9" and value[3:5] != "00" and value[5:] != "0000":
            return value


def generate_bank_account_number(rng: Random, length: int = 12) -> str:
    if not 8 <= length <= 17:
        raise ValueError("bank account length must be 8..17")
    return generate_from_pattern(f"[0-9]{{{length}}}", rng)


def generate_medical_record_number(rng: Random) -> str:
    return generate_from_pattern("MRN[A-Z0-9]{8}", rng)


def generate_health_insurance_member_id(rng: Random) -> str:
    return generate_from_pattern("H[A-Z0-9]{11}", rng)


def luhn_valid(value: str) -> bool:
    """Check Luhn syntax; useful only for synthetic card-shaped values."""
    if not value or any(ch not in "0123456789" for ch in value):
        return False
    total = 0
    parity = len(value) % 2
    for i, digit in enumerate(map(int, value)):
        n = digit * (2 if i % 2 == parity else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def synthetic_identifier_matches(field: str, value: str) -> bool:
    """Validate a value against this module's simple, synthetic pattern map."""
    try:
        pattern = IDENTIFIER_PATTERNS[field]
    except KeyError as exc:
        raise ValueError(f"no pattern configured for {field!r}") from exc
    if field == "ssn" and (value[:3] in {"000", "666"} or value[:1] == "9" or value[3:5] == "00" or value[5:] == "0000"):
        return False
    return bool(pattern.fullmatch(value))


def selected_state_pattern_matches(value: str, pattern: str) -> bool:
    """Validate a driver's-license value against a caller-selected rule."""
    try:
        return bool(re.fullmatch(pattern, value))
    except re.error as exc:
        raise ValueError("invalid selected state pattern") from exc
