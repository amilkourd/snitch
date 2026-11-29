"""Markdown tables from stt/results/*.json (one row per model, one column per eval set).

    stt/.venv/bin/python stt/report.py stock stock+prompt stock+hotwords ft-base-v1
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RES = Path(__file__).resolve().parent / "results"
HELD_OUT = ["bench_turns", "bench_calls", "bench_calls_v2", "eleven_eval_phone", "vox_german_phone",
            "vox_accented_phone", "libri_clean_phone"]
DEV = ["dev_phone"]
CLEAN = ["bench_clean", "libri_clean", "eleven_eval", "vox_german", "vox_accented"]


HYP = Path(__file__).resolve().parent / "data" / "eval_out"


def load(name: str) -> dict:
    return json.loads((RES / f"{name}.json").read_text())


def capped(name: str, sets: list[str]) -> dict[str, tuple[float, int]]:
    """WER with each line's edits capped at its reference length, and the number of runaway lines
    (hypothesis more than twice the reference length: repetition loops / hallucinations)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from eval_wer import edits, normalize
    out = {}
    for s in sets:
        p = HYP / f"{name}__{s}.jsonl"
        if not p.exists():
            continue
        e = n = loops = 0
        for line in p.read_text().splitlines():
            r = json.loads(line)
            ref, hyp = normalize(r["ref"]).split(), normalize(r["hyp"]).split()
            e += min(edits(ref, hyp), len(ref))
            n += len(ref)
            loops += len(hyp) > 2 * max(1, len(ref))
        out[s] = (e / max(1, n), loops)
    return out


def capped_table(names: list[str], sets: list[str]) -> str:
    rows = ["| model | " + " | ".join(sets) + " | runaway lines |", "|---" * (len(sets) + 2) + "|"]
    for n in names:
        c = capped(n, sets)
        rows.append(f"| {n} | " + " | ".join(f"{c[s][0]:.3f}" if s in c else "" for s in sets)
                    + f" | {sum(v[1] for v in c.values())} |")
    return "\n".join(rows)


def table(names: list[str], sets: list[str], key: str = "wer") -> str:
    rows = ["| model | " + " | ".join(sets) + " |", "|---" * (len(sets) + 1) + "|"]
    for n in names:
        d = load(n)["sets"]
        rows.append(f"| {n} | " + " | ".join(f"{d[s][key]:.3f}" if s in d and key in d[s] else "" for s in sets) + " |")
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


def pooled(names: list[str], sets: list[str]) -> str:
    """Critical recall pooled over sets (hits / said across all of them), with the number of terms."""
    rows = ["| model | sets | critical terms said | pooled critical recall | pooled WER (mean of sets) |",
            "|---|---|---|---|---|"]
    for n in names:
        d = load(n)["sets"]
        have = [s for s in sets if s in d and "crit_said" in d[s]]
        said = sum(d[s]["crit_said"] for s in have)
        hit = sum(d[s]["crit_said"] * d[s]["crit_recall"] for s in have)
        wer = sum(d[s]["wer"] for s in have) / max(1, len(have))
        rows.append(f"| {n} | {len(have)} | {said} | {hit / max(1, said):.3f} | {wer:.3f} |")
    return "\n".join(rows)


def main() -> int:
    names = sys.argv[1:]
    print("Held-out, phone channel (WER):\n")
    print(table(names, HELD_OUT))
    print("\nClean speech, no phone line (WER):\n")
    print(table(names, CLEAN))
    print("\nCritical-word recall (scam-deciding words and numbers, stt/critical.py):\n")
    print(table(names, HELD_OUT + CLEAN, key="crit_recall"))
    print("\nDev set (own lines, unseen voices, round-2 channel; selection only): WER / critical recall\n")
    print(table(names, DEV) + "\n\n" + table(names, DEV, key="crit_recall"))
    print("\nSame, each line's errors capped at its length (one runaway line can't dominate):\n")
    print(capped_table(names, HELD_OUT + CLEAN))
    print("\nDigits (OTP) and CPU latency per turn (bench_turns, mean audio "
          f"{load(names[0])['sets'].get('bench_turns', {}).get('audio_mean_s', 0):.1f} s):\n")
    print(digits_latency(names))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
