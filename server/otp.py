"""OTP check for callers who claim to be family: code generation, digit extraction from the
caller transcript, attempt/timeout bookkeeping. Sending lives in vonage_client.py, the flow in
actions.py."""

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
SMS_TEMPLATE_FAMILY = (
    "Snitch: Oma is on a call with someone claiming to be family. "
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
# A turn about an amount of money is not a code read-out ("i need 5000 euros").
_MONEY_WORDS = {"euro", "euros", "eur", "dollar", "dollars", "pound", "pounds", "thousand",
                "hundred", "cash", "money"}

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


def sms_text(code: str, relative: str | None) -> str:
    return (SMS_TEMPLATE if relative else SMS_TEMPLATE_FAMILY).format(code=code)


Status = Literal["pending", "verified", "failed"]


@dataclass
class OtpSession:
    relative: str | None  # name, or None when the caller gave no name (sent to all relatives)
    numbers: list[str]
    code: str | None  # None in Verify mode: Vonage holds the code
    request_ids: list[str] = field(default_factory=list)  # Verify mode, one per number
    started_at: float = field(default_factory=time.monotonic)
    attempts: int = 0
    status: Status = "pending"

    @property
    def label(self) -> str:
        return self.relative or "your family"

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
        toks = set(_tokens(text))
        if "€" in text or (toks & _MONEY_WORDS and "code" not in toks):
            return None
        return digits[-CODE_LENGTH:]

    def record_attempt(self, ok: bool) -> Status:
        """Count one attempt and return the new status."""
        self.attempts += 1
        if ok:
            self.status = "verified"
        elif self.attempts >= OTP_MAX_ATTEMPTS:
            self.status = "failed"
        return self.status

    def check_local(self, candidate: str) -> Status:
        """Option B: compare locally. Counts the attempt and returns the new status."""
        return self.record_attempt(bool(self.code) and secrets.compare_digest(candidate, self.code or ""))

    @property
    def attempts_left(self) -> int:
        return max(0, OTP_MAX_ATTEMPTS - self.attempts)


_SOUND_RULES = (("ph", "f"), ("ck", "k"), ("c", "k"), ("q", "k"), ("z", "s"), ("y", "i"),
                ("j", "i"), ("w", "v"), ("th", "t"))


def name_key(name: str) -> str:
    """Spelling-tolerant key, so STT spellings still match: Lucas/Lukas, Sofie/Sophie,
    Jannik/Yannick, Max/Maxx."""
    key = re.sub(r"[^a-z]", "", name.lower())
    for a, b in _SOUND_RULES:
        key = key.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", key)


def find_relative_in_words(words: set[str], relatives: dict[str, str]) -> str | None:
    """Name of a saved relative among the caller's words, exact first, then by sound."""
    for name in relatives:
        if name.lower() in words:
            return name
    keys = {name_key(w) for w in words if len(w) >= 3}
    for name in relatives:
        if len(name) >= 3 and name_key(name) in keys:
            return name
    return None


def find_relative(text: str, relatives: dict[str, str]) -> str | None:
    """Name of a saved relative the caller mentions ("hey oma it's lukas")."""
    return find_relative_in_words(set(_tokens(text)), relatives)


def words_of(text: str) -> set[str]:
    return set(_tokens(text))
