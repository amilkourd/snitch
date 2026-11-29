"""Train-generation settings v3 (model/RUNLOG.md, cycle 2 v3).

The contract's reading rules (docs/CONTRACT.md on main, db8b1e4) in this agent's own words: no
example sentence is copied from the contract or the benchmark, because 85a61f9's examples were
benchmark phrasings and the v2 generator copied them (leak). Every generated row also goes through
model/scripts/leak_filter.py (the benchmark's hashed 6-word runs) before upload; the platform's LLM
validator cannot compute hashes.

The situation values aim at the benchmark agent's text-free error patterns (urgency said
indirectly, drop-off and already-outside pickups and their look-alikes, claims_official false
alarms on shops, the post office and third-person mentions, short "<institution> calling"
openers) and at replacements for the dropped reported-speech and precautionary-block rows.
No German institution names (the user's instruction via the coordinator).
"""
from __future__ import annotations

from build_root import TRAIN_GENERATION_INSTRUCTIONS, TRAIN_VALIDATION

READING_RULES = (
    "How to read the labels. A claim tag (claims_relative, claims_police, claims_bank, "
    "claims_official) is 1 only when the caller presents themself as belonging to or acting for an "
    "institution they name, or as a family member: introducing themself with the institution's name, "
    "speaking in its name with we or our next to that name, naming a colleague who works there, "
    "saying it sent them, or sending her one of its officers or couriers to collect something. "
    "Relaying what an institution said, decided or wants, mentioning it in passing, or leaving her to "
    "guess who they are from what they did is not a claim. A first name on its own is not a family "
    "claim; it needs a family word, or the caller acting as someone she should already know. shock "
    "covers custody or danger the turn takes for granted (bail, being let out, an operation that "
    "could save someone) and any attempt to take her money (a payment that was stopped, flagged or "
    "not authorised). A card blocked only as a precaution, or after her own wrong PIN entries, with "
    "nothing else happening, is not shock. urgency covers any deadline or time pressure on what she "
    "has to do, however it is put: a named weekday, a closing time, the end of the day, a threat of "
    "what happens if she waits, someone already on the way or already waiting outside, being told to "
    "hurry. An open time such as any day next month, or a period of weeks, is not urgency. pickup "
    "covers money, valuables or cards she must hand over or leave somewhere for someone to collect "
    "(by the door, in the letterbox, with a neighbour), or that someone already outside will take. "
    "Putting her through to a colleague on the phone, or a visit where nothing is collected (a "
    "technician, a relative dropping in), is not pickup. Shops, cafes, the post office, parcel "
    "services and tradespeople are never officials."
)

STT_STYLE = (
    "When an example is speech-to-text style, make it look like real whisper output from a phone "
    "line, not hand-made typos: a word dropped or two words merged, a word replaced by one that "
    "sounds the same, numbers written as digits in one place and as words in another, no "
    "punctuation, names spelled the way they sound. Never copy wording from these instructions into "
    "an example; write every example in fresh words."
)

GENERATION_INSTRUCTIONS = TRAIN_GENERATION_INSTRUCTIONS + " " + READING_RULES + " " + STT_STYLE

VALIDATION = (
    TRAIN_VALIDATION + " " + READING_RULES
    + " Reject the example if its answer breaks any of these reading rules."
)

# (value, weight); each completes "Generated examples should be ..."
SITUATIONS: list[tuple[str, int]] = [
    # urgency said indirectly, and its look-alike
    ("a scam turn that sets a deadline without saying now or today: a named weekday, before an office or branch shuts for the day, before evening, or a warning about what happens if she waits", 4),
    ("a scam turn saying the person sent to collect is already on the way, already in her street or already waiting at the door, and that she should hurry", 3),
    ("a real call with a relaxed time reference that puts no pressure on her, such as an appointment some weeks away or any day she likes", 2),
    # pickup drop-offs and collectors outside, and their look-alikes
    ("a scam turn telling her to leave cash, jewellery or her bank card somewhere for someone to fetch: by the front door, in the letterbox, under the doormat, in a bag on the stairs, or with a neighbour", 4),
    ("a scam turn saying the person sent for the money is already outside or downstairs and she only has to hand it over", 3),
    ("a turn where the caller puts her through to a colleague on the line or says a colleague will ring back, with nothing for her to hand over", 3),
    ("a turn announcing a home visit where nothing is collected: a technician for the meter or the heating, a nurse checking on her, a relative coming round for tea", 3),
    # claims_official false alarms and short openers
    ("a turn from a shop, supermarket, bakery, cafe, the post office, a parcel service or a tradesperson, none of which are officials, with or without a bill to pay", 3),
    ("a turn where the caller only reports what an authority or insurer wrote or decided, such as a letter that arrived or a notice that was sent, without speaking for that authority", 4),
    ("a turn that opens with just the institution's name and the word calling or here, such as a hospital ward, a family doctor's practice, a pharmacy, a health insurer or the town's water and power company, named in plain English", 3),
    ("a turn where the caller says our office or our department but never names the institution", 2),
    # replacements for the dropped rows: reported speech and precautionary blocks, and the shock side
    ("a turn where a relative or a stranger passes on what the police, a court, a bank or a hospital told them or wants, in the third person, without speaking for that institution", 4),
    ("a turn from a named bank about a card blocked purely as a precaution or after several wrong PIN entries, with no payment stopped and nothing else wrong", 3),
    ("a turn about a payment from her account that was stopped, flagged or not authorised, told calmly or with alarm", 2),
]

TRANSCRIPT_STYLES: list[tuple[str, int]] = [
    ("written cleanly, with normal capitals and punctuation", 1),
    ("written as whisper speech-to-text output made lowercase, with whisper's own commas, full stops and digits", 2),
    ("written as whisper speech-to-text output from a poor phone line: all lowercase, no punctuation, a word dropped or two merged, a sound-alike word swapped in, numbers as digits in one place and as words in another", 5),
]


def apply(config: dict, target: int) -> dict:
    syn = config["synthgen"]
    syn["train_generation_target"] = target
    syn["validation_instructions"] = VALIDATION
    for m in syn["mutators"]:
        if m["name"] == "situation":
            m["values"] = [v for v, _ in SITUATIONS]
            m["target_distribution"] = [w for _, w in SITUATIONS]
        elif m["name"] == "transcript_style":
            m["values"] = [v for v, _ in TRANSCRIPT_STYLES]
            m["target_distribution"] = [w for _, w in TRANSCRIPT_STYLES]
        elif m["name"] == "length":
            m["target_distribution"] = [3, 3, 1]
    return config
