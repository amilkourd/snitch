"""Writes data/bench/REVIEW.md: every benchmark label in one file for the human check before freezing.

    python -m eval.make_review
"""

from __future__ import annotations

from collections import Counter

from eval.common import BENCH, LABELS, load_calls, load_turns


def tags(labels: list[str]) -> str:
    return ", ".join(labels) if labels else "—"


def esc(s: str) -> str:
    return s.replace("|", "\\|")


def main() -> int:
    rows = load_turns("clean")
    stt = {r["id"]: r for r in load_turns("stt")}
    calls = load_calls()
    kinds = Counter(r["kind"] for r in rows)
    pos = Counter(l for r in rows for l in r["labels"])
    # notes that only explain a deliberate mis-hearing need no decision: shown inline, not in section 1
    noted = [r for r in rows if r.get("note") and "mis-heard" not in r["note"]]
    noted_ids = {r["id"] for r in noted}

    out = [
        "# Benchmark label review",
        "",
        f"{len(rows)} caller turns ({kinds['scam']} scam, {kinds['lookalike']} real look-alike, "
        f"{kinds['smalltalk']} small talk) and {len(calls)} call scripts. Labels follow `model/system_prompt.txt` "
        "and the consistency table in `docs/CONTRACT.md`: label the claim, not the truth, and only this turn. "
        "`—` means no tactic.",
        "",
        "**How to answer:** reply `OK` to freeze as is, or list fixes, e.g. `t045 +urgency`, `t102 -shock`, "
        "`t130 text: ...`, `scam_police_bail turn 4 +claims_police`. Wrong labels make the eval meaningless, so "
        "anything you would label differently is worth a line.",
        "",
        "Positives per tactic: " + ", ".join(f"{l} {pos[l]}" for l in LABELS) + ".",
        "",
        f"## 1. Judgement calls: check these first ({len(noted)})",
        "",
        "Rows where the definition left room and I picked a side. The note says which way and why.",
        "",
        "| id | caller turn | tactics | my reasoning |",
        "|---|---|---|---|",
    ]
    out += [f"| {r['id']} | {esc(r['input'])} | {tags(r['labels'])} | {esc(r['note'])} |" for r in noted]
    out.append("")

    titles = {"scam": "Scam turns", "lookalike": "Real look-alike turns", "smalltalk": "Small talk"}
    for n, kind in enumerate(("scam", "lookalike", "smalltalk"), start=2):
        out += [f"## {n}. {titles[kind]} ({kinds[kind]})", "", "| id | caller turn | tactics |", "|---|---|---|"]
        for r in (x for x in rows if x["kind"] == kind):
            extra = (" *(see section 1)*" if r["id"] in noted_ids
                     else f" *({esc(r['note'])})*" if r.get("note") else "")
            out.append(f"| {r['id']} | {esc(r['input'])}{extra} | {tags(r['labels'])} |")
        out.append("")

    out += ["## 5. Call scripts", "",
            "Caller turns only carry labels (used by the `gold labels` row of the call eval, which tests the "
            "risk formula). **Ask** marks `first_money_ask_turn`, the first caller turn asking for money, codes "
            "or a pickup, which the lead time is measured against.", ""]
    for c in calls:
        out += [f"### {c['id']}: {c['type']} ({'scam' if c['is_scam'] else 'real'})", "",
                "| turn | speaker | text | tactics |", "|---|---|---|---|"]
        for i, t in enumerate(c["turns"]):
            mark = " **Ask**" if i == c.get("first_money_ask_turn") else ""
            lab = tags(t.get("labels", [])) if t["speaker"] == "caller" else ""
            out.append(f"| {i}{mark} | {t['speaker']} | {esc(t['text'])} | {lab} |")
        out.append("")

    if stt:
        worst = sorted(stt.values(), key=lambda r: -r["stt"]["wer"])[:10]
        out += ["## 6. FYI: the hardest STT rows (no action needed)", "",
                "The `stt` split keeps the clean row's labels. These transcripts lost the most words; no model can "
                "recover what whisper dropped, which is realistic for a phone line.", "",
                "| id | clean | stt transcript | WER |", "|---|---|---|---|"]
        out += [f"| {r['id']} | {esc(r['clean_input'])} | {esc(r['input'])} | {r['stt']['wer']:.2f} |" for r in worst]
        out.append("")

    (BENCH / "REVIEW.md").write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {BENCH / 'REVIEW.md'}: {len(noted)} judgement calls, {len(rows)} rows, {len(calls)} calls")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
