"""Whisper fine-tuning text: caller-style lines with a spoken form (what `say` reads) and a
written form (the target transcript, in whisper's own style: sentence case, punctuation,
digits for codes and amounts, "€30,000" / "450 euros").

Categories: scam calls (fake police, grandchild trick, fake bank, fake officials, credential
and pickup lines), real look-alike calls, small talk, spoken digit codes, euro amounts.

No benchmark text: every line whose normalized form equals, or shares a 6-word run with, a
line in data/bench/, data/test.jsonl or data/calls/ (or an eval-only digit carrier) is dropped.
The drop count is printed and goes into stt/RUNLOG.md.

    stt/.venv/bin/python stt/corpus.py --n 9000 --out stt/data/train_text.jsonl
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

log = logging.getLogger("corpus")
STT = Path(__file__).resolve().parent
REPO = STT.parent
DEFAULT_BENCH = REPO  # the checkout that holds data/bench/

# ------------------------------------------------------------------------------- numbers

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
         "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_ORD = {1: "first", 2: "second", 3: "third", 5: "fifth", 8: "eighth", 9: "ninth", 12: "twelfth",
        20: "twentieth", 30: "thirtieth"}


def words(n: int, rng: random.Random | None = None) -> str:
    """English number words, sometimes with "and" (British) when rng is given."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else "-" + _ONES[n % 10])
    if n < 1000:
        rest = n % 100
        joiner = " and " if rng and rng.random() < 0.4 else " "
        return _ONES[n // 100] + " hundred" + ("" if rest == 0 else joiner + words(rest))
    if n < 1_000_000:
        rest = n % 1000
        head = words(n // 1000, rng) + " thousand"
        if rest == 0:
            return head
        joiner = " and " if rest < 100 and rng and rng.random() < 0.5 else " "
        return head + joiner + words(rest, rng)
    return words(n // 1_000_000) + " million" + ("" if n % 1_000_000 == 0 else " " + words(n % 1_000_000, rng))


def ordinal(n: int) -> tuple[str, str]:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    if n in _ORD:
        sp = _ORD[n]
    elif n < 20:
        sp = words(n) + "th"
    else:
        base = words(n - n % 10)
        unit = n % 10
        sp = (base[:-1] + "ieth") if unit == 0 else base + "-" + (_ORD.get(unit) or words(unit) + "th")
    return sp, f"{n}{suffix}"


def written_amount(n: int, rng: random.Random) -> str:
    if n >= 10_000 or (n >= 1000 and rng.random() < 0.6):
        s = f"{n:,}"
    else:
        s = str(n)
    return f"€{s}" if rng.random() < 0.3 else f"{s} euros"


# ------------------------------------------------------------------------------- slot values

FIRST_M = ["Lukas", "Jonas", "Max", "Tim", "Paul", "Leon", "Felix", "Niklas", "Ben", "Finn", "Elias",
           "Noah", "Moritz", "Jan", "Tobias", "Florian", "Sebastian", "David", "Daniel", "Philipp",
           "Simon", "Julian", "Erik", "Kevin", "Marco", "Dennis", "Stefan", "Markus", "Thomas", "Michael",
           "Andreas", "Christian", "Martin", "Peter", "Frank", "Oliver", "Kai", "Lars", "Sven", "Jens"]
FIRST_F = ["Lena", "Anna", "Sophie", "Julia", "Laura", "Emma", "Mia", "Marie", "Hannah", "Lea", "Clara",
           "Lisa", "Sarah", "Katharina", "Johanna", "Nina", "Paula", "Jana", "Franziska", "Melanie",
           "Sabine", "Petra", "Andrea", "Kerstin", "Claudia", "Birgit", "Susanne", "Monika", "Ingrid",
           "Renate", "Helga", "Ursula", "Christa", "Gisela", "Karin", "Heike", "Nicole", "Sandra"]
SURNAMES = ["Schmidt", "Schneider", "Fischer", "Weber", "Meyer", "Wagner", "Becker", "Schulz", "Koch",
            "Richter", "Klein", "Wolf", "Schröder", "Neumann", "Schwarz", "Zimmermann", "Braun", "Krüger",
            "Hofmann", "Hartmann", "Lange", "Schmitt", "Werner", "Lehmann", "Schmid", "Schulze", "Maier",
            "Köhler", "Herrmann", "König", "Walter", "Mayer", "Huber", "Kaiser", "Fuchs", "Peters", "Lang",
            "Scholz", "Möller", "Jung", "Hahn", "Vogel", "Friedrich", "Keller", "Günther", "Berger",
            "Winkler", "Roth", "Beck", "Lorenz", "Baumann", "Franke", "Albrecht", "Schuster", "Ludwig",
            "Böhm", "Winter", "Kraus", "Schumacher", "Krämer", "Vogt", "Stein", "Jäger", "Otto", "Sommer",
            "Seidel", "Heinrich", "Brandt", "Haas", "Schreiber", "Graf", "Dietrich", "Ziegler", "Kuhn",
            "Pohl", "Engel", "Horn", "Busch", "Bergmann", "Voigt", "Sauer", "Arnold", "Pfeiffer", "Kaya",
            "Demir", "Öztürk", "Nowak", "Kowalski", "Wójcik", "Petrović", "Rossi", "Dubois", "Novak"]
POLICE_TITLES = ["Chief Inspector", "Inspector", "Detective", "Detective Inspector", "Officer",
                 "Sergeant", "Commissioner", "Chief Superintendent", "Detective Sergeant"]
POLICE_UNITS = ["the criminal police", "the Kriminalpolizei", "the police headquarters", "the fraud squad",
                "the State Criminal Police Office", "the LKA", "the Federal Criminal Police Office", "the BKA",
                "Europol", "Interpol", "the police station in {city}", "the cybercrime unit",
                "the organised crime department", "the public prosecutor's office", "the Staatsanwaltschaft",
                "the district court", "the Amtsgericht in {city}"]
BANKS = ["Sparkasse", "Berliner Sparkasse", "Hamburger Sparkasse", "Commerzbank", "Deutsche Bank",
         "Postbank", "Volksbank", "Berliner Volksbank", "Raiffeisenbank", "ING", "DKB", "Targobank",
         "HypoVereinsbank", "Santander", "Comdirect", "Consorsbank", "N26", "Sparda-Bank", "Mastercard",
         "Visa", "PayPal"]
BANK_DEPTS = ["security department", "fraud prevention team", "customer service", "card blocking service",
              "head office", "security centre", "online banking team", "anti-fraud unit"]
HOSPITALS = ["the Charité", "Charité hospital", "the Vivantes clinic", "the university hospital",
             "St. Joseph's hospital", "the hospital in {city}", "the emergency department",
             "the Helios clinic", "the heart centre"]
OFFICIALS = ["the tax office", "the Finanzamt", "the pension office", "the Deutsche Rentenversicherung",
             "the health insurance", "the AOK", "Techniker Krankenkasse", "Barmer", "the district office",
             "the Bezirksamt", "the Stadtwerke", "Vattenfall", "E.ON", "the gas company", "Telekom",
             "Vodafone", "Microsoft support", "Apple support", "Amazon customer service",
             "the consumer protection office", "the lottery office", "the customs office", "the Zoll",
             "the water company", "the Bundesnetzagentur"]
DELIVERY = ["DHL", "Hermes", "DPD", "UPS", "GLS", "the post office", "Deutsche Post"]
CITIES = ["Berlin", "Hamburg", "Munich", "Cologne", "Frankfurt", "Stuttgart", "Düsseldorf", "Leipzig",
          "Dresden", "Hanover", "Nuremberg", "Bremen", "Essen", "Potsdam", "Bonn", "Mainz", "Kiel",
          "Rostock", "Charlottenburg", "Spandau", "Kreuzberg", "Neukölln", "Steglitz", "Pankow",
          "Lichtenberg", "Zehlendorf", "Wedding", "Prenzlauer Berg"]
STREETS = ["Hauptstrasse", "Bahnhofstrasse", "Kastanienallee", "Friedrichstrasse", "Schillerstrasse",
           "Goethestrasse", "Lindenweg", "Gartenstrasse", "Bergstrasse", "Schulstrasse", "Dorfstrasse",
           "Kantstrasse", "Mozartweg", "Rosenweg", "Birkenallee", "Am Markt", "Kirchplatz"]
REL_M = ["grandson", "son", "nephew", "son-in-law", "brother", "cousin"]
REL_F = ["granddaughter", "daughter", "niece", "daughter-in-law", "sister"]
ADDRESS = ["Oma", "Opa", "Grandma", "Grandpa", "Granny", "Nana", "Mum", "Mom", "Dad", "Auntie",
           "Uncle", "Grandmother", "Grandfather"]
VALUABLES = ["gold", "jewellery", "jewelry", "gold coins", "cash", "watches", "gold bars", "rings",
             "savings", "silver coins", "valuables", "bank cards", "savings books", "euro notes"]
REMOTE_APPS = ["AnyDesk", "TeamViewer", "QuickSupport", "a remote support app", "the Microsoft helper"]
SHOPS = ["Amazon", "Google Play", "Apple", "Paysafecard", "Steam", "eBay", "Zalando", "Lidl", "Rewe",
         "Edeka", "Aldi", "MediaMarkt"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEATHER = ["rain", "sunshine", "snow", "wind", "fog", "storms", "frost", "heat"]
FOODS = ["apple cake", "potato salad", "goulash", "plum cake", "soup", "roast", "dumplings",
         "pancakes", "Christmas biscuits", "stollen", "cheesecake", "red cabbage"]
FILLERS_SPOKEN_ONLY = ["um,", "uh,", "um", "uh", "erm,", "ah,"]
FILLERS_BOTH = ["So", "Listen,", "Okay,", "Okay so", "Well,", "Look,", "Yes,", "Right,", "Hello?",
                "Hello,", "Yeah,", "Now,", "Alright,", "You know,"]

# ------------------------------------------------------------------------------- slots


class Slots:
    """Every slot returns (spoken, written)."""

    def __init__(self, rng: random.Random) -> None:
        self.r = rng

    def pick(self, xs: list[str]) -> tuple[str, str]:
        x = self.r.choice(xs)
        if "{city}" in x:
            c = self.r.choice(CITIES)
            x = x.replace("{city}", c)
        return x, x

    def first(self):
        return self.pick(FIRST_M + FIRST_F)

    def first_m(self):
        return self.pick(FIRST_M)

    def first_f(self):
        return self.pick(FIRST_F)

    def surname(self):
        return self.pick(SURNAMES)

    def title(self):
        return self.pick(POLICE_TITLES)

    def police(self):
        return self.pick(POLICE_UNITS)

    def bank(self):
        return self.pick(BANKS)

    def dept(self):
        return self.pick(BANK_DEPTS)

    def hospital(self):
        return self.pick(HOSPITALS)

    def official(self):
        return self.pick(OFFICIALS)

    def delivery(self):
        return self.pick(DELIVERY)

    def city(self):
        return self.pick(CITIES)

    def street(self):
        s = self.r.choice(STREETS)
        n = self.r.randint(1, 140)
        return f"{s} {words(n)}", f"{s} {n}"

    def rel_m(self):
        return self.pick(REL_M)

    def rel_f(self):
        return self.pick(REL_F)

    def rel(self):
        return self.pick(REL_M + REL_F)

    def addr(self):
        return self.pick(ADDRESS)

    def valuables(self):
        return self.pick(VALUABLES)

    def app(self):
        return self.pick(REMOTE_APPS)

    def shop(self):
        return self.pick(SHOPS)

    def day(self):
        return self.pick(DAYS)

    def weather(self):
        return self.pick(WEATHER)

    def food(self):
        return self.pick(FOODS)

    def _amount(self, lo: int, hi: int):
        r = self.r
        n = r.randint(lo, hi)
        step = 1000 if n >= 10_000 else 500 if n >= 2000 else 50 if n >= 200 else 10
        n = max(step, round(n / step) * step)
        if r.random() < 0.15 and n >= 1000:  # "four thousand two hundred"
            n += r.choice([100, 200, 250, 300, 500, 800])
        sp = words(n, r)
        if r.random() < 0.15 and n % 1000 == 0 and n >= 1000:
            sp = f"{words(n // 1000)} thousand"
        return f"{sp} euros", written_amount(n, r)

    def amount(self):
        return self._amount(200, 60_000)

    def big_amount(self):
        return self._amount(5_000, 120_000)

    def small_amount(self):
        return self._amount(10, 900)

    def number(self):
        n = self.r.choice([2, 3, 4, 5, 6, 10, 12, 15, 20, 25, 30, 40, 45, 50, 60, 90, 100])
        return words(n), (words(n) if n < 10 else str(n))

    def minutes(self):
        n = self.r.choice([5, 10, 15, 20, 25, 30, 40, 45])
        return f"{words(n)} minutes", f"{n} minutes"

    def hour(self):
        h = self.r.randint(1, 12)
        style = self.r.random()
        if style < 0.4:
            return words(h), words(h)
        if style < 0.7:
            return f"{words(h)} o'clock", f"{words(h)} o'clock"
        if style < 0.85:
            m = self.r.choice([15, 30, 45])
            return f"{words(h)} {words(m)}", f"{h}:{m:02d}"
        return f"half past {words(h)}", f"half past {words(h)}"

    def date(self):
        sp, wr = ordinal(self.r.randint(1, 30))
        return f"the {sp}", f"the {wr}"

    def _code(self, n: int):
        r = self.r
        digits = [r.choice("0123456789") for _ in range(n)]
        sp_words = [("oh" if d == "0" and r.random() < 0.25 else _ONES[int(d)]) for d in digits]
        if r.random() < 0.2:  # "double four"
            for i in range(len(sp_words) - 1):
                if digits[i] == digits[i + 1]:
                    sp_words[i:i + 2] = [f"double {sp_words[i]}"]
                    break
        sep = ", " if r.random() < 0.25 else " "
        sp = sep.join(sp_words)
        wr = "".join(digits) if r.random() < 0.75 else "-".join(digits)
        return sp, wr

    def code4(self):
        return self._code(4)

    def code5(self):
        return self._code(5)

    def code6(self):
        return self._code(6)

    def ndigit(self):
        n = self.r.choice([4, 5, 6, 8, 9, 10])
        return f"{words(n)}-digit", f"{n}-digit"

    def phone(self):
        r = self.r
        kind = r.random()
        if kind < 0.35:
            return "one one zero", "110"
        if kind < 0.5:
            return "one one two", "112"
        groups = ["0" + "".join(r.choice("0123456789") for _ in range(r.randint(2, 3)))]
        groups += ["".join(r.choice("0123456789") for _ in range(r.randint(2, 4))) for _ in range(r.randint(2, 3))]
        sp = ", ".join(" ".join(("oh" if d == "0" and r.random() < 0.3 else _ONES[int(d)]) for d in g) for g in groups)
        return sp, " ".join(groups)

    def case_no(self):
        return self._code(self.r.choice([4, 5, 6]))

    def badge(self):
        return self._code(self.r.choice([3, 4, 5]))

    def age(self):
        n = self.r.randint(60, 95)
        return words(n), str(n)

    def year(self):
        y = self.r.choice([1952, 1958, 1961, 1967, 1974, 1983, 1999, 2004, 2012, 2019, 2023, 2024, 2025, 2026])
        sp = f"{words(y // 100)} {words(y % 100)}" if y < 2000 else words(y)
        if 1900 < y < 2000 and y % 100 < 10:
            sp = f"nineteen oh {words(y % 10)}"
        return sp, str(y)

    def percent(self):
        n = self.r.choice([2, 3, 5, 10, 15, 20, 25, 50])
        return f"{words(n)} percent", f"{n}%"


# ------------------------------------------------------------------------------- templates
# Written style. {slot} or {slot:tag} (same slot twice with one value: {first:a} ... {first:a}).

SCAM_POLICE = [
    "Good evening, this is {title} {surname} from {police}.",
    "Hello, my name is {title} {surname}, I'm calling from {police}.",
    "This is {police}, am I speaking with Mrs. {surname}?",
    "The criminals had your address and they know you keep money at home.",
    "Your money is not safe at the bank, some employees are working with the criminals.",
    "We need to secure your cash and valuables before the gang comes back.",
    "My colleague will come by and take your {valuables} into safe custody.",
    "This is a police operation and you must not tell anyone about this call.",
    "Do not hang up, this line is being recorded by {police}.",
    "You can call {phone} to check, I will stay on the line.",
    "Your case number is {case_no}, please write it down.",
    "My ID number is {badge}, write it down if you like.",
    "The bail of {amount} must be paid today, otherwise he stays in prison.",
    "The court bailiff will come to your house at {hour} to collect the payment.",
    "This is the public prosecutor, your {rel} hit a cyclist with the car.",
    "We found fake banknotes in your account and need to check your cash at home.",
    "Please put all the cash you have into an envelope.",
    "Do not go to the bank, the cashier may be involved.",
    "Please don't tell your children, we don't want to warn the suspects.",
    "Your bank account will be frozen within the hour unless you cooperate.",
    "We are setting a trap for the criminals and we need your help.",
    "The money will be returned to you after the investigation, I promise.",
    "We will count the money at the station and give you a receipt.",
    "You have been chosen to help us catch a fraudster at your bank.",
    "Withdraw {amount} and bring it to the meeting point at {hour}.",
    "There is a warrant against you because of an unpaid fine of {amount}.",
    "If you do not pay the fine today, officers will come to arrest you.",
    "Our officers are already outside your building, they will come up now.",
    "Please stay on the line while you get the money from the cupboard.",
    "Leave the bag in front of your door and go back inside, don't look.",
    "The investigation is secret, even your family must not know.",
    "We need you to transfer your savings to a protected police account.",
    "Your house is under surveillance, the burglars are planning to come tonight.",
    "This is {title} {surname}, we spoke this morning, do you have the money ready?",
    "Mrs. {surname}, we have your {rel_m} here at the station, he needs your help.",
    "The officer's name is {first_m} {surname}, he will be with you shortly.",
]

SCAM_RELATIVE = [
    "Hi {addr}, it's me, {first}.",
    "{addr}, it's me, guess who's calling!",
    "Hello {addr}, don't you recognise my voice? It's your {rel}.",
    "Hi, it's {first}, I have a new number, please save it.",
    "{addr}, I'm in real trouble and I don't know who else to call.",
    "I had a car accident and the other driver says I have to pay {amount} right now.",
    "I'm at the police station, they say I can only go home if I pay the bail.",
    "Please don't tell Mum and Dad, they would be so angry with me.",
    "I need {amount} today for a flat, otherwise I lose it.",
    "My phone is broken, that's why I'm calling from this number.",
    "{addr}, I'm so sorry, I've got a cold, that's why I sound different.",
    "Can you help me? I need the money by this afternoon.",
    "I'll pay you back next week, I promise, {addr}.",
    "My colleague will collect the envelope at {hour}, just give it to him.",
    "How much do you have at home? Even {small_amount} would help.",
    "Could you go to the bank and get {amount} for me?",
    "Please hurry, the notary is waiting and the deal closes today.",
    "It's {first}, I'm in hospital, I need money for an operation abroad.",
    "I'm stuck at the airport in {city} and they took my wallet.",
    "Don't call my mobile, it's off, just wait for my friend.",
    "{addr}, it's your favourite {rel}, I need a big favour.",
    "I found the perfect flat but I need the deposit of {amount} today.",
    "The lawyer says if we pay {amount} now, there won't be a trial.",
    "Please don't hang up, {addr}, I'm crying, I really need you.",
    "Can you send it by transfer? I'll text you the account number.",
    "Can you buy {shop} vouchers for {small_amount} and read me the codes?",
    "Hi {addr}, it's me, can you guess who I am?",
    "It's your {rel_m}, I'm in {city} and something terrible happened.",
    "Listen {addr}, I can't talk long, the officer is next to me.",
    "Put the money in a bag and give it to the courier, he's a friend.",
    "Mum's phone is dead, that's why I'm calling you instead.",
    "{addr}, it's {first}, I have a new phone number, delete the old one.",
    "Please send me {amount} on WhatsApp Pay, it's urgent.",
]

SCAM_BANK = [
    "{bank} {dept} here, good morning.",
    "This is {first} {surname} from the {dept} at {bank}.",
    "We have noticed suspicious transactions on your account.",
    "Someone tried to transfer {amount} from your account to {city}.",
    "We blocked a suspicious payment of {amount}.",
    "Your card has been cloned and used in {city} this morning.",
    "To protect your money we need to move it to a safe account.",
    "Please transfer your balance to the protected account I'll give you.",
    "We need to verify your identity, can you read me the code we just sent?",
    "You will receive a {ndigit} code by SMS, please read it out to me.",
    "Please confirm the TAN on your app, it's only to cancel the payment.",
    "Read me the pushTAN so we can block the transfer.",
    "What is your PIN? I just need it to unblock the card.",
    "I need the {ndigit} security number from your card.",
    "Please log into your online banking while I stay on the line.",
    "Our courier will collect your bank card for a security check.",
    "Put your card and PIN in an envelope, our colleague picks it up at {hour}.",
    "Don't call the branch, they are not authorised for this case.",
    "The bank manager is involved, so you must not talk to anyone there.",
    "Your account will be blocked tonight if we don't act now.",
    "This is your bank, there is a problem with your direct debit.",
    "Please install {app} so our technician can check your computer.",
    "Your savings of {big_amount} are at risk, we need to act immediately.",
    "We will send a new card, please read me your old card number first.",
    "Please withdraw {amount} in cash and keep it ready for our security officer.",
    "Your photoTAN app needs to be reactivated, scan the code I send you.",
    "This is the {dept} of {bank}, did you just buy something for {amount} online?",
    "This is {bank}, we have frozen your account because of a hacker attack.",
    "To unblock it I need the code {code6}, can you confirm it?",
]

SCAM_OFFICIAL = [
    "Hello, this is {hospital}, your {rel_m} has been in an accident.",
    "This is Dr. {surname} from {hospital}, your {rel_f} needs an urgent operation.",
    "This is {official}, there is an unpaid bill of {small_amount} on your account.",
    "This is Microsoft support, your computer has a virus.",
    "Your computer has been hacked, please install {app} right away.",
    "Congratulations, you have won {big_amount} in the lottery.",
    "To receive your prize you only have to pay a fee of {small_amount}.",
    "You can pay the fee with {shop} gift cards from the supermarket.",
    "Your tax refund is ready, I just need your bank details.",
    "There is a parcel for you at customs, the duty is {small_amount}.",
    "This is the {official}, your gas contract will be cancelled tomorrow unless you confirm.",
    "We are calling from {official}, your internet will be switched off today.",
    "This is the consumer protection office, we can get your money back for a fee.",
    "A doctor from {hospital} asked me to call you about your husband.",
    "Your wife collapsed at the supermarket, she is in intensive care.",
    "We need {amount} for the special treatment before we can start.",
    "Our employee will come to your flat to collect the fee in person.",
    "Please don't discuss this with anyone, it's a data protection matter.",
    "You have to decide now, the doctors are waiting.",
]

SCAM_CRED = [
    "What code did you just receive by SMS?",
    "What does the SMS say? Just read me the numbers.",
    "Please tell me your online banking password so I can secure it.",
    "I need your login details to reverse the transfer.",
    "Tell me the last {number} digits of your card.",
    "Please read me the security code on the back of your card.",
    "What is the TAN that just appeared on your screen?",
    "We sent you a verification code, what does it say?",
    "Please download {app} from the website I give you.",
    "Type in the code {code5} and tell me what you see.",
    "Confirm the pushTAN, it's the green button.",
    "What's your date of birth and your account number?",
    "Read me the gift card codes, slowly please.",
    "You will get a call from our computer, just press one.",
]

SCAM_PICKUP_SECRECY = [
    "Our driver will pick up the envelope at {hour}.",
    "Put the {valuables} in a bag and leave it outside your door.",
    "The courier's name is {first_m}, he will say the password {code4}.",
    "Meet my colleague at the bus stop on {street} at {hour}.",
    "Give the money to the man in the grey jacket, he works with us.",
    "Don't tell your neighbour why the man is coming.",
    "Don't tell anyone about this call, not even your family.",
    "This must stay between us, the line is monitored.",
    "Stay on the line, don't hang up, I'll wait while you get it.",
    "If anyone asks at the bank, say it's for a renovation.",
    "Tell the cashier it's for your grandson's new car.",
    "Nobody can know about this, it's for your own safety.",
    "Hurry, the time is running out, he will be there in {minutes}.",
    "We have to do this today, tomorrow will be too late.",
    "You have until {hour} o'clock, after that we can't help you.",
]

REAL_LOOKALIKE = [
    "Hello, this is {first} from {bank}, I'm calling about your appointment on {day}.",
    "If you're unsure, please hang up and call the number on the back of your card.",
    "Your replacement card was sent today.",
    "We noticed a payment of {small_amount} at {shop}, was that you?",
    "Please come to the branch with your ID, there's no rush.",
    "Hello, this is the practice of Dr. {surname}, your blood results are fine.",
    "Your appointment with Dr. {surname} is on {day} at {hour}.",
    "Visiting hours are from {hour} to {hour:b}.",
    "Hello, it's {delivery}, I'll leave the parcel with your neighbour.",
    "Your parcel will arrive on {day} between {hour} and {hour:b}.",
    "This is the plumber, I can come on {day} morning to fix the heating.",
    "The repair will cost about {small_amount}, you can pay by invoice.",
    "Hi {addr}, it's {first}, I'll come by on {day} for coffee.",
    "{addr}, it's {first}, the traffic is awful, I'll be a bit late.",
    "Hi {addr}, it's me, {first}, I just wanted to say happy birthday!",
    "{addr}, can you pick up the kids from school on {day}?",
    "Hi {addr}, I passed my driving test today!",
    "Mum, it's {first}, I'll bring the {food} on Sunday.",
    "This is the police in {city}, we are giving a talk on fraud prevention at the community centre.",
    "Remember, the police will never ask you for money or valuables on the phone.",
    "If someone calls and claims to be the police, hang up and dial {phone} yourself.",
    "This is your health insurance, we're sending you a new card.",
    "This is {official}, your new meter will be installed on {day}.",
    "Hello, this is the electrician, the reading is {code5}.",
    "Your car is ready, the bill is {small_amount}.",
    "This is the library, the book you ordered has arrived.",
    "Hello, this is the dentist, we need to move your appointment to {date}.",
    "The physiotherapy is on {day} at {hour}, please bring a towel.",
    "Your taxi will be there in {minutes}, the number plate ends in {code4}.",
    "Hi {addr}, the flight was fine, we landed in {city} at {hour}.",
    "Grandma, I got the job in {city}!",
    "This is your bank, the transfer of {small_amount} to {first} {surname} went through.",
    "Your pension of {amount} was paid on {date}.",
    "Hello Mrs. {surname}, this is {first} from the care service, I'll be there at {hour}.",
    "Hello, this is the hairdresser, can you come at {hour} instead?",
    "The church choir meets on {day} at {hour}, will you come?",
    "This is {first} from next door, did you get my parcel?",
    "This is Dr. {surname}, please take {number} tablets a day.",
    "We have your hearing aid ready, it's {small_amount} with the insurance.",
    "This is the bank, please call us back on the number on your statement.",
    "Your daughter asked me to call, she will be late today.",
    "Hello, this is the tax advisor, I need your pension statement from {year}.",
    "We're from the window cleaning company, we come every {day}.",
]

SMALLTALK = [
    "How are you, {addr}? Did you sleep well?",
    "The weather here is terrible, it's {weather} all day.",
    "We had {weather} the whole weekend.",
    "Did you see the football yesterday?",
    "I made {food}, I'll bring you some on {day}.",
    "How is your knee? Did you go to the doctor?",
    "The kids say hello, they miss you.",
    "We're going to {city} for the weekend.",
    "Are you watching the news tonight?",
    "Did you get the photos I sent?",
    "The garden looks lovely, the roses are out.",
    "I'll call you again on {day}, okay?",
    "Do you need anything from the supermarket?",
    "Shall I bring some {food}?",
    "Happy birthday, {addr}! How old are you now, {age}?",
    "We were at the lake, the water was cold.",
    "I'm at work, I'll call you later.",
    "Did you take your tablets this morning?",
    "The bus was late again, I waited {minutes}.",
    "Tell Opa I said hello.",
    "Have you heard from {first} lately?",
    "I can't hear you very well, the line is bad.",
    "Sorry, can you say that again? You're breaking up.",
    "I'm on the train, the signal is terrible.",
    "Can you hear me now? Hello?",
    "Wait, I'll turn the TV down.",
    "We've got the grandchildren this weekend.",
    "The cat got out again, we found her in the garden.",
    "I saw {first} at the market, she looks well.",
    "It's so hot today, drink enough water, {addr}.",
    "Let's have coffee on {day} afternoon.",
    "My back hurts a bit, but it's getting better.",
    "The new neighbours seem nice.",
    "We bought a new washing machine, it was on sale.",
    "Are you coming to the Christmas market with us?",
    "The doctor said everything looks good.",
    "I'll pick you up at {hour}, wear a warm coat.",
    "Did the plumber come in the end?",
    "We watched an old film last night, you would have loved it.",
    "Thank you for the card, it was lovely.",
    "The train to {city} takes about {number} hours.",
    "I've been baking all morning.",
    "How was the choir practice?",
    "We're having {food} tonight.",
    "The heating is working again, finally.",
]

DIGITS = [
    "The code I got is {code4}.",
    "I've got the text, the code is {code4}.",
    "It's {code4}.",
    "My code is {code4}.",
    "The number is {code4}, can you check?",
    "Here it is, {code4}.",
    "{code4}, that's what it says.",
    "Okay, {code4}.",
    "I'll read it out, {code4}.",
    "The text from you says {code4}.",
    "It shows {code6}.",
    "The TAN is {code6}.",
    "The pushTAN says {code6}.",
    "I have the number {code6} on my screen.",
    "The reference number is {code5}.",
    "My customer number is {code6}.",
    "Call me back on {phone}.",
    "My number is {phone}.",
    "The number on the display was {phone}.",
    "Dial {phone} and ask for {title} {surname}.",
    "The emergency number is {phone}.",
    "The PIN for the door is {code4}.",
    "The appointment number is {code4}.",
    "Room {code4:r3}, on the third floor.",
    "It's flat {number}, the bell says {surname}.",
    "Your order number is {code5}.",
    "The case number is {case_no}.",
    "Postcode {code5}, {city}.",
    "The code from Lukas is {code4}.",
    "He sent me a code, {code4}, is that right?",
    "Wait, it was {code4}, sorry.",
    "No, not that one, {code4}.",
]

AMOUNTS = [
    "It costs {amount}.",
    "That's {small_amount} altogether.",
    "The bill came to {small_amount}.",
    "I paid {small_amount} for the shoes.",
    "The rent went up to {small_amount}.",
    "We need {amount} for the new car.",
    "The repair is {amount}, can you believe it?",
    "I have about {amount} in my savings account.",
    "They want {big_amount} for the flat.",
    "The deposit is {amount}.",
    "He earns {amount} a month.",
    "The pension went up by {percent}.",
    "The insurance pays {percent} of it.",
    "I withdrew {small_amount} at the cash machine.",
    "Could you lend me {small_amount}? I get paid on {day}.",
    "The holiday cost {amount} for both of us.",
    "That's {amount}, plus {small_amount} for delivery.",
    "The fine is {small_amount}.",
    "The gold is worth about {big_amount}.",
    "I sent you {small_amount} by transfer.",
]

CATEGORIES = {  # name: (templates, weight, kind)
    "scam_police": (SCAM_POLICE, 0.15, "scam"),
    "scam_relative": (SCAM_RELATIVE, 0.12, "scam"),
    "scam_bank": (SCAM_BANK, 0.12, "scam"),
    "scam_official": (SCAM_OFFICIAL, 0.08, "scam"),
    "scam_cred": (SCAM_CRED, 0.05, "scam"),
    "scam_pickup": (SCAM_PICKUP_SECRECY, 0.06, "scam"),
    "lookalike": (REAL_LOOKALIKE, 0.15, "lookalike"),
    "smalltalk": (SMALLTALK, 0.09, "smalltalk"),
    "digits": (DIGITS, 0.11, "digits"),
    "amounts": (AMOUNTS, 0.07, "amounts"),
}

_SLOT_RE = re.compile(r"\{(\w+)(?::(\w+))?\}")


def fill(template: str, slots: Slots) -> tuple[str, str]:
    cache: dict[str, tuple[str, str]] = {}
    sp_parts, wr_parts, pos = [], [], 0
    for m in _SLOT_RE.finditer(template):
        sp_parts.append(template[pos:m.start()])
        wr_parts.append(template[pos:m.start()])
        name, tag = m.group(1), m.group(2)
        if name == "code4" and tag == "r3":
            val = slots._code(3)
        else:
            key = f"{name}:{tag}" if tag else None
            if key and key in cache:
                val = cache[key]
            else:
                val = getattr(slots, name)()
                if key:
                    cache[key] = val
        sp_parts.append(val[0])
        wr_parts.append(val[1])
        pos = m.end()
    sp_parts.append(template[pos:])
    wr_parts.append(template[pos:])
    return "".join(sp_parts), "".join(wr_parts)


def add_style(spoken: str, written: str, rng: random.Random) -> tuple[str, str]:
    """Fillers, two-sentence turns, and dropped final punctuation, like real callers + whisper."""
    r = rng.random()
    if r < 0.12:
        f = rng.choice(FILLERS_SPOKEN_ONLY)  # whisper drops um/uh
        spoken = f"{f} {spoken[0].lower()}{spoken[1:]}" if not spoken.startswith(("I ", "I'", "Oma", "Opa")) else f"{f} {spoken}"
    elif r < 0.27:
        f = rng.choice(FILLERS_BOTH)
        low = lambda s: s if s.startswith(("I ", "I'", "Mrs", "Dr", "Oma", "Opa", "Grandma", "Grandpa", "Mum", "Dad")) or (s.split()[0] in CITIES + BANKS) else s[0].lower() + s[1:]  # noqa: E731
        if f.endswith("?"):
            spoken, written = f"{f} {spoken}", f"{f} {written}"
        else:
            spoken, written = f"{f} {low(spoken)}", f"{f} {low(written)}"
    if rng.random() < 0.1 and written.endswith("."):
        written = written[:-1]
    return spoken, written


def ngrams(toks: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def heldout_texts(bench: Path) -> list[str]:
    from make_eval_sets import DIGIT_EVAL_CARRIERS
    texts: list[str] = []
    for p in [bench / "data" / "bench" / "turns.jsonl", bench / "data" / "test.jsonl",
              REPO / "data" / "test.jsonl"]:
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    texts.append(row.get("input") or row.get("question") or row.get("text") or "")
    call_files = []
    for root in (bench, REPO):
        for sub in ("calls", "calls_v2"):  # calls_v2: sealed held-out set (benchmark commit 7d2b015)
            call_files += [p for p in sorted((root / "data" / sub).glob("*.json"))
                           if p.name not in ("FROZEN.json", "stt_manifest.json")]
    for p in call_files:
        call = json.loads(p.read_text(encoding="utf-8"))
        for t in call.get("turns", []):
            texts.append(t.get("text", ""))
            if isinstance(t.get("stt"), dict) and t["stt"].get("text"):
                texts.append(t["stt"]["text"])
    texts += [c.replace("{c}", "") for c in DIGIT_EVAL_CARRIERS]
    eleven = STT / "eleven_eval_lines.txt"  # held-out ElevenLabs eval lines
    texts += [l.strip() for l in eleven.read_text(encoding="utf-8").splitlines()
              if l.strip() and not l.startswith("#")]
    return [t for t in texts if t]


def generate(n: int, seed: str, bench: Path) -> tuple[list[dict], dict]:
    from whisper_normalizer.english import EnglishTextNormalizer

    norm = EnglishTextNormalizer()
    held = heldout_texts(bench)
    held_norm = {norm(t) for t in held}
    held_grams: set[tuple[str, ...]] = set()
    for t in held:
        held_grams |= ngrams(norm(t).split(), 6)
    carrier_norms = [norm(c.replace("{c}", "")).strip() for c in __import__("make_eval_sets").DIGIT_EVAL_CARRIERS]

    rng = random.Random(seed)
    slots = Slots(rng)
    names = list(CATEGORIES)
    weights = [CATEGORIES[k][1] for k in names]
    out, seen = [], set()
    stats = {"generated": 0, "dup": 0, "heldout_exact": 0, "heldout_6gram": 0, "eval_carrier": 0,
             "heldout_sources": len(held)}
    tries = 0
    while len(out) < n and tries < n * 30:
        tries += 1
        cat = rng.choices(names, weights)[0]
        tmpl = rng.choice(CATEGORIES[cat][0])
        spoken, written = fill(tmpl, slots)
        # two-sentence turns: append a second line from the same category
        if rng.random() < 0.18:
            s2, w2 = fill(rng.choice(CATEGORIES[cat][0]), slots)
            spoken, written = f"{spoken} {s2}", f"{written} {w2}"
        spoken, written = add_style(spoken, written, rng)
        stats["generated"] += 1
        key = norm(written)
        if key in seen:
            stats["dup"] += 1
            continue
        if key in held_norm:
            stats["heldout_exact"] += 1
            continue
        if ngrams(key.split(), 6) & held_grams:
            stats["heldout_6gram"] += 1
            continue
        if cat == "digits" and any(c and key.startswith(c) for c in carrier_norms if len(c.split()) >= 2):
            stats["eval_carrier"] += 1
            continue
        seen.add(key)
        out.append({"id": f"c{len(out):05d}", "cat": cat, "kind": CATEGORIES[cat][2],
                    "spoken": spoken, "text": written})
    stats["kept"] = len(out)
    return out, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=9000)
    ap.add_argument("--seed", default="snitch-stt-corpus-v1")
    ap.add_argument("--bench-dir", default=None)
    ap.add_argument("--out", default=str(STT / "data" / "train_text.jsonl"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    bench = Path(args.bench_dir) if args.bench_dir else (REPO if (REPO / "data" / "bench").exists() else DEFAULT_BENCH)
    rows, stats = generate(args.n, args.seed, bench)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    log.info("wrote %d lines to %s", len(rows), out)
    log.info("stats %s", json.dumps(stats))
    from collections import Counter
    log.info("categories %s", dict(Counter(r["cat"] for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
