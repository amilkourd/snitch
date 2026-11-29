"""Critical-word recall: did the words the scam tagger depends on survive speech-to-text?

A term counts once per time it is said in the reference; it is recalled when the hypothesis has
it as often (order-free, after the same normalization as WER: "don't tell" == "do not tell",
"4-8-2-9" == "four eight two nine"). Every number the reference says (amounts, codes, times) is a
critical term too. Misses are paired with what the hypothesis has at that spot (edit-distance
alignment), which is the confusion list ("pin" -> "thin").
"""

from __future__ import annotations

import re
from collections import Counter

# What the tagger keys on (model/system_prompt.txt tactics): credentials, money and handover,
# authority, remote access, time pressure, secrecy, family. English only.
TERMS = [
    # credentials
    "pin", "card", "code", "password", "account", "login", "online banking", "verification", "digits",
    "number", "text message", "sms", "security", "details",
    # money and handover
    "bank", "transfer", "cash", "money", "gold", "jewelry", "envelope", "collect", "pick up", "courier",
    "withdraw", "payment", "pay", "bail", "deposit", "fee", "fine", "savings", "safe", "valuables",
    "coins", "gift card", "voucher", "euros", "hand over", "bag",
    # authority and officials
    "police", "officer", "detective", "inspector", "lawyer", "court", "judge", "prosecutor", "station",
    "arrested", "accident", "hospital", "doctor", "insurance", "tax", "fraud",
    # remote access / tech support
    "download", "program", "remote", "computer", "install", "app", "screen", "software", "virus",
    # time pressure
    "today", "now", "tonight", "straight away", "right away", "immediately", "hurry", "quickly",
    "minutes", "hour", "tomorrow",
    # secrecy
    "do not tell", "secret", "nobody", "anyone", "hang up", "stay on the line",
    # family
    "son", "daughter", "grandson", "granddaughter", "mom", "dad", "grandma", "grandpa", "nephew", "niece",
]
NUMBER = re.compile(r"^€?\d[\d.,]*%?$")

_TERM_TOKS: list[tuple[str, list[str]]] | None = None


def _terms(normalize) -> list[tuple[str, list[str]]]:
    global _TERM_TOKS
    if _TERM_TOKS is None:
        seen, out = set(), []
        for t in TERMS:
            toks = normalize(t).split()
            key = " ".join(toks)
            if toks and key not in seen:
                seen.add(key)
                out.append((key, toks))
        _TERM_TOKS = out
    return _TERM_TOKS


def _count(seq: list[str], pat: list[str]) -> list[int]:
    """Start indices of non-overlapping occurrences of pat in seq."""
    out, i, n = [], 0, len(pat)
    while i + n <= len(seq):
        if seq[i:i + n] == pat:
            out.append(i)
            i += n
        else:
            i += 1
    return out


def align(ref: list[str], hyp: list[str]) -> list[str | None]:
    """For each ref token, the hyp token aligned to it (None = deleted)."""
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
    out: list[str | None] = [None] * n
    i, j = n, m
    while i > 0 and j > 0:
        if d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            out[i - 1] = hyp[j - 1]
            i, j = i - 1, j - 1
        elif d[i][j] == d[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return out


def score(ref_norm: str, hyp_norm: str, normalize) -> tuple[int, int, list[tuple[str, str]]]:
    """(critical terms said, recalled, [(missed term, what came out instead)]) for one line."""
    ref, hyp = ref_norm.split(), hyp_norm.split()
    said = hit = 0
    misses: list[tuple[str, str]] = []
    hyp_counts = Counter(hyp)
    aligned = None
    for key, toks in _terms(normalize):
        starts = _count(ref, toks)
        if not starts:
            continue
        got = len(_count(hyp, toks))
        said += len(starts)
        hit += min(len(starts), got)
        for s in starts[got:]:
            aligned = aligned or align(ref, hyp)
            out = " ".join(a or "<del>" for a in aligned[s:s + len(toks)])
            misses.append((key, out))
    for i, tok in enumerate(ref):
        if NUMBER.match(tok):
            said += 1
            if hyp_counts[tok] > 0:
                hit += 1
                hyp_counts[tok] -= 1
            else:
                aligned = aligned or align(ref, hyp)
                misses.append(("<number>", f"{tok} -> {aligned[i] or '<del>'}"))
    return said, hit, misses
