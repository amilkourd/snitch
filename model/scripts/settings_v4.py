"""Train-generation settings v4: hard negatives (model/RUNLOG.md, cycle 2, train set E4).

Goal from the coordinator: look-alike false alarms <= 10% on the benchmark while keeping recall.
On the agent's own test, E3 (v3) raised false alarms through urgency on harmless time words
("this afternoon", "running late", a train time): one value and one rule aim at that.
The values below follow the benchmark agent's text-free tally of where E2 over-tags real calls
(claims_official on shops and third-person office mentions; shock on good or neutral news;
credential_request on PIN, code or ID words with no request; pickup on harmless visits;
claims_police on a warning about the police; claims_relative and money_request in a friend's
chat), plus the coordinator's list of real callers. All in this agent's own words; every
generated row still goes through the local leak guard.
"""
from __future__ import annotations

import settings_v3

NEGATIVE_RULES = (
    "Many examples are real calls that sound a little like scams. Label only what is really in "
    "the turn. A caller who names their institution and asks for nothing gets that claim and "
    "nothing else. Mentioning an institution, a letter or a decision without speaking for it gets "
    "nothing. Good or neutral news (a birth, a recovery, a routine result, a medicine to collect, "
    "crooks caught by the police) is not shock. Naming a PIN, a code, a password or an ID card "
    "without asking her for it (a warning, a letter on its way, a card blocked after her own "
    "mistakes, someone setting up a device for her) is not credential_request. A visit or outing "
    "where nothing of hers is taken away is not pickup. A friend talking about their own family is "
    "not claims_relative, and chatting about prices or winnings is not money_request. A time word "
    "on its own is not urgency: weather this afternoon, running late, a train time, opening hours, an "
    "appointment or delivery slot, see you tonight; urgency needs pressure on something she has to do."
)

GENERATION_INSTRUCTIONS = settings_v3.GENERATION_INSTRUCTIONS + " " + NEGATIVE_RULES
VALIDATION = (
    settings_v3.TRAIN_VALIDATION + " " + settings_v3.READING_RULES + " " + NEGATIVE_RULES
    + " Reject the example if its answer breaks any of these reading rules."
)

# (value, weight); each completes "Generated examples should be ..."
SITUATIONS: list[tuple[str, int]] = [
    ("a turn from her real bank about something harmless: a card blocked after her own wrong PIN entries, a new card or PIN letter on its way by post, a reminder never to share codes, a branch appointment", 4),
    ("a turn from a real doctor's practice, nurse, home-care service or pharmacy: an appointment, a routine result, a prescription to collect, a care visit, good news about a recovery or a birth, a reminder about medication", 4),
    ("a turn from a real insurer, water or power company, landlord or housing office: a letter that went out, a meter reading, a repair date, a contract change, with nothing to hand over", 3),
    ("a turn of chat from a neighbour or friend about their own children or grandchildren, prices at the market, a lottery win in the paper, or news that crooks were arrested in town", 3),
    ("a turn from a son, daughter or grandchild with a small everyday request: help with a form, a lift, a recipe, borrowing a small sum paid back soon, an invitation to visit", 3),
    ("a turn from a shop, department store, hairdresser, taxi firm or the post office about an order, a parcel or an appointment", 3),
    ("a turn where the caller mentions in passing a letter, notice or decision from an authority, bank or insurer, without speaking for it", 3),
    ("a turn announcing someone coming to help with nothing taken away: an engineer, a surveyor, an assessor, a technician setting up a phone, an alarm button or an app for her, or a friend inviting her out", 3),
    ("a turn that warns her about scams: real police never collect cash, never read out a code to anyone, a bank never asks for a PIN; the caller may or may not name who they are", 3),
    ("a harmless turn full of times and days with no pressure on her: the weather this afternoon, a relative running late or giving a train time, shop or surgery opening hours, a delivery slot, a visit tomorrow, see you tonight", 4),
    ("a scam turn that isolates her in a new way: keep this from your son, leave the line open, the staff at your branch are involved, your phone is being listened to", 2),
]


def apply(config: dict, target: int) -> dict:
    settings_v3.apply(config, target)
    syn = config["synthgen"]
    syn["validation_instructions"] = VALIDATION
    situation = next(m for m in syn["mutators"] if m["name"] == "situation")
    situation["values"] = [v for v, _ in SITUATIONS]
    situation["target_distribution"] = [w for _, w in SITUATIONS]
    return config
