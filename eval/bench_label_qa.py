"""P7a label screen on the benchmark with Gemini Decision 1 (needs GEMINI_API_KEY).

    python -m eval.bench_label_qa      # -> data/bench/label_qa.md (rows for the human to re-check)

Flags a row when Decision 1 disagrees at p >= 0.8: a tactic missing but p(yes) >= 0.8, or a tactic
present but p(yes) <= 0.2. It only points the human reviewer at rows; it never changes a label.
"""

from __future__ import annotations

import logging

from eval.common import BENCH, LABELS, build_adapters, load_turns, timed

log = logging.getLogger("bench_label_qa")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    (ad,) = build_adapters(["gemini-decision-1"], [], 20.0)
    ok, why = ad.available()
    if not ok:
        log.error("Decision 1 not available: %s", why)
        return 1
    rows = load_turns("clean")
    lines = ["# P7a label screen (Gemini Decision 1)", "",
             "Rows where Decision 1 disagrees with a label at p >= 0.8. Check each; the labels are not changed.", "",
             "| id | caller turn | labels | Decision 1 says |", "|---|---|---|---|"]
    flagged = 0
    for r in rows:
        p = timed(ad, r["input"])
        if p.error:
            log.warning("%s: %s", r["id"], p.error)
            continue
        miss = [f"+{l} ({p.scores[l]:.2f})" for l in LABELS if l not in r["labels"] and p.scores[l] >= 0.8]
        extra = [f"-{l} ({p.scores[l]:.2f})" for l in LABELS if l in r["labels"] and p.scores[l] <= 0.2]
        if miss or extra:
            flagged += 1
            lines.append(f"| {r['id']} | {r['input']} | {', '.join(r['labels']) or '—'} | {' '.join(miss + extra)} |")
    (BENCH / "label_qa.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log.info("%d of %d rows flagged -> data/bench/label_qa.md", flagged, len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
