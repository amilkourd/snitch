"""Per-call risk tracker. Implements docs/SPEC.md section 6 exactly; tune via the constants."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Level = Literal["green", "orange", "red"]
Claim = Literal["relative", "police", "bank", "official", "none"]

# claims_* tag -> claim. When one turn carries several claims, the earlier entry wins.
CLAIM_TAGS: dict[str, Claim] = {
    "claims_police": "police",
    "claims_bank": "bank",
    "claims_official": "official",
    "claims_relative": "relative",
}

# RED rules
AUTHORITY_CLAIMS: frozenset[str] = frozenset({"police", "bank", "official"})
AUTHORITY_ASKS: frozenset[str] = frozenset({"money_request", "credential_request", "pickup"})
RELATIVE_ASKS: frozenset[str] = frozenset({"money_request", "pickup"})
RELATIVE_PRESSURE: frozenset[str] = frozenset({"secrecy", "urgency", "shock"})
SECRECY_ASKS: frozenset[str] = frozenset({"money_request", "credential_request"})

# ORANGE rules
SECRECY_CLAIMS: frozenset[str] = frozenset({"police", "bank"})

LEVEL_ORDER: dict[str, int] = {"green": 0, "orange": 1, "red": 2}

_PRETTY: dict[str, str] = {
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
    claim: Claim
    verified_relative: bool
    flags: set[str]
    reason: str  # short human-readable reason, e.g. "claims police + asks for money"

    def to_ui(self) -> dict[str, str]:
        return {"level": self.level, "claim": self.claim, "reason": self.reason}


def _claim_text(claim: Claim) -> str:
    return "no claim" if claim == "none" else f"claims {claim}"


def _join(parts: list[str]) -> str:
    return " + ".join(parts)


@dataclass
class RiskTracker:
    claim: Claim = "none"
    verified_relative: bool = False
    verification_failed: bool = False
    flags: set[str] = field(default_factory=set)

    def update(self, tags: list[str]) -> RiskState:
        for tag, claim in CLAIM_TAGS.items():
            if tag in tags:
                self.claim = claim
                break
        self.flags.update(t for t in tags if t != "none" and t not in CLAIM_TAGS)
        return self.state()

    def mark_verified(self, ok: bool) -> RiskState:
        self.verified_relative = ok
        self.verification_failed = not ok
        return self.state()

    def state(self) -> RiskState:
        level, reason = self._evaluate()
        return RiskState(level, self.claim, self.verified_relative, set(self.flags), reason)

    def _evaluate(self) -> tuple[Level, str]:
        f, claim = self.flags, self.claim

        # OTP outcome for a claimed relative overrides the tag rules (SPEC 6, OTP flow step 4).
        if claim == "relative" and self.verified_relative:
            return "green", "relative verified by code"
        if claim == "relative" and self.verification_failed:
            return "red", "claims relative + code check failed"

        # RED
        hits = f & AUTHORITY_ASKS
        if claim in AUTHORITY_CLAIMS and hits:
            return "red", _join([_claim_text(claim)] + [_PRETTY[h] for h in sorted(hits)])
        asks, pressure = f & RELATIVE_ASKS, f & RELATIVE_PRESSURE
        if claim == "relative" and not self.verified_relative and asks and pressure:
            return "red", _join(["claims relative (unverified)"] + [_PRETTY[h] for h in sorted(asks | pressure)])
        if "secrecy" in f and f & SECRECY_ASKS:
            return "red", _join([_PRETTY["secrecy"]] + [_PRETTY[h] for h in sorted(f & SECRECY_ASKS)])

        # ORANGE
        if "shock" in f and "urgency" in f:
            return "orange", "shock story + pushes for speed"
        if claim in SECRECY_CLAIMS and "secrecy" in f:
            return "orange", f"{_claim_text(claim)} + demands secrecy"
        if "credential_request" in f:
            return "orange", "asks for codes"

        if claim != "none":
            return "green", _claim_text(claim)
        return "green", "no tactic yet"
