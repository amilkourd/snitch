"""Greedy near-duplicate filter for Distil rows.

Keeps a row only when its normalised caller turn is less similar than --threshold
(difflib ratio on word lists) to every row kept before it and to every row of --against
(e.g. the train seeds, so the test set never repeats them).

    .venv/bin/python model/scripts/dedupe.py in.jsonl out.jsonl --threshold 0.7 --against data/train.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
from difflib import SequenceMatcher


def norm(text: str) -> list[str]:
    words = re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split()
    return [w for w in words if w not in {"uh", "um", "so", "like", "yeah", "well", "oh"}]


def user_text(row: dict) -> str:
    if "input" in row:
        return row["input"]
    return next(m["content"] for m in row["messages"] if m["role"] == "user")


def similar(a: list[str], b: list[str]) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("src")
    parser.add_argument("dst")
    parser.add_argument("--threshold", type=float, default=0.7)
    parser.add_argument("--against", action="append", default=[])
    args = parser.parse_args()

    reference = [norm(user_text(json.loads(l))) for f in args.against for l in open(f) if l.strip()]
    kept: list[tuple[list[str], str]] = []
    dropped = 0
    for line in open(args.src):
        row = json.loads(line)
        words = norm(user_text(row))
        if any(similar(words, ref) >= args.threshold for ref in reference) or \
           any(similar(words, k) >= args.threshold for k, _ in kept):
            dropped += 1
            continue
        kept.append((words, line))
    with open(args.dst, "w") as out:
        out.writelines(line for _, line in kept)
    print(f"kept {len(kept)}, dropped {dropped}")


if __name__ == "__main__":
    main()
