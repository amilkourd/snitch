"""Which critical words does a model mishear on the DEV set, and as what? (Never on held-out sets.)

    stt/.venv/bin/python stt/dev_confusions.py ft-small-v1 [--set dev_phone]

Reads stt/data/eval_out/<model>__<set>.jsonl (written by eval_wer.py), prints per-term recall
(worst first) and the most frequent confusions, and writes stt/results/dev_confusions_<model>.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import critical  # noqa: E402
from eval_wer import normalize  # noqa: E402

STT = Path(__file__).resolve().parent


def analyse(model: str, set_name: str) -> dict:
    rows = [json.loads(l) for l in (STT / "data" / "eval_out" / f"{model}__{set_name}.jsonl").read_text().splitlines()]
    said, got = Counter(), Counter()
    conf: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        ref, hyp = normalize(r["ref"]).split(), normalize(r["hyp"]).split()
        for key, toks in critical._terms(normalize):
            n = len(critical._count(ref, toks))
            if n:
                said[key] += n
                got[key] += min(n, len(critical._count(hyp, toks)))
        for term, out in critical.score(" ".join(ref), " ".join(hyp), normalize)[2]:
            if term != "<number>":
                conf[term][out] += 1
            else:
                said["<number>"] += 0
                conf["<number>"][out.split(" -> ")[1] if " -> " in out else out] += 1
        nums = [t for t in ref if critical.NUMBER.match(t)]
        hc = Counter(hyp)
        for t in nums:
            said["<number>"] += 1
            if hc[t] > 0:
                got["<number>"] += 1
                hc[t] -= 1
    terms = sorted(said, key=lambda k: (got[k] / said[k], -said[k]))
    table = [{"term": k, "said": said[k], "recall": round(got[k] / said[k], 3),
              "top_confusions": conf[k].most_common(4)} for k in terms]
    return {"model": model, "set": set_name, "lines": len(rows), "terms": table,
            "overall_recall": round(sum(got.values()) / max(1, sum(said.values())), 4)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--set", default="dev_phone")
    args = ap.parse_args()
    res = analyse(args.model, args.set)
    (STT / "results" / f"dev_confusions_{args.model}.json").write_text(json.dumps(res, indent=1) + "\n")
    print(f"{args.model} on {args.set}: {res['lines']} lines, critical recall {res['overall_recall']:.3f}\n")
    print("| term | said | recall | heard as |\n|---|---|---|---|")
    for t in res["terms"]:
        if t["recall"] < 1.0:
            heard = ", ".join(f"{o} ({n})" for o, n in t["top_confusions"])
            print(f"| {t['term']} | {t['said']} | {t['recall']:.2f} | {heard} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
