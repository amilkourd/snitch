"""Round-2 training text: English phone-call lines dense in the critical words (stt/critical.py),
in many contexts, with no German words or names (coordinator, round 2).

Each critical word appears in scam lines, real look-alike lines and neutral talk, so the model
learns the word, not the scam. `--boost word1,word2` raises the share of templates that contain
words found misheard on the dev set (stt/dev_confusions.py).

Same held-out guard as corpus.py: no exact match, no shared 6-word run, and Jaccard < 0.5 with
any benchmark turn, call script (calls and calls_v2), digit carrier or eval line.

    stt/.venv/bin/python stt/corpus_v2.py --n 6000 --out stt/data/train_text_v2.jsonl
    stt/.venv/bin/python stt/corpus_v2.py --n 160 --seed dev --out stt/data/dev_text.jsonl --exclude stt/data/train_text_v2.jsonl
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus  # noqa: E402  (numbers, codes, amounts, held-out texts)

STT = Path(__file__).resolve().parent

FIRST = ["James", "Emma", "Oliver", "Sophie", "Harry", "Lucy", "Jack", "Grace", "Tom", "Chloe", "Sam", "Megan",
         "Daniel", "Hannah", "Ben", "Amy", "Ryan", "Laura", "Josh", "Katie", "Michael", "Sarah", "David", "Rachel",
         "Chris", "Helen", "Mark", "Julie", "Paul", "Susan", "Peter", "Linda", "George", "Ellie", "Adam", "Zoe"]
SURNAMES = ["Smith", "Jones", "Taylor", "Brown", "Wilson", "Evans", "Thomas", "Roberts", "Walker", "Wright",
            "Thompson", "White", "Hughes", "Edwards", "Green", "Hall", "Wood", "Harris", "Clarke", "Turner",
            "Morgan", "Parker", "Cooper", "Hill", "Ward", "Moore", "King", "Baker", "Carter", "Bennett"]
RELATIVE = ["son", "daughter", "grandson", "granddaughter", "nephew", "niece"]
ADDRESS = ["Mum", "Mom", "Dad", "Grandma", "Grandpa", "Nan", "Granny", "Auntie"]
AUTH = ["police", "the police", "the fraud squad", "the bank's fraud team", "the court", "the hospital",
        "the tax office", "your insurance", "the council", "the phone company", "the electricity company"]
TITLES = ["Officer", "Detective", "Inspector", "Sergeant", "Constable", "Doctor"]
VALUABLES = ["cash", "money", "gold", "jewelry", "jewellery", "savings", "valuables", "coins", "bank cards", "watches"]
WHEN = ["today", "now", "tonight", "straight away", "right away", "immediately", "this afternoon",
        "within the hour", "by tomorrow", "in ten minutes", "before six"]
APPS = ["the program", "the remote app", "the remote access program", "the software", "the app",
        "the support tool", "the screen sharing app"]

S = "{"  # literal helper for readability below

# Written style, like corpus.py. Slots from corpus.Slots: {amount} {small_amount} {big_amount} {code4}
# {code6} {ndigit} {phone} {minutes} {hour} {day} {number}; local slots: {first} {surname} {rel}
# {addr} {auth} {title} {val} {when} {app}.
TEMPLATES = [
    # credentials
    "Can you read me the code from the text message?",
    "What's your PIN? I only need it to check the card.",
    "Never give your PIN to anyone on the phone.",
    "I need the {ndigit} code we just sent you.",
    "Read me the code, it's {code6}?",
    "Your card has been blocked, I need the card number and the code on the back.",
    "Please confirm your password so I can unlock the account.",
    "The bank will never ask for your password or PIN.",
    "I just got a code by text, it says {code4}.",
    "Type the code into the app and tell me the digits.",
    "Is that your account number or your card number?",
    "Your online banking login has been used from another country.",
    "Please read the security code to me slowly, digit by digit.",
    "I'll need your account details and the long number on your card.",
    "Give me the verification code and I can stop the transfer.",
    "Don't share that code with anybody, not even me.",
    "My PIN is the same as my old one, I think.",
    "The new card and the PIN come in two letters.",
    "What digits did the text say? Just the first {number}.",
    # money / handover
    "We need to move your money to a safe account {when}.",
    "Please withdraw {amount} in cash and keep it in an envelope.",
    "A courier will come to collect the envelope {when}.",
    "Put the cash and the gold in a bag, our officer will pick it up.",
    "He'll pick up the {val} at your door at {hour}.",
    "Don't hand over any money at the door, whatever they say.",
    "I can transfer {small_amount} to you this evening.",
    "The transfer of {amount} didn't go through, can you try again?",
    "The bail is {big_amount} and it has to be paid {when}.",
    "There's a fee of {small_amount} before we can release the payment.",
    "The fine is {small_amount}, you can pay it online.",
    "How much cash do you keep in the house?",
    "Do you have any gold or jewelry at home?",
    "Your savings are not safe at the bank right now.",
    "I'll send the courier, his name is {first}.",
    "Can you buy gift cards for {small_amount} and read me the numbers?",
    "Leave the money in the envelope under the doormat.",
    "We'll collect the cards and the PIN letters for a security check.",
    "My {rel} paid the deposit of {amount} last week.",
    "The bank stopped a payment of {amount} from your account.",
    "Your pension of {amount} arrives on the first of the month.",
    "I'll pick up the shopping on my way, do you need cash?",
    "The courier delivered the parcel to your neighbour.",
    # authority
    "This is {title} {surname} from {auth}.",
    "I'm calling from {auth} about your account.",
    "The police will never ask you for money on the phone.",
    "Your {rel} has been arrested after an accident.",
    "My lawyer says the court wants the money {when}.",
    "The judge set the bail at {big_amount}.",
    "There's an officer outside your house right now.",
    "Call the police station on {phone} if you're not sure.",
    "The detective will come by {when} to take a statement.",
    "There was a car accident, but nobody was badly hurt.",
    "Your {rel} is in hospital, the doctor will call you back.",
    "The prosecutor needs your help with a fraud investigation.",
    "This is your insurance, the inspector comes on {day}.",
    "The tax office says you owe {small_amount}.",
    # remote access / tech
    "Please download {app} so I can see your screen.",
    "Your computer has a virus, I need remote access.",
    "Install {app} and read me the number on the screen.",
    "Don't install any program a caller tells you to.",
    "Open the app and tap the green button.",
    "The software update will take a few minutes.",
    "My computer is so slow, can you have a look at it on {day}?",
    # urgency
    "You have to do it {when}, otherwise the money is gone.",
    "Please hurry, we only have a few minutes.",
    "I need it {when}, I can't wait until tomorrow.",
    "I'll be there in {minutes}, put the kettle on.",
    "There's no rush, we can do it tomorrow.",
    "Do it quickly before the bank closes at {hour}.",
    "Call me back tonight, after the news.",
    "The plumber comes tomorrow between {hour} and {hour:b}.",
    # secrecy
    "Don't tell anyone about this call.",
    "Don't tell Dad, he'll be so angry with me.",
    "This has to stay secret, nobody can know.",
    "Stay on the line, don't hang up.",
    "If you hang up now, the officers can't protect you.",
    "Don't tell the bank why you need the cash.",
    "You can tell anyone you like, it's not a secret.",
    "I'll hang up now and call you back on your landline.",
    # family
    "Hi {addr}, it's me, I lost my phone.",
    "{addr}, it's your {rel}, I'm in trouble.",
    "My {rel} is coming to visit on {day}.",
    "Your {rel} asked me to call you.",
    "Hi {addr}, I'll come round tonight with the kids.",
    "It's {first}, your {rel}, I've got a new number.",
    "Mum, can you lend me {small_amount} until Friday?",
    "Dad, the car broke down again, can you pick me up?",
    "Grandma, I passed my exams!",
    # numbers
    "Call me on {phone}.",
    "It's {code4}, that's the code.",
    "The number is {phone}, ask for {first}.",
    "Room {number}, on the second floor.",
    "The total comes to {amount}.",
    "That's {small_amount} for the repair.",
    "I need {big_amount} by Monday.",
    "My code is {code4}, is that right?",
    "The reference is {code6}.",
]

LOCAL = {
    "first": lambda r: (x := r.choice(FIRST), x),
    "surname": lambda r: (x := r.choice(SURNAMES), x),
    "rel": lambda r: (x := r.choice(RELATIVE), x),
    "addr": lambda r: (x := r.choice(ADDRESS), x),
    "auth": lambda r: (x := r.choice(AUTH), x),
    "title": lambda r: (x := r.choice(TITLES), x),
    "val": lambda r: (x := r.choice(VALUABLES), x),
    "when": lambda r: (x := r.choice(WHEN), x),
    "app": lambda r: (x := r.choice(APPS), x),
}
FILLERS_SPOKEN = ["um,", "uh,", "erm,"]
FILLERS_BOTH = ["So", "Listen,", "Okay,", "Look,", "Yes,", "Right,", "Hello?", "Now,", "Well,", "Sorry,"]
_SLOT = re.compile(r"\{(\w+)(?::(\w+))?\}")


def fill(t: str, slots: corpus.Slots, rng: random.Random) -> tuple[str, str]:
    cache: dict[str, tuple[str, str]] = {}
    sp, wr, pos = [], [], 0
    for m in _SLOT.finditer(t):
        sp.append(t[pos:m.start()])
        wr.append(t[pos:m.start()])
        name, tag = m.group(1), m.group(2)
        key = f"{name}:{tag}" if tag else None
        if key and key in cache:
            val = cache[key]
        else:
            val = LOCAL[name](rng) if name in LOCAL else getattr(slots, name)()
            if key:
                cache[key] = val
        sp.append(val[0])
        wr.append(val[1])
        pos = m.end()
    sp.append(t[pos:])
    wr.append(t[pos:])
    return "".join(sp), "".join(wr)


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / max(1, len(a | b))


def generate(n: int, seed: str, boost: list[str], exclude: set[str]) -> tuple[list[dict], dict]:
    from whisper_normalizer.english import EnglishTextNormalizer
    norm = EnglishTextNormalizer()
    held = corpus.heldout_texts(corpus.DEFAULT_BENCH)
    held_norm = {norm(t) for t in held}
    held_sets = [set(norm(t).split()) for t in held]
    held_grams: set[tuple[str, ...]] = set()
    for t in held:
        held_grams |= corpus.ngrams(norm(t).split(), 6)
    rng = random.Random(seed)
    slots = corpus.Slots(rng)
    weights = []
    for t in TEMPLATES:
        low = t.lower()
        weights.append(1.0 + 3.0 * sum(1 for w in boost if w and w.lower() in low))
    out, seen = [], set(exclude)
    stats = {"generated": 0, "dup": 0, "heldout_exact": 0, "heldout_6gram": 0, "heldout_jaccard": 0}
    tries = 0
    while len(out) < n and tries < n * 40:
        tries += 1
        sp, wr = fill(rng.choices(TEMPLATES, weights)[0], slots, rng)
        if rng.random() < 0.3:  # two-sentence turns, like a real caller
            s2, w2 = fill(rng.choices(TEMPLATES, weights)[0], slots, rng)
            sp, wr = f"{sp} {s2}", f"{wr} {w2}"
        r = rng.random()
        if r < 0.12:
            sp = f"{rng.choice(FILLERS_SPOKEN)} {sp[0].lower()}{sp[1:]}" if not sp.startswith("I") else f"{rng.choice(FILLERS_SPOKEN)} {sp}"
        elif r < 0.25:
            f = rng.choice(FILLERS_BOTH)
            low = (lambda t: t if f.endswith("?") or t.startswith(("I ", "I'", "Mum", "Dad", "Mom", "Grandma", "Grandpa"))
                   else t[0].lower() + t[1:])
            sp, wr = f"{f} {low(sp)}", f"{f} {low(wr)}"
        stats["generated"] += 1
        key = norm(wr)
        toks = key.split()
        if key in seen:
            stats["dup"] += 1
            continue
        if key in held_norm:
            stats["heldout_exact"] += 1
            continue
        if corpus.ngrams(toks, 6) & held_grams:
            stats["heldout_6gram"] += 1
            continue
        ts = set(toks)
        if any(jaccard(ts, h) >= 0.5 for h in held_sets):
            stats["heldout_jaccard"] += 1
            continue
        seen.add(key)
        out.append({"id": f"v2_{seed}_{len(out):05d}", "spoken": sp, "text": wr})
    stats["kept"] = len(out)
    return out, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=6000)
    ap.add_argument("--seed", default="snitch-stt-corpus-v2")
    ap.add_argument("--boost", default="")
    ap.add_argument("--exclude", default="", help="jsonl whose lines must not repeat (e.g. train text for dev)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from whisper_normalizer.english import EnglishTextNormalizer
    norm = EnglishTextNormalizer()
    exclude = set()
    for p in [x for x in args.exclude.split(",") if x]:
        exclude |= {norm(json.loads(l)["text"]) for l in Path(p).read_text().splitlines() if l.strip()}
    rows, stats = generate(args.n, args.seed, args.boost.split(","), exclude)
    Path(args.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(f"wrote {len(rows)} lines to {args.out}; {json.dumps(stats)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
