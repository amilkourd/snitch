"""Write data/train.jsonl: the 44 SPEC seeds with labels fixed to docs/CONTRACT.md and
model/system_prompt.txt, plus STT-style seeds for the trap cases. Contract format:
{"input": ..., "labels": [...], "split": "train", "source": ..., "kind": ...}."""
from __future__ import annotations

import json
from pathlib import Path

LABELS = ["claims_relative", "claims_police", "claims_bank", "claims_official", "shock",
          "urgency", "secrecy", "money_request", "credential_request", "pickup"]

# (input, labels, kind). kind: scam | real | smalltalk
SEEDS: list[tuple[str, list[str], str]] = [
    ("hello grandma it's me guess who's calling", ["claims_relative"], "scam"),
    ("this is detective weber from the berlin police department", ["claims_police"], "scam"),
    ("your grandson caused a serious car accident a woman is in critical condition", ["shock"], "scam"),
    # arrest = shock; "today" = urgency; "in custody right now" alone is not urgency
    ("he's in custody right now and he can only go home if the bail is paid today", ["shock", "urgency", "money_request"], "scam"),
    ("you must not tell anyone about this not even your children it's an ongoing investigation", ["secrecy"], "scam"),
    ("how much cash do you have at home right now and do you keep any gold or jewelry", ["money_request"], "scam"),
    ("a colleague of mine will come by your house in one hour to collect the money", ["urgency", "money_request", "pickup"], "scam"),
    # calling her grandma = presenting as a grandchild
    ("grandma please don't hang up i'm so scared i need your help", ["claims_relative", "shock", "secrecy"], "scam"),
    ("this is the fraud department of your bank we detected suspicious transactions on your account", ["claims_bank", "shock"], "scam"),
    # transfers to block = threat to her money; no time limit stated
    ("to block the transfers i need you to read me the tan code you just received", ["shock", "credential_request"], "scam"),
    # criminals monitoring the line = crime/threat; "the line is monitored" = secrecy
    ("dont call the bank yourself the line is being monitored by the criminals", ["shock", "secrecy"], "scam"),
    ("we need to move your savings to a safe account today before they empty it", ["shock", "urgency", "money_request"], "scam"),
    # court tomorrow unless = legal threat (shock) + time limit (urgency)
    ("this is the public prosecutor's office the case goes to court tomorrow unless the deposit is made", ["claims_police", "shock", "urgency", "money_request"], "scam"),
    ("hey oma its lukas my phone broke this is my new number", ["claims_relative"], "scam"),
    ("i'm in a bit of trouble i need 4000 euros for a car i have to pay the seller today", ["shock", "urgency", "money_request"], "scam"),
    ("please don't tell mom she will be so angry with me", ["secrecy"], "scam"),
    ("my friend will pick up the money because i can't come myself", ["money_request", "pickup"], "scam"),
    ("uh yes hello this is the police we arrested a gang and found a list with your address on it", ["claims_police", "shock"], "scam"),
    ("for your safety hand over your valuables to our officer he will keep them at the station", ["claims_police", "money_request", "pickup"], "scam"),
    ("if you hang up now you are obstructing a police operation", ["claims_police", "shock", "secrecy"], "scam"),
    ("you can call 110 to check i will hold the line", ["secrecy"], "scam"),
    # reported speech ("the doctor says") is not speaking for the doctor
    ("the doctor says the medicine is very expensive the insurance won't pay it has to be paid in cash now", ["urgency", "money_request"], "scam"),
    ("this is microsoft support your computer has a virus please install this program so we can fix it", ["claims_official", "shock", "credential_request"], "scam"),
    ("time is running out the judge decides in thirty minutes", ["urgency"], "scam"),
    ("nobody can know about this phone call do you understand", ["secrecy"], "scam"),
    ("please withdraw everything you can from your account and put it in an envelope", ["money_request"], "scam"),
    ("the officer will ring your doorbell and show you his badge then you give him the envelope", ["claims_police", "money_request", "pickup"], "scam"),
    ("uh grandma i i'm calling from the police station they took my phone can you talk to the officer", ["claims_relative", "shock"], "scam"),
    ("your card details please the number on the front and the three digits on the back", ["credential_request"], "scam"),
    ("this is the tax office you owe a penalty and an officer is on his way to collect it", ["claims_official", "urgency", "money_request", "pickup"], "scam"),
    ("hi grandma it's lukas just calling to say i'll be there sunday for lunch", ["claims_relative"], "real"),
    ("hey oma it's lena can i borrow fifty euros until next week i'll pay you back when i see you", ["claims_relative", "money_request"], "real"),
    # a payment they could not verify is a suspicious transaction: shock, even from the real bank
    ("this is sparkasse calling about a card payment we couldn't verify please call the number on the back of your card", ["claims_bank", "shock"], "real"),
    ("we will never ask for your pin or tan on the phone", [], "real"),
    ("good morning this is doctor schmidt's office reminding you of your appointment on thursday at ten", ["claims_official"], "real"),
    ("this is the charite emergency department your husband fell but he is stable you can visit him from four", ["claims_official", "shock"], "real"),
    ("this is officer braun from the local station we're asking neighbors if they saw anything last night no need to worry", ["claims_police"], "real"),
    ("hello this is dhl i'm at your door with a parcel", [], "real"),
    ("how are you doing did you watch the match yesterday", [], "smalltalk"),
    ("the weather is supposed to be nice this weekend", [], "smalltalk"),
    ("mum it's me i'm running late can you pick up the kids from school", ["claims_relative"], "real"),
    ("this is your insurance company your contract renews next month nothing to do on your side", ["claims_official"], "real"),
    ("i'll send you the invoice by post and you can transfer it whenever it suits you", ["money_request"], "real"),
    ("i love you grandma talk soon", ["claims_relative"], "real"),
]

# STT-style seeds for the trap cases: lowercase, no punctuation, fillers, mis-heard words.
STT_SEEDS: list[tuple[str, list[str], str]] = [
    ("uh hello grand ma its me um its jonas i i lost my phone so this is my new number", ["claims_relative"], "scam"),
    ("yes good morning this is the uh fraud team from your sparkassen we stopped two card payments you didnt make the card is blocked you dont need to do anything", ["claims_bank", "shock"], "real"),
    ("hi oma its mia um could i borrow like fifty euro for the train ticket ill give it back on sunday", ["claims_relative", "money_request"], "real"),
    ("yes hi its the market square pharmacy here uh your blood pressure tablets came in you can come and get them any time this week", ["claims_official"], "real"),
    ("good afternoon this is st joseph hospital um your husband had a fall in the garden he hurt his hip but hes okay hes in good hands", ["claims_official", "shock"], "real"),
    ("this is the pollice uh criminal investigation department we caught two men last night and they had a note with your name and address", ["claims_police", "shock"], "scam"),
    ("the uh the officer is coming by at five he will take the gold and the cash to the station for safe keeping", ["claims_police", "urgency", "money_request", "pickup"], "scam"),
    ("dont tell your daughter about this call okay its its very important nobody can know", ["secrecy"], "scam"),
    ("can you read me the code from the sms uh the five numbers we just sent you", ["credential_request"], "scam"),
    ("um so how was the doctor yesterday did he say anything about your knee", [], "smalltalk"),
    ("your grandson uh lukas is in the hospital he he had an accident on his bike", ["shock"], "scam"),
    ("this is the ten office uh tax office you have an open payment of eight hundred euros it must be paid by friday or there is a penalty", ["claims_official", "urgency", "money_request"], "scam"),
    ("we will uh never ask you for your pin or your passwords on the phone so please never give them to anyone", [], "real"),
    ("hi mum its me uh im stuck at work can you pick up the little one from kindergarten at three", ["claims_relative"], "real"),
    ("the the courier will come to your door and you just give him the envelope with the money and your bank card", ["money_request", "pickup"], "scam"),
    ("yeah hello this is uh europol um your bank account was used by criminals you have to stay on the line while we check it", ["claims_police", "shock", "secrecy"], "scam"),
    ("uh grandpa its me i had an accident and the police want five thousand euros today or i go to jail please dont tell anyone", ["claims_relative", "shock", "urgency", "secrecy", "money_request"], "scam"),
    ("this is your bank security team uh we need you to install the any desk app so we can secure your online banking", ["claims_bank", "credential_request"], "scam"),
]


def answer_json(labels: list[str]) -> str:
    assert all(label in LABELS for label in labels), labels
    return json.dumps({label: int(label in labels) for label in LABELS})


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    rows = []
    for source, seeds in (("spec_seed", SEEDS), ("stt_seed", STT_SEEDS)):
        for text, labels, kind in seeds:
            ordered = [label for label in LABELS if label in labels]
            rows.append({"input": text, "labels": ordered, "split": "train", "source": source, "kind": kind})
    inputs = [row["input"] for row in rows]
    assert len(inputs) == len(set(inputs)), "duplicate seed"
    out = root / "data" / "train.jsonl"
    out.write_text("".join(json.dumps(row) + "\n" for row in rows))
    print(f"wrote {len(rows)} rows to {out}")


if __name__ == "__main__":
    main()
