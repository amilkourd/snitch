"""Per-call risk tracker: the docs/CONTRACT.md scam score (SPEC section 6 rules computed with
probabilities), plus one change, the context prior on the ask (below). Tune via the constants
below; the benchmark's call-level eval imports this module, so it always measures the current
formula.

m[l] is the highest probability seen for tactic l across the caller's turns so far.

    authority = max(m.claims_police, m.claims_bank, m.claims_official)
    pressure  = max(m.secrecy, m.urgency, m.shock)
    setup     = max(m.shock * m.urgency, max(m.claims_police, m.claims_bank) * m.secrecy)
    a[l]      = ask(m[l], setup) for l in money_request, credential_request, pickup   (below)
    red    = max(authority * max(a.money_request, a.credential_request, a.pickup),
                 m.claims_relative * max(a.money_request, a.pickup) * pressure * (0 if verified else 1),
                 m.secrecy * max(a.money_request, a.credential_request))
    orange = max(m.shock * m.urgency,
                 max(m.claims_police, m.claims_bank) * m.secrecy,
                 m.credential_request)
    score  = max(red, ORANGE_WEIGHT * orange)      # orange alone never reaches red
    level  = red if score >= RED_THRESHOLD, orange if score >= ORANGE_THRESHOLD, else green
    OTP failed -> score = 1.0. OTP verified -> the relative term is 0.

Why the ask gets a context prior
--------------------------------
Problem: red needs claim x ask >= 0.8, so an ask the tagger hedges on (p = 0.6, common under STT
noise when the ask is phrased indirectly) stays orange even when the claim is certain and the
call has already shown secrecy or shock + urgency. In the benchmark's scam_prosecutor_gold call
(STT split) red came two caller turns after the first ask (turn 6), after Oma had been asked.

Reasoning: the tagger scores one turn with no context, so its p for an ask carries the prior of
its training turns. Inside a call whose setup is already established (the contract's own orange
patterns, as seen so far in the call), an ask is far more likely than in an average turn: that
is the script these scams follow. Bayes with a changed prior multiplies the odds by the ratio of
the prior odds and leaves the tagger's evidence (the likelihood) alone:

    odds(ask | turn, setup) = odds(ask | turn) * ASK_CONTEXT_ODDS ** setup
    ask(p, setup)           = p*k / (1 - p + p*k),   k = ASK_CONTEXT_ODDS ** setup

ASK_CONTEXT_ODDS is not fitted to any call. It is odds(RED_THRESHOLD) / odds(ON_THRESHOLD) = 4,
the largest boost under which the formula is never looser than the tagger's own tags: with a
fully established setup (setup = 1), an ask the tagger calls present (p >= 0.5) counts as a sure
ask (>= 0.8), and below 0.5 it never does. Properties (unit-tested in tests/test_risk.py):
  * red with the old product formula  =>  red now  (a[l] >= m[l]): never later than before;
  * red now  =>  red when every tactic is cut at p >= 0.5 (the tag-list tracker), per term:
    never more false reds than the tag-list tracker, which went red on time but alarmed more;
  * no setup (setup = 0)  =>  exactly the contract formula;
  * an ask with p = 0 stays 0, so orange evidence alone still never reaches red;
  * tag lists (p in {0, 1}) score exactly as before; OTP verified/failed are unchanged.
credential_request is left out of the setup: it is itself an ask and must not boost itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from server.tagger import ON_THRESHOLD, TACTICS

Level = Literal["green", "orange", "red"]
Claim = Literal["relative", "police", "bank", "official", "none"]

# ---- constants (owned by the functions agent) ----------------------------------------------
ORANGE_THRESHOLD = 0.5
RED_THRESHOLD = 0.8
ORANGE_WEIGHT = 0.79  # keeps orange-only evidence below RED_THRESHOLD
CLAIM_MIN_P = 0.5  # a turn sets the claim when its claims_* probability reaches this
FLAG_MIN_P = 0.5  # tactics shown as flags once m[l] reaches this
OTP_FAILED_SCORE = 1.0


def _odds(p: float) -> float:
    return p / (1.0 - p)


# Prior-odds ratio for an ask once the setup is certain (see the module docstring): 4.0.
ASK_CONTEXT_ODDS = round(_odds(RED_THRESHOLD) / _odds(ON_THRESHOLD), 9)

# claims_* tactic -> claim. When one turn carries several claims, the highest p wins; ties go
# to the earlier entry.
CLAIM_TAGS: dict[str, Claim] = {
    "claims_police": "police",
    "claims_bank": "bank",
    "claims_official": "official",
    "claims_relative": "relative",
}

AUTHORITY = ("claims_police", "claims_bank", "claims_official")
AUTHORITY_ASKS = ("money_request", "credential_request", "pickup")
RELATIVE_ASKS = ("money_request", "pickup")
PRESSURE = ("secrecy", "urgency", "shock")
SECRECY_ASKS = ("money_request", "credential_request")
SECRECY_CLAIMS = ("claims_police", "claims_bank")
ASKS = ("money_request", "credential_request", "pickup")

LEVEL_ORDER: dict[str, int] = {"green": 0, "orange": 1, "red": 2}

_PRETTY: dict[str, str] = {
    "claims_police": "claims police",
    "claims_bank": "claims bank",
    "claims_official": "claims official",
    "claims_relative": "claims relative",
    "money_request": "asks for money",
    "credential_request": "asks for codes",
    "pickup": "wants to collect",
    "secrecy": "demands secrecy",
    "urgency": "pushes for speed",
    "shock": "shock story",
}


@dataclass
class RiskState:
    level: Level
    score: float  # 0..1 scam score for the call so far
    claim: Claim
    verified_relative: bool
    flags: set[str]
    reason: str  # short human-readable reason, e.g. "claims police + asks for money"

    def to_ui(self) -> dict[str, object]:
        return {
            "level": self.level,
            "score": round(self.score, 3),
            "claim": self.claim,
            "reason": self.reason,
            "verified_relative": self.verified_relative,
            "flags": sorted(self.flags),
        }


def level_for(score: float) -> Level:
    if score >= RED_THRESHOLD:
        return "red"
    if score >= ORANGE_THRESHOLD:
        return "orange"
    return "green"


def context_ask(p: float, setup: float) -> float:
    """The ask probability after the call's setup raised its prior: odds x ASK_CONTEXT_ODDS**setup."""
    k = ASK_CONTEXT_ODDS ** max(0.0, min(1.0, setup))
    return p * k / (1.0 - p + p * k)  # denominator >= 1 since k >= 1


def setup_strength(m: dict[str, float]) -> float:
    """How firmly the call has set up a scam so far: the orange pressure patterns (no asks)."""
    return max(m["shock"] * m["urgency"], max(m[c] for c in SECRECY_CLAIMS) * m["secrecy"])


def _argmax(m: dict[str, float], keys: tuple[str, ...]) -> tuple[str, float]:
    best = max(keys, key=lambda k: m[k])  # max() keeps the first key on ties
    return best, m[best]


def _as_scores(update: dict[str, float] | list[str]) -> dict[str, float]:
    if isinstance(update, dict):
        out = {}
        for t in TACTICS:
            try:
                out[t] = min(1.0, max(0.0, float(update.get(t, 0.0) or 0.0)))
            except (TypeError, ValueError):
                out[t] = 0.0
        return out
    on = set(update)
    return {t: 1.0 if t in on else 0.0 for t in TACTICS}


@dataclass
class RiskTracker:
    claim: Claim = "none"
    verified_relative: bool = False
    verification_failed: bool = False
    m: dict[str, float] = field(default_factory=lambda: {t: 0.0 for t in TACTICS})

    def update(self, scores: dict[str, float] | list[str]) -> RiskState:
        """Add one caller turn. A list of tags means p = 1.0 for each listed tactic."""
        turn = _as_scores(scores)
        for t, p in turn.items():
            if p > self.m[t]:
                self.m[t] = p
        best_tag, best_p = _argmax(turn, tuple(CLAIM_TAGS))
        if best_p >= CLAIM_MIN_P:
            self.claim = CLAIM_TAGS[best_tag]  # the latest claim wins (SPEC 6)
        return self.state()

    def mark_verified(self, ok: bool) -> RiskState:
        self.verified_relative = ok
        self.verification_failed = not ok
        return self.state()

    @property
    def flags(self) -> set[str]:
        return {t for t in TACTICS if t not in CLAIM_TAGS and self.m[t] >= FLAG_MIN_P}

    def state(self) -> RiskState:
        score, reason = self._evaluate()
        return RiskState(
            level_for(score), score, self.claim, self.verified_relative, self.flags, reason
        )

    def _evaluate(self) -> tuple[float, str]:
        m = self.m
        if self.verification_failed:
            return OTP_FAILED_SCORE, "claims relative + code check failed"

        auth_tag, authority = _argmax(m, AUTHORITY)
        pres_tag, pressure = _argmax(m, PRESSURE)

        setup = setup_strength(m)
        a = {**m, **{t: context_ask(m[t], setup) for t in ASKS}}  # asks under the call's prior
        ask_tag, ask = _argmax(a, AUTHORITY_ASKS)
        rel_ask_tag, rel_ask = _argmax(a, RELATIVE_ASKS)
        sec_ask_tag, sec_ask = _argmax(a, SECRECY_ASKS)
        relative = 0.0 if self.verified_relative else 1.0

        red_terms = [
            (authority * ask, [auth_tag, ask_tag]),
            (m["claims_relative"] * rel_ask * pressure * relative,
             ["claims_relative", rel_ask_tag, pres_tag]),
            (m["secrecy"] * sec_ask, ["secrecy", sec_ask_tag]),
        ]
        sc_tag, sc = _argmax(m, SECRECY_CLAIMS)
        orange_terms = [
            (m["shock"] * m["urgency"], ["shock", "urgency"]),
            (sc * m["secrecy"], [sc_tag, "secrecy"]),
            (m["credential_request"], ["credential_request"]),
        ]
        red, red_parts = max(red_terms, key=lambda x: x[0])
        orange, orange_parts = max(orange_terms, key=lambda x: x[0])
        score = max(red, ORANGE_WEIGHT * orange)

        if score >= ORANGE_THRESHOLD:
            parts = red_parts if red >= ORANGE_WEIGHT * orange else orange_parts
            reason = " + ".join(_PRETTY[p] for p in parts)
            if parts and parts[0] == "claims_relative":
                reason = reason.replace("claims relative", "claims relative (unverified)", 1)
            return score, reason
        if self.verified_relative:
            return score, "relative verified by code"
        if self.claim != "none":
            return score, f"claims {self.claim}"
        return score, "no tactic yet"
