"""OTP check for callers who claim to be family: code generation, digit extraction from the
caller transcript, attempt/timeout bookkeeping. Sending lives in vonage_client.py."""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Literal

CODE_LENGTH = 4
OTP_TIMEOUT_S = 60.0
OTP_MAX_ATTEMPTS = 2

SMS_TEMPLATE = (
    "Snitch: Oma is on a call with someone claiming to be you. "
    "If it's you, read her this code: {code}. If not, call her now."
)

_UNITS = {
    "zero": 0, "oh": 0, "o": 0, "nil": 0, "nought": 0,
    "one": 1, "won": 1,
    "two": 2, "to": 2, "too": 2,
    "three": 3, "tree": 3,
    "four": 4, "for": 4, "fore": 4,
    "five": 5,
    "six": 6, "sex": 6,
    "seven": 7,
    "eight": 8, "ate": 8,
    "nine": 9, "nein": 9,
}
_TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {"twenty": 2, "thirty": 3, "forty": 4, "fourty": 4, "fifty": 5, "sixty": 6,
         "seventy": 7, "eighty": 8, "ninety": 9}
# Homophones only count as digits when they sit next to other digits ("four two two nine"),
# so "i want to talk to you" does not produce a code.
_HOMOPHONES = {"oh", "o", "won", "to", "too", "tree", "for", "fore", "sex", "ate", "nein"}
_MULTIPLIERS = {"double": 2, "triple": 3}

_TOKEN = re.compile(r"[a-z]+|\d+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower().replace("-", " "))


def extract_digits(text: str) -> str:
    """Digits spoken in a turn, in order: "4829", "four eight two nine", "forty eight twenty
    nine", "double four two nine", and STT homophones inside a digit run."""
    toks = _tokens(text)
    out: list[str] = []
    i = 0

    def is_digitish(tok: str) -> bool:
        return tok.isdigit() or tok in _UNITS or tok in _TEENS or tok in _TENS or tok in _MULTIPLIERS

    while i < len(toks):
        tok = toks[i]
        if tok.isdigit():
            out.append(tok)
        elif tok in _MULTIPLIERS and i + 1 < len(toks) and toks[i + 1] in _UNITS:
            out.append(str(_UNITS[toks[i + 1]]) * _MULTIPLIERS[tok])
            i += 1
        elif tok in _TENS:
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            if nxt in _UNITS and _UNITS[nxt] > 0 and nxt not in _HOMOPHONES:
                out.append(f"{_TENS[tok]}{_UNITS[nxt]}")
                i += 1
            else:
                out.append(f"{_TENS[tok]}0")
        elif tok in _TEENS:
            out.append(str(_TEENS[tok]))
        elif tok in _UNITS:
            if tok in _HOMOPHONES:
                prev_d = i > 0 and is_digitish(toks[i - 1]) and toks[i - 1] not in _HOMOPHONES
                next_d = i + 1 < len(toks) and is_digitish(toks[i + 1]) and toks[i + 1] not in _HOMOPHONES
                if not (prev_d or next_d):
                    i += 1
                    continue
            out.append(str(_UNITS[tok]))
        i += 1
    return "".join(out)


def new_code(length: int = CODE_LENGTH) -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(length))


Status = Literal["pending", "verified", "failed"]


@dataclass
class OtpSession:
    relative: str  # name, or "family" when the caller gave no name
    numbers: list[str]
    code: str | None  # None in Verify mode: Vonage holds the code
    request_id: str | None = None
    started_at: float = field(default_factory=time.monotonic)
    attempts: int = 0
    status: Status = "pending"

    @property
    def expired(self) -> bool:
        return time.monotonic() - self.started_at > OTP_TIMEOUT_S

    def candidate(self, text: str) -> str | None:
        """The code the caller read out in this turn, or None if the turn is not an attempt."""
        digits = extract_digits(text)
        if len(digits) < CODE_LENGTH:
            return None
        if self.code and self.code in digits:
            return self.code
        return digits[-CODE_LENGTH:]

    def check_local(self, candidate: str) -> Status:
        """Option B: compare locally. Counts the attempt and returns the new status."""
        self.attempts += 1
        if candidate == self.code:
            self.status = "verified"
        elif self.attempts >= OTP_MAX_ATTEMPTS:
            self.status = "failed"
        return self.status


def find_relative(text: str, relatives: dict[str, str]) -> str | None:
    """Name of a saved relative the caller mentions ("hey oma it's lukas")."""
    words = set(_tokens(text))
    for name in relatives:
        if name.lower() in words:
            return name
    return None
