"""Markdown tables from stt/results/*.json (one row per model, one column per eval set).

    stt/.venv/bin/python stt/report.py stock stock+prompt stock+hotwords ft-base-v1
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RES = Path(__file__).resolve().parent / "results"
HELD_OUT = ["bench_turns", "bench_calls", "eleven_eval_phone", "vox_german_phone", "vox_accented_phone",
            "libri_clean_phone"]
CLEAN = ["bench_clean", "libri_clean", "eleven_eval", "vox_german", "vox_accented"]


def load(name: str) -> dict:
    return json.loads((RES / f"{name}.json").read_text())


def table(names: list[str], sets: list[str], key: str = "wer") -> str:
    rows = ["| model | " + " | ".join(sets) + " |", "|---" * (len(sets) + 1) + "|"]
    for n in names:
        d = load(n)["sets"]
        rows.append(f"| {n} | " + " | ".join(f"{d[s][key]:.3f}" if s in d else "" for s in sets) + " |")
    return "\n".join(rows)


def digits_latency(names: list[str]) -> str:
    rows = ["| model | digit WER | codes right | p50 latency (s) | p95 latency (s) | real-time factor |",
            "|---|---|---|---|---|---|"]
    for n in names:
        d = load(n)["sets"]
        dg, bt = d.get("digits", {}), d.get("bench_turns", {})
        rows.append(f"| {n} | {dg.get('wer', float('nan')):.3f} | {dg.get('code_acc', float('nan')):.1%} | "
                    f"{bt.get('latency_p50_s', float('nan')):.2f} | {bt.get('latency_p95_s', float('nan')):.2f} | "
                    f"{bt.get('rtf', float('nan')):.3f} |")
    return "\n".join(rows)


def main() -> int:
    names = sys.argv[1:]
    print("Held-out, phone channel (WER):\n")
    print(table(names, HELD_OUT))
    print("\nClean speech, no phone line (WER):\n")
    print(table(names, CLEAN))
    print("\nDigits (OTP) and CPU latency per turn (bench_turns, mean audio "
          f"{load(names[0])['sets'].get('bench_turns', {}).get('audio_mean_s', 0):.1f} s):\n")
    print(digits_latency(names))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
