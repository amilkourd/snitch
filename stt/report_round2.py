"""Round-2 tables: phone builds (whisper.cpp q5_0 + Core ML encoder) on every held-out set.

    stt/.venv/bin/python stt/report_round2.py all-stock-base all-ft-base-v3 ... > stt/data/report_round2.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report  # noqa: E402

BENCH_CH = ["bench_turns", "bench_calls", "bench_calls_v2", "eleven_eval_phone", "vox_german_phone",
            "vox_accented_phone", "libri_clean_phone"]
MOBILE = ["bench_mobile", "bench_calls_v2_mobile", "eleven_eval_mobile", "libri_clean_mobile", "vox_german_mobile"]
CLEAN = ["bench_clean", "libri_clean"]


def both(names: list[str], sets: list[str]) -> str:
    rows = ["| model | " + " | ".join(sets) + " |", "|---" * (len(sets) + 1) + "|"]
    for n in names:
        d = report.load(n)["sets"]
        cells = [f"{d[s]['wer']:.3f} / {d[s]['crit_recall']:.3f}" if s in d else "" for s in sets]
        rows.append(f"| {n.removeprefix('all-')} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def main() -> int:
    names = sys.argv[1:]
    print("Pooled critical-word recall, benchmark channel (7 held-out sets):\n")
    print(report.pooled(names, BENCH_CH).replace("| all-", "| "))
    print("\nPooled critical-word recall, mobile channel (5 held-out sets):\n")
    print(report.pooled(names, MOBILE).replace("| all-", "| "))
    print("\nPer set, benchmark channel (WER / critical recall):\n")
    print(both(names, BENCH_CH))
    print("\nPer set, mobile channel (WER / critical recall):\n")
    print(both(names, MOBILE))
    print("\nClean speech and digits (WER / critical recall; codes = spoken OTP codes read right):\n")
    rows = ["| model | bench_clean | libri_clean | digits | codes right | dev (WER / crit) |", "|---|---|---|---|---|---|"]
    for n in names:
        d = report.load(n)["sets"]
        f = lambda s: f"{d[s]['wer']:.3f} / {d[s]['crit_recall']:.3f}" if s in d else ""  # noqa: E731
        rows.append(f"| {n.removeprefix('all-')} | {f('bench_clean')} | {f('libri_clean')} | {f('digits')} | "
                    f"{d['digits']['code_acc']:.1%} | {f('dev_phone')} |")
    print("\n".join(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
