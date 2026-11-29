"""Drop train rows that share a 6-word run with the benchmark, using the benchmark's hashed
blocklist (bench_6gram_sha1.txt from `python -m eval.leak_guard blocklist`: hashes only, no
benchmark text).
Normalization is the benchmark's eval/leak_guard.py: lowercase, curly apostrophe -> ', words =
runs of [a-z0-9'], 6 consecutive words joined by one space, sha1 hex.

    .venv/bin/python model/scripts/leak_filter.py <blocklist> <in.jsonl> <out.jsonl>
"""
from __future__ import annotations

import hashlib
import json
import re
import sys


def runs(text: str, n: int = 6) -> list[str]:
    w = re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))
    return [" ".join(w[i:i + n]) for i in range(len(w) - n + 1)]


def user_text(row: dict) -> str:
    if "input" in row:
        return row["input"]
    return next(m["content"] for m in row["messages"] if m["role"] == "user")


def main() -> None:
    blocklist, src, dst = sys.argv[1:4]
    block = {l.strip() for l in open(blocklist) if l.strip() and not l.startswith("#")}
    kept, dropped = [], 0
    for line in open(src):
        row = json.loads(line)
        if any(hashlib.sha1(r.encode("utf-8")).hexdigest() in block for r in runs(user_text(row))):
            dropped += 1
            continue
        kept.append(line)
    open(dst, "w").writelines(kept)
    print(f"{src}: kept {len(kept)}, dropped {dropped} sharing a 6-word run with the benchmark")


if __name__ == "__main__":
    main()
