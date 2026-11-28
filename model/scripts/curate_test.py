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

DEBATABLE = {
    ("full-1", 131): "pickup 'around four' read as urgency and the envelope as money (agent's fix)",
    ("full-1", 99): "'move your savings to our safe account today': claims_bank only implied by 'our'",
    ("full-1", 31): "'your cardiology appointment is thursday at ten': speaker implied, not named",
    ("full-1", 168): "'the hospital needs 900 euros for your husband': implies illness, so shock? teacher runs split 1:1",
    ("full-2", 89): "'her surgery cannot wait until tomorrow': urgency 1 by the teacher",
    ("full-2", 55): "a bill 'due tomorrow' from a real newspaper: urgency 1 by the teacher",
    ("full-2", 110): "'the officer is outside' with no time words: urgency 0 by the teacher",
    ("full-1", 147): "card blocked with no reason given: shock 0 by the teacher; 'suspicious payment' rows carry shock",
    ("full-1", 136): "'i really need your help' from a fake grandchild: shock 0 by the teacher",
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
            answer = json.dumps({label: int(label in labels) for label in LABELS})
            distil_rows.append({"messages": [{"role": "user", "content": text},
                                             {"role": "assistant", "content": answer}]})
            contract_rows.append({"input": text, "labels": labels, "split": "internal_test",
                                  "source": f"kimi-k3.1-pro/{run}/{i}",
                                  "style": "stt" if is_stt(text) else "clean",
                                  "debatable": DEBATABLE.get((run, i))})
    (out_dir / "test.jsonl").write_text("".join(json.dumps(r) + "\n" for r in distil_rows))
    (out_dir / "test_labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in contract_rows))
    (out_dir / "label_fixes.json").write_text(json.dumps(fixes, indent=2) + "\n")
    stt = sum(r["style"] == "stt" for r in contract_rows)
    none = sum(not r["labels"] for r in contract_rows)
    print(f"{len(distil_rows)} test rows ({stt} stt, {none} no tactic), {len(fixes)} label fixes")


if __name__ == "__main__":
    main()
