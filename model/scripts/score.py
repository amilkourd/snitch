"""Score tactic predictions against the internal test set, per label.

Reads a distil predictions file (teacher-evaluation or slm download-predictions), or a local
predictions file written by model/scripts/local_eval.py, and prints exact match, per-label
precision/recall/F1, micro and macro F1, and the parse-failure rate, overall and for the
STT-style and clean rows. Unparseable predictions count as all zeros (docs/CONTRACT.md).

    .venv/bin/python model/scripts/score.py <predictions.jsonl> [--json out.json] [--errors]
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from seeds import LABELS

TEST_LABELS = Path(__file__).resolve().parents[1] / "dataset" / "test" / "test_labels.jsonl"


def parse(text: str) -> dict[str, int] | None:
    """The contract JSON, or None. Tolerates code fences and leading text, nothing else."""
    if not isinstance(text, str):
        return None
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    match = re.search(r"\{.*\}", text, flags=re.S)
    if not match:
        return None
    try:
        obj = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict) or set(obj) != set(LABELS):
        return None
    if any(v not in (0, 1) for v in obj.values()):
        return None
    return {k: int(obj[k]) for k in LABELS}


def content(message) -> str:
    if isinstance(message, dict):
        return message.get("content") or ""
    if isinstance(message, list):  # list of messages: take the last assistant one
        return content(message[-1])
    return str(message)


def user_text(prompt) -> str:
    if isinstance(prompt, list):
        return next(m["content"] for m in prompt if m["role"] == "user")
    return str(prompt)


def f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def score(rows: list[tuple[dict, dict | None]]) -> dict:
    out: dict = {"n": len(rows)}
    out["parse_fail"] = sum(pred is None for _, pred in rows) / max(len(rows), 1)
    zero = {k: 0 for k in LABELS}
    out["exact"] = sum((pred or zero) == gold for gold, pred in rows) / max(len(rows), 1)
    per, tps = {}, [0, 0, 0]
    for label in LABELS:
        tp = sum(g[label] == 1 and (p or zero)[label] == 1 for g, p in rows)
        fp = sum(g[label] == 0 and (p or zero)[label] == 1 for g, p in rows)
        fn = sum(g[label] == 1 and (p or zero)[label] == 0 for g, p in rows)
        per[label] = dict(zip(("p", "r", "f1"), f1(tp, fp, fn)), support=tp + fn)
        tps = [tps[0] + tp, tps[1] + fp, tps[2] + fn]
    out["per_label"] = per
    out["micro_recall"] = tps[0] / (tps[0] + tps[2]) if tps[0] + tps[2] else 0.0
    out["micro_precision"] = tps[0] / (tps[0] + tps[1]) if tps[0] + tps[1] else 0.0
    out["micro_f1"] = f1(*tps)[2]
    out["macro_f1"] = sum(v["f1"] for v in per.values()) / len(LABELS)
    return out


def load_predictions(path: Path) -> dict[str, str]:
    preds = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if "input" in row and "prediction" in row and isinstance(row["prediction"], str):
            preds[row["input"]] = row["prediction"]
        else:
            preds[user_text(row["prompt"])] = content(row["prediction"])
    return preds


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("predictions")
    parser.add_argument("--json")
    parser.add_argument("--errors", action="store_true")
    args = parser.parse_args()

    gold_rows = [json.loads(line) for line in TEST_LABELS.read_text().splitlines() if line.strip()]
    preds = load_predictions(Path(args.predictions))
    missing = [g["input"] for g in gold_rows if g["input"] not in preds]
    if missing:
        print(f"WARNING: {len(missing)} test rows have no prediction")
    groups: dict[str, list] = {"all": [], "stt": [], "clean": [], "real": [], "scam": []}
    errors = []
    for g in gold_rows:
        if g["input"] not in preds:
            continue
        gold = {k: int(k in g["labels"]) for k in LABELS}
        pred = parse(preds[g["input"]])
        groups["all"].append((gold, pred))
        groups[g["style"]].append((gold, pred))
        groups[g.get("kind", "scam")].append((gold, pred))
        if pred != gold:
            got = [k for k in LABELS if (pred or {}).get(k) == 1] if pred else "UNPARSEABLE"
            errors.append((g["input"], g["labels"], got, g.get("debatable")))
    result = {name: score(rows) for name, rows in groups.items()}
    zero = {k: 0 for k in LABELS}
    extra = lambda gold, pred: any((pred or zero)[k] and not gold[k] for k in LABELS)
    real = groups["real"]
    real_stt = [(g, p) for (g, p), row in zip(groups["all"], [r for r in gold_rows if r["input"] in preds])
                if row.get("kind") == "real" and row["style"] == "stt"]
    none_rows = [(g, p) for g, p in groups["all"] if not any(g.values())]
    result["false_alarm"] = {
        "real_rows": len(real), "real_fa": sum(extra(g, p) for g, p in real) / max(len(real), 1),
        "real_stt_rows": len(real_stt), "real_stt_fa": sum(extra(g, p) for g, p in real_stt) / max(len(real_stt), 1),
        "no_tactic_rows": len(none_rows), "no_tactic_fa": sum(extra(g, p) for g, p in none_rows) / max(len(none_rows), 1),
        "extra_by_label_on_real": {k: sum((p or zero)[k] and not g[k] for g, p in real) for k in LABELS},
    }
    for name, r in ((n, r) for n, r in result.items() if n != "false_alarm"):
        print(f"{name:5s} n={r['n']:3d} exact={r['exact']:.3f} micro_f1={r['micro_f1']:.3f} "
              f"macro_f1={r['macro_f1']:.3f} parse_fail={r['parse_fail']:.3f}")
    fa = result["false_alarm"]
    print(f"false alarms: real rows {fa['real_fa']:.3f} (n={fa['real_rows']}), real stt {fa['real_stt_fa']:.3f} "
          f"(n={fa['real_stt_rows']}), no-tactic rows {fa['no_tactic_fa']:.3f} (n={fa['no_tactic_rows']}); "
          f"micro recall {result['all']['micro_recall']:.3f}, precision {result['all']['micro_precision']:.3f}; "
          f"extra tags on real rows: " + ", ".join(f"{k}={v}" for k, v in fa["extra_by_label_on_real"].items() if v))
    print("per label (all): " + "  ".join(
        f"{k}={v['f1']:.2f}(p{v['p']:.2f}/r{v['r']:.2f})" for k, v in result["all"]["per_label"].items()))
    if args.errors:
        for text, gold, got, debatable in errors:
            gold_set, got_set = set(gold), set(got) if isinstance(got, list) else set()
            miss, extra = sorted(gold_set - got_set), sorted(got_set - gold_set)
            flag = " [debatable]" if debatable else ""
            print(f"- {text}\n    missing={miss} extra={extra if got != 'UNPARSEABLE' else got}{flag}")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
