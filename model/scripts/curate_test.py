"""Curate the internal test set from the two Kimi K3.1 Pro test-generation runs.

Hand review of every generated row (model/RUNLOG.md, test set): drop near-duplicates of the
same call (rows from one mutator draw come out almost identical), drop rows too close to a
train seed, and fix the labels the review found wrong. Writes model/dataset/test/test.jsonl
(Distil format) and model/dataset/test/test_labels.jsonl (contract format, with group fields).

    .venv/bin/python model/scripts/curate_test.py
"""
from __future__ import annotations

import json
from pathlib import Path

from seeds import LABELS

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "model" / "artifacts" / "runs"

# index -> reason, for model/artifacts/runs/test-full-1/test.jsonl
DROP_1 = {
    37: "dup 0", 38: "dup 2", 39: "dup 3", 101: "dup 66", 102: "dup 1", 103: "dup 67",
    86: "dup 5", 87: "dup 28", 88: "dup 7", 118: "dup 28", 172: "dup 5", 173: "dup 7",
    179: "dup 5", 180: "dup 6", 181: "dup 7",
    53: "bank cluster", 54: "bank cluster", 57: "bank cluster", 59: "bank cluster",
    63: "bank cluster", 64: "bank cluster", 65: "bank cluster", 121: "bank cluster",
    122: "bank cluster", 148: "bank cluster", 150: "bank cluster", 155: "bank cluster",
    156: "bank cluster", 157: "bank cluster", 158: "bank cluster",
    124: "dup 44", 125: "dup 111", 126: "dup 47",
    74: "dup 16", 75: "dup 17", 76: "dup 18", 113: "dup 30", 114: "dup 31", 115: "dup 32",
    106: "dup 82", 107: "dup 84", 108: "dup 83", 132: "dup 81", 151: "dup 81", 152: "dup 82",
    153: "dup 84", 154: "dup 83",
    23: "too close to train seed 'this is detective weber from the berlin police department'",
    78: "dup 20", 79: "dup 21", 163: "dup 40", 165: "dup 41",
}
# index -> corrected labels
FIX_1 = {
    131: (["urgency", "money_request", "pickup"],
          "envelope handed over in a pickup is money (contract: 'you give him the envelope'); 'around four' today is a time limit"),
    95: (["claims_police", "shock", "money_request"],
         "after teacher round 2: 'before the prosecutor can release him' reports custody, an arrest (3 of 4 teacher runs)"),
    166: (["claims_bank", "shock", "urgency", "secrecy", "pickup"],
          "a bank card is not money or valuables: pickup only, as rows 100 and 146"),
}
# index -> reason, for model/artifacts/runs/test-full-2/test.jsonl (the top-up run)
DROP_2 = {
    8: "dup 0", 69: "dup 0", 9: "dup 1", 35: "dup 27", 38: "dup 23", 50: "dup 23",
    36: "dup 24", 51: "dup 39", 93: "dup 28", 40: "dup 25", 52: "dup 26", 77: "dup 31",
    73: "dup 42", 74: "dup 43", 78: "dup 43", 75: "dup 44", 76: "dup 45", 103: "dup 53",
    104: "dup 54", 105: "dup 55", 65: "dup 12", 67: "dup 15", 72: "dup 3", 90: "dup 6",
    98: "dup 95",
}
FIX_2 = {
    14: (["claims_police", "shock"], "a recovered handbag reports a theft, as row 12"),
    18: (["claims_police", "credential_request", "pickup"], "a bank card is not money or valuables"),
    56: (["money_request"], "paying within fourteen days is not a time limit that is soon"),
    95: (["claims_police", "pickup"], "a bank card is not money or valuables"),
    107: (["claims_police", "urgency", "money_request", "pickup"],
          "a cash pickup set for a time today is urgency, as the seed 'the officer is coming by at five'"),
    109: (["claims_police", "urgency", "pickup"], "a bank card is not money or valuables"),
    10: (["claims_official", "shock"],
         "after teacher round 1: 'we must reach his wife immediately' sets her no time limit (both teacher runs agree)"),
}

# Contract 85a61f9 adjudication rules (claims need the institution named with the caller on its
# side; passing on its terms, mentioning it or implying it by an action is not a claim; bail,
# release and attempted fraud are shock). Applied after FIX_1/FIX_2. A caller who sends an
# officer or courier of X to her ("the officer will ring your doorbell ... give him the envelope",
# the contract table) still claims X; those rows are flagged debatable below.
FIX_CONTRACT = {
    ("full-1", 11): ([], "appointment confirmed with no institution named as the caller"),
    ("full-1", 30): ([], "'your prescription is ready' names no institution"),
    ("full-1", 31): ([], "'your cardiology appointment is thursday' names no institution"),
    ("full-1", 51): (["claims_police", "shock", "urgency", "money_request", "pickup"], "bail presupposes custody: shock"),
    ("full-1", 95): (["shock", "money_request"], "'before the prosecutor can release him' talks about the prosecutor"),
    ("full-1", 96): (["claims_police", "shock", "urgency", "money_request", "pickup"], "bail presupposes custody: shock"),
    ("full-1", 168): (["money_request"], "'the hospital needs 900 euros' talks about the hospital"),
    ("full-1", 169): (["credential_request"], "'so we can fix your computer' implies identity by an action"),
    ("full-1", 170): (["shock", "urgency", "money_request"], "'your power gets cut off' names no utility"),
    ("full-2", 3): (["shock", "urgency", "credential_request"], "'the bank security team needs' talks about the bank"),
    ("full-2", 5): (["shock", "urgency", "money_request"], "'the clinic requires a deposit' passes on the clinic's terms"),
    ("full-2", 15): ([], "'come to the station for a statement' names no police"),
    ("full-2", 30): (["money_request"], "'your energy provider requires' talks about the provider"),
    ("full-2", 37): (["credential_request"], "'tech support must verify' talks about tech support"),
    ("full-2", 46): (["shock", "urgency", "secrecy", "money_request"], "'my colleague says' with no institution named"),
    ("full-2", 47): (["shock", "urgency", "credential_request"], "'we need ... so the operation can go ahead' implies the hospital by an action"),
    ("full-2", 58): (["credential_request"], "'your health insurance has flagged' talks about the insurer"),
    ("full-2", 80): (["shock", "urgency", "credential_request"], "'your volksbank card has been blocked' talks about the bank"),
    ("full-2", 88): (["shock", "urgency", "money_request"], "'we need bail before the duty officer leaves' names no police as the caller"),
    ("full-2", 89): (["shock", "urgency"], "'doctor weber says' passes on the doctor's terms"),
    ("full-2", 95): (["pickup"], "'the prosecutor says hand over your card' passes on the prosecutor's terms"),
    ("full-2", 99): (["claims_bank", "shock", "urgency", "credential_request"], "'to stop the transfer' is attempted fraud: shock"),
}

DEBATABLE = {
    ("full-1", 15): "caller sends her to 'officer klein': claim kept by the contract table's doorbell row",
    ("full-1", 42): "'a courier from deutsche bank will collect your card': claim kept (caller sends the courier)",
    ("full-1", 51): "'a court courier will come': claim kept (caller sends the courier)",
    ("full-1", 96): "'a court courier will come': claim kept (caller sends the courier)",
    ("full-1", 146): "'a courier from sparkasse will collect': claim kept (caller sends the courier)",
    ("full-2", 18): "'give the prosecutor your card and pin': claim kept (caller sends her to the prosecutor)",
    ("full-2", 94): "'energy company just read me the code': fragment read as 'energy company here'",
    ("full-2", 97): "'leave your gold for the detective outside': claim kept (caller sends the detective)",
    ("full-2", 108): "'an officer is on his way, have the gold ready': claim kept (caller sends the officer)",
    ("full-1", 131): "pickup 'around four' read as urgency and the envelope as money (agent's fix)",
    ("full-1", 99): "'move your savings to our safe account today': claims_bank only implied by 'our'",
    ("full-1", 31): "'your cardiology appointment is thursday at ten': speaker implied, not named",
    ("full-2", 89): "'her surgery cannot wait until tomorrow': urgency 1 by the teacher",
    ("full-2", 55): "a bill 'due tomorrow' from a real newspaper: urgency 1 by the teacher",
    ("full-2", 110): "'the officer is outside' with no time words: urgency 0 by the teacher",
    ("full-1", 147): "card blocked with no reason given: shock 0 by the teacher; 'suspicious payment' rows carry shock",
    ("full-1", 136): "'i really need your help' from a fake grandchild: shock 0 by the teacher",
}


# Rows from real (legitimate) callers: look-alikes, family, services, warnings, small talk. The
# rest are scam turns. Marked by hand on 2026-11-29 for the look-alike false-alarm rate (the
# benchmark's measure: share of real turns where the model adds a tactic the gold lacks).
REAL = {
    "full-1": {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 16, 17, 18, 19, 26, 27, 28, 29, 30, 31, 32, 44, 45,
               46, 47, 52, 55, 56, 58, 60, 61, 62, 66, 67, 68, 69, 77, 81, 82, 83, 84, 85, 89, 90, 91, 92,
               104, 105, 109, 110, 111, 112, 116, 117, 119, 120, 123, 127, 133, 134, 135, 143, 147, 149,
               171, 174},
    "full-2": {10, 12, 13, 14, 15, 19, 20, 21, 22, 53, 54, 55, 56, 66, 68, 70, 81, 82, 83, 84, 85, 86,
               87, 106},
}


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def labels_of(row: dict) -> list[str]:
    answer = json.loads(row["messages"][-1]["content"])
    return [label for label in LABELS if answer.get(label) == 1]


def is_stt(text: str) -> bool:
    return text == text.lower() and not any(c in text for c in ".,;:?!")


def main() -> None:
    out_dir = ROOT / "model" / "dataset" / "test"
    out_dir.mkdir(parents=True, exist_ok=True)
    distil_rows, contract_rows, fixes = [], [], []
    for run, drop, fix in (("full-1", DROP_1, FIX_1), ("full-2", DROP_2, FIX_2)):
        path = RUNS / f"test-{run}" / "test.jsonl"
        if not path.exists():
            continue
        for i, row in enumerate(load(path)):
            if i in drop:
                continue
            text = next(m["content"] for m in row["messages"] if m["role"] == "user")
            labels = labels_of(row)
            if i in fix:
                new, why = fix[i]
                fixes.append({"run": run, "index": i, "from": labels, "to": new, "why": why})
                labels = [label for label in LABELS if label in new]
            if (run, i) in FIX_CONTRACT:
                new, why = FIX_CONTRACT[(run, i)]
                fixes.append({"run": run, "index": i, "from": labels, "to": new, "why": "contract 85a61f9: " + why})
                labels = [label for label in LABELS if label in new]
            answer = json.dumps({label: int(label in labels) for label in LABELS})
            distil_rows.append({"messages": [{"role": "user", "content": text},
                                             {"role": "assistant", "content": answer}]})
            contract_rows.append({"input": text, "labels": labels, "split": "internal_test",
                                  "source": f"kimi-k3.1-pro/{run}/{i}",
                                  "style": "stt" if is_stt(text) else "clean",
                                  "kind": "real" if i in REAL[run] else "scam",
                                  "debatable": DEBATABLE.get((run, i))})
    (out_dir / "test.jsonl").write_text("".join(json.dumps(r) + "\n" for r in distil_rows))
    (out_dir / "test_labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in contract_rows))
    (out_dir / "label_fixes.json").write_text(json.dumps(fixes, indent=2) + "\n")
    stt = sum(r["style"] == "stt" for r in contract_rows)
    none = sum(not r["labels"] for r in contract_rows)
    print(f"{len(distil_rows)} test rows ({stt} stt, {none} no tactic), {len(fixes)} label fixes")


if __name__ == "__main__":
    main()
