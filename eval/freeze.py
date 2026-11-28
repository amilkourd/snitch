"""Freeze the benchmark after the human label review: records the file hashes in data/bench/FROZEN.json.

    python -m eval.freeze --reviewer "<who checked the labels>"

From then on every eval run checks the hashes and warns if the benchmark was modified, and the
evolution chart only compares runs on this exact version. History lines from older benchmark
versions are dropped from eval/out/history.jsonl.
"""

from __future__ import annotations

import argparse
import json
from datetime import date

from eval.common import FROZEN, OUT, bench_hashes, load_calls, load_turns, read_jsonl


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reviewer", required=True)
    args = ap.parse_args()
    h = bench_hashes()
    FROZEN.write_text(json.dumps({
        "frozen_on": date.today().isoformat(), "reviewed_by": args.reviewer, **h,
        "n_rows": len(load_turns("clean")), "n_stt_rows": len(load_turns("stt")), "n_calls": len(load_calls()),
        "rule": "Do not edit data/bench/ or data/calls/ after this. Any change = a new benchmark version.",
    }, indent=1) + "\n")
    hist = OUT / "history.jsonl"
    if hist.exists():
        keep = [l for l in read_jsonl(hist) if l.get("bench") == (h["turns"] if l.get("level") == "turn" else h["calls"])]
        hist.write_text("".join(json.dumps(l) + "\n" for l in keep))
    print(f"frozen: turns {h['turns']}, calls {h['calls']} -> {FROZEN}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
