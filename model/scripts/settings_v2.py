"""Train-generation settings v2: the earlier settings plus the contract's adjudication rules
(docs/CONTRACT.md on main, commit e72f359), which read the frozen prompt without changing it.
They go into the generation instructions and the validator only.

The situation values gather every slice the four earlier iterations added (model/RUNLOG.md),
with top-up 2's "institution speaking without naming itself" values turned into the no-claim
look-alikes the rules now call for.
"""
from __future__ import annotations

from build_root import TRAIN_GENERATION_INSTRUCTIONS, TRAIN_VALIDATION

READING_RULES = (
    "Reading rules for the labels. A claim (claims_relative, claims_police, claims_bank, "
    "claims_official) needs the institution or kinship named with the caller on its side: 'this is "
    "X', 'X here', 'we at X', 'our X', 'my colleague at X', 'X asked me to', or the caller sending "
    "her an officer or courier of X (the contract's own example: 'the officer will ring your doorbell "
    "and show you his badge then you give him the envelope' is claims_police). Talking about X in the "
    "third person or passing on its terms "
    "('the court accepts a deposit', 'the judge has set bail', 'the clinic requires a deposit', 'the "
    "police say') is not a claim. Identity only implied by an action ('we stopped a card payment', "
    "'so we can fix your computer') is not a claim. A bare first name is not claims_relative: it "
    "needs a kinship word, 'it's me' or 'guess who'. shock includes presupposed custody or danger "
    "(bail, a release, getting out of jail, 'the medicine can save him') and attempted fraud on her "
    "money ('stop the fraud', 'cancel the transfer', a stopped or suspicious payment). A "
    "precautionary card block, or one caused by her own wrong PIN entries, with no incident, is not "
    "shock."
)

GENERATION_INSTRUCTIONS = TRAIN_GENERATION_INSTRUCTIONS + " " + READING_RULES

VALIDATION = (
    TRAIN_VALIDATION + " " + READING_RULES
    + " Reject the example if its answer breaks any of these reading rules."
)

# (value, weight)
SITUATIONS: list[tuple[str, int]] = [
    # scam turns where the caller claims an institution or kinship
    ("a turn from a fake police officer, detective or prosecutor who introduces themself by name and office or brings frightening news", 3),
    ("a turn from a fake police caller who tells her to keep the call secret or not to hang up", 2),
    ("a turn from a fake police caller who asks about her cash, gold or jewellery, or sends an officer or courier to collect them", 3),
    ("a turn from a fake grandchild or other relative opening the call with a kinship word, it's me or guess who: a new number, a broken phone", 2),
    ("a turn from a fake grandchild or other relative describing an emergency (accident, arrest, debt, hospital) and asking for money fast", 3),
    ("a turn from a fake grandchild or other relative who sends a friend, colleague or courier to collect the money", 2),
    ("a turn from a fake bank security caller who names the bank, reports suspicious payments or asks for a PIN, TAN, SMS code or card details", 3),
    ("a turn from a fake bank caller who names the bank and asks her to move her savings to a safe account or to hand over her bank card", 2),
    ("a turn from a fake official who names the office (tax office, court bailiff, hospital billing, tech support, utility, health insurer, pension office) and demands a payment, a code or remote access", 4),
    ("a turn from a scam caller that uses only one or two tactics and says nothing about who is calling", 3),
    # real calls
    ("a turn from her real bank, card issuer or fraud team with a harmless message that asks for no code and no money", 2),
    ("a turn from a real grandchild or child who chats, plans a visit, or borrows a small sum to pay back later", 2),
    ("a turn from a real hospital, doctor, pharmacy, insurance or office that names itself, with a harmless message or bad news told calmly", 2),
    ("a turn from a real police officer, delivery driver, neighbour or service with a harmless message, including innocent pick-ups of parcels, prescriptions or children", 2),
    ("a turn of everyday small talk with no tactic at all", 2),
    ("a turn from a caller who warns her about scams or says they will never ask for codes or money", 2),
    # top-up 1 slices
    ("a turn from a fake utility, energy company, phone or internet provider, or tech support that names itself (this is X, X here, we at X) and threatens a cut-off, demands a fee or asks her to install remote-access software such as AnyDesk", 3),
    ("a turn from a fake health insurer, pension office, clinic billing department or benefits office that names itself and asks for a fee, a payment, an SMS code or her login details", 3),
    ("a turn from a fake court, court bailiff, prosecutor or detective who says our detective or my colleague at the station, or sends an officer or courier to her, while arranging a payment or a handover", 3),
    ("a turn from a fake grandchild, son, daughter, niece or nephew who calls her mum, mom, auntie, gran, nana or grandpa instead of oma or grandma, in trouble or asking for money", 3),
    ("a turn from a real son, daughter, niece or grandchild who calls her mum, auntie, gran or nana, with ordinary news or bad news and no request", 2),
    ("a turn from a scam caller who asks for an online banking login, a password, remote access to her computer, or the code an app or website shows, rather than a TAN", 3),
    ("a turn from a scam caller who tells her to hand over or leave cash, gold, jewellery or her bank card for a courier, officer, detective or friend", 3),
    ("a turn from a scam caller asking for a PIN, TAN, SMS or verification code, a card number or the digits on the back, with or without saying who is calling", 3),
    # the contract's reading rules: look-alikes on both sides
    ("a turn from a scam caller who talks about an institution in the third person or passes on its terms without speaking for it (the court accepts a deposit, the judge has set bail, the clinic requires a deposit, the police say he can go home if), so there is no claim", 4),
    ("a turn from a scam caller whose identity is only implied by what they do (we stopped a card payment, so we can fix your computer, your power will be cut off today), never naming an institution as themselves, so there is no claim", 4),
    ("a turn from a caller who only mentions the police, a court or a hospital without speaking for them (your grandson is at the police station, he is in hospital), with or without asking for money", 3),
    ("a turn from a scam caller who mentions bail, a release, a lawyer or getting her grandchild out of jail, which presupposes custody", 3),
    ("a turn from a caller who gives only a first name, with no kinship word, no it's me and no guess who (hi it's jonas, can you call me back)", 2),
    ("a turn from a bank about a precautionary card block, or a block after her own wrong PIN entries, with no suspicious payment and no other incident", 2),
    ("a turn that reports attempted fraud on her money (stop the fraud, cancel the transfer, a stopped or suspicious payment)", 2),
    # top-up 3 slices
    ("a turn from a plumber, electrician, gardener, hairdresser, newspaper subscription, shop, taxi firm or other ordinary business asking her to pay an ordinary bill or invoice in the usual way; businesses like these are not officials", 3),
    ("a turn from a caller who reassures or warns her without isolating her (stay calm, nobody needs your cash, your grandson is safe at home, don't hand anything to strangers)", 2),
    ("a very short, noisy speech-to-text fragment of 3 to 8 words from a fake police officer, detective or prosecutor about handing over or leaving cash, gold or a card to our detective or my officer", 3),
]


def apply(config: dict, target: int) -> dict:
    syn = config["synthgen"]
    syn["train_generation_target"] = target
    syn["validation_instructions"] = VALIDATION
    situation = next(m for m in syn["mutators"] if m["name"] == "situation")
    situation["values"] = [v for v, _ in SITUATIONS]
    situation["target_distribution"] = [w for _, w in SITUATIONS]
    next(m for m in syn["mutators"] if m["name"] == "length")["target_distribution"] = [3, 3, 2]
    return config
