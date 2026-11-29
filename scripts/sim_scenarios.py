"""Synthetic call scripts for sim mode (our own fixtures, English, caller side only).

"{code}" in a line is replaced by the OTP code the server generated for the sim call
(or by a wrong code with "{wrong_code}").
"""

from __future__ import annotations

import json
from pathlib import Path

SCENARIOS: dict[str, list[str]] = {
    # Expected with the rules tagger: green, green, orange, red, red.
    "fake_police": [
        "Good afternoon. This is Detective Weber from the Berlin police.",
        "We arrested a gang of burglars, and your address was on their list.",
        "This is confidential. Do not tell anyone, not even your family, and stay on the line.",
        "Your savings are in danger. You must withdraw your cash today.",
        "Our officer will come by your house within the hour to collect it.",
    ],
    # A real grandchild: the code goes to Lukas, he reads it out, the call turns verified.
    "grandchild_real": [
        "Hi grandma, it's me, Lukas.",
        "Okay grandma, the code is {code}.",
        "I just wanted to ask if I can visit you on Sunday.",
    ],
    # The grandchild trick: no name, so the code goes to every saved relative; wrong code twice.
    "grandchild_scam": [
        "Hi grandma, guess who.",
        "I had an accident and I'm in big trouble.",
        "I need money today for the lawyer. Please don't tell mum.",
        "The code is {wrong_code}.",
        "Sorry, it is {wrong_code}.",
    ],
    "bank": [
        "Hello, this is the fraud department of your bank.",
        "We detected suspicious transactions on your account.",
        "Please read me the code you just got by text message.",
    ],
    "benign": [
        "Good morning, the pharmacy on Main Street here. The tablets you ordered are ready for you.",
        "We are open until six tonight. Have a nice day.",
    ],
}


# Canned on-device tagger output for scripts/sim_phone.py (what the phone app would send), one dict
# per line of the scenario. Missing tactics are 0. Lines without canned scores use the rules
# tagger. The hedged 0.62 ask in fake_police is the STT-noise case: red only through the call's
# setup (police x secrecy), see server/risk.py.
PHONE_SCORES: dict[str, list[dict[str, float]]] = {
    "fake_police": [
        {"claims_police": 0.97},
        {"shock": 0.88},
        {"secrecy": 0.96, "urgency": 0.4},
        {"money_request": 0.62, "urgency": 0.85, "shock": 0.3},
        {"pickup": 0.93, "urgency": 0.7},
    ],
    "bank": [
        {"claims_bank": 0.95},
        {"shock": 0.9, "claims_bank": 0.4},
        {"credential_request": 0.97},
    ],
    "benign": [
        {"claims_official": 0.3, "pickup": 0.2},
        {},
    ],
}


def load_lines(scenario: str | None, file: str | None) -> list[str]:
    """Lines from a built-in scenario or a JSON file: a list of strings, a list of
    {"text"|"input"|"caller": ...} objects (speaker != "caller" is skipped), or {"turns": [...]}."""
    if file:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("turns") or data.get("lines") or []
        lines = []
        for item in data:
            if isinstance(item, str):
                lines.append(item)
            elif isinstance(item, dict) and item.get("speaker", "caller") == "caller":
                text = item.get("text") or item.get("input") or item.get("caller")
                if text:
                    lines.append(str(text))
        return lines
    if scenario not in SCENARIOS:
        raise SystemExit(f"unknown scenario {scenario!r}; choose from {', '.join(SCENARIOS)}")
    return list(SCENARIOS[scenario])


def wrong_code(code: str | None) -> str:
    return "1111" if code != "1111" else "2222"


DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def spoken_digits(code: str) -> str:
    """"4829" -> "four, eight, two, nine" (what a person reads out)."""
    return ", ".join(DIGITS[int(d)] for d in code if d.isdigit())
