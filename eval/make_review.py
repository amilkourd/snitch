"""Writes data/bench/REVIEW.md: every benchmark label in one file for the human check before freezing.

    python -m eval.make_review
"""

from __future__ import annotations

from collections import Counter

from eval.common import BENCH, LABELS, frozen_status, load_calls, load_turns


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

    frozen = frozen_status()
    out = [
        "# Benchmark label review",
        "",
        ("**Frozen** on " + str(frozen.get("frozen_on")) + f" (turns `{frozen['turns']}`, calls `{frozen['calls']}`). "
         "Reviewed by the coordinator at the user's request: a second annotator relabelled all 293 caller turns "
         "blind with the frozen prompt (267/293 exact agreement); every disagreement was adjudicated."
         if frozen["frozen"] and frozen["matches"] else "**Not frozen yet.**"),
        "",
        "Adjudication rules (docs/CONTRACT.md), which interpret the frozen prompt:",
        "- Claims need the institution named and the caller on its side (\"this is X\", \"X here\", \"we at X\", "
        "\"our X\", \"my colleague at X\", \"X asked me to\"). Third-person mentions, even passing on X's terms "
        "(\"the court accepts...\", \"the judge has set bail...\"), and identity implied only by an action are not "
        "claims. A bare first name is not claims_relative.",
        "- shock includes presupposed custody or danger (bail, \"get out\" of jail, \"can save him\") and attempted "
        "fraud on her money (\"stop the fraud\", \"cancel the transfer\", a stopped or suspicious payment). A "
        "precautionary card block, or one after her own wrong PIN entries, with no incident, is not shock.",
        "- STT masks: on the stt split a (row, tactic) pair is left out of scoring when whisper destroyed the "
        "evidence; the gold label stays. The masks are listed in section 6.",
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
        masked = [r for r in stt.values() if r.get("mask")]
        out += [f"## 6. STT masks ({sum(len(r['mask']) for r in masked)} pairs in {len(masked)} rows)", "",
                "The `stt` split keeps the clean row's labels. Where whisper destroyed the evidence for a tactic, that "
                "(row, tactic) pair is masked: it is not scored.", "",
                "| id | clean | stt transcript | masked | WER |", "|---|---|---|---|---|"]
        out += [f"| {r['id']} | {esc(r['clean_input'])} | {esc(r['input'])} | {', '.join(r['mask'])} | {r['stt']['wer']:.2f} |"
                for r in sorted(masked, key=lambda r: r["id"])]
        out.append("")

    (BENCH / "REVIEW.md").write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {BENCH / 'REVIEW.md'}: {len(noted)} judgement calls, {len(rows)} rows, {len(calls)} calls")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
