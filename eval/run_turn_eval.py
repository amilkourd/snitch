"""Turn-level benchmark: every model on the frozen held-out set, clean and real-STT splits.

    python -m eval.run_turn_eval --model-tag v1
    python -m eval.run_turn_eval --model-tag v2 --models rules,finetuned
    python -m eval.run_turn_eval --model-tag enc1 --models rules --plugin encoder=model.encoder:Tagger
    python -m eval.run_turn_eval --model-tag v3 --system-prompt ../model-x/model/system_prompt.txt
    python -m eval.run_turn_eval --model-tag v1 --rescore   # recompute metrics from saved predictions

Models: rules (server.tagger.RulesTagger), base (llama-server :8002), finetuned (llama-server :8001),
gemini-decision-1 (P5a), gemini-neon (P5b). A model whose endpoint or key is missing is skipped
with a reason. Results: eval/out/runs/<tag>/turn_metrics.json, one summary line per model and split
appended to eval/out/history.jsonl, and per-row predictions in eval/out/preds/ (gitignored).
The system prompt (--system-prompt, $SNITCH_SYSTEM_PROMPT or model/system_prompt.txt) is copied to
eval/out/runs/<tag>/system_prompt.txt, the run reads it from there, and its sha1 goes into the metrics.
Every metric is computed twice: on the full set and on the leak-free subset, which leaves out the turns
listed in data/bench/leaked_turns.json (turns a training set touched; eval/leak_guard.py).
--rescore recomputes both views from the saved predictions (eval/out/preds/<tag>/) without calling
any model, e.g. after leaked_turns.json grew; it replaces that tag's history lines.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone

from eval.common import (
    LABELS, OUT, Prediction, build_adapters, frozen_status, load_turns, on_labels, pin_system_prompt, timed,
    turn_metrics,
)
from eval.leak_guard import LEAKED_FILE, leaked_turn_ids

log = logging.getLogger("turn_eval")

DEFAULT_MODELS = "rules,base,finetuned,gemini-decision-1,gemini-neon"


def history_line(tag: str, model: str, where: str, split: str, m: dict, bench: dict, prompt_sha1: str) -> dict:
    return {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "level": "turn", "tag": tag,
        "model": model, "where": where, "split": split, "bench": bench["turns"],
        "bench_frozen": bench["frozen"] and bench["matches"], "prompt_sha1": prompt_sha1, "n": m["n"],
        **lf_fields(m),
        "micro_f1": round(m["micro"]["f1"], 4), "macro_f1": round(m["macro_f1"], 4),
        "exact_match": round(m["exact_match"], 4),
        "lookalike_false_alarm": round(m["lookalike_false_alarm"], 4),
        "warn_recall": round(m["warn_recall"], 4), "warn_false_alarm": round(m["warn_false_alarm"], 4),
        "parse_fail_rate": round(m["parse_fail_rate"], 4), "error_rate": round(m["error_rate"], 4),
        "masked_pairs": m.get("masked_pairs", 0),
        "latency_p50_ms": round(m["latency_ms"]["p50"], 1), "latency_p95_ms": round(m["latency_ms"]["p95"], 1),
        "per_label_f1": {l: round(m["per_label"][l]["f1"], 4) for l in LABELS},
        "leak_set": leak_info()["file_sha1"],
    }


def leak_info() -> dict:
    ids = leaked_turn_ids()
    return {"excluded": sorted(ids), "n_excluded": len(ids),
            "file_sha1": hashlib.sha1(LEAKED_FILE.read_bytes()).hexdigest()[:12] if LEAKED_FILE.exists() else None}


def add_leak_free(rows: list[dict], preds: list[Prediction], m: dict, leaked: set[str]) -> dict:
    """Adds m["leak_free"]: the same metrics without the leaked turns (if any are listed)."""
    keep = [i for i, r in enumerate(rows) if r["id"] not in leaked]
    if leaked and keep:
        m["leak_free"] = turn_metrics([rows[i] for i in keep], [preds[i] for i in keep])
    return m


def lf_fields(m: dict) -> dict:
    lf = m.get("leak_free")
    if not lf:
        return {}
    return {"lf_n": lf["n"], "lf_micro_f1": round(lf["micro"]["f1"], 4), "lf_macro_f1": round(lf["macro_f1"], 4),
            "lf_exact_match": round(lf["exact_match"], 4),
            "lf_lookalike_false_alarm": round(lf["lookalike_false_alarm"], 4),
            "lf_warn_recall": round(lf["warn_recall"], 4), "lf_warn_false_alarm": round(lf["warn_false_alarm"], 4)}


def load_preds(path, rows: list[dict]) -> list[Prediction]:
    """Saved per-row predictions back into Prediction objects, in the order of `rows`."""
    by_id = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            by_id[d["id"]] = Prediction({l: float(d["scores"].get(l, 0.0)) for l in LABELS}, parse_ok=d["parse_ok"],
                                        error=d.get("error"), latency_ms=d.get("latency_ms", 0.0))
    missing = [r["id"] for r in rows if r["id"] not in by_id]
    if missing:
        raise SystemExit(f"{path} lacks {len(missing)} benchmark rows (e.g. {missing[0]}): rerun the model instead")
    return [by_id[r["id"]] for r in rows]


def rescore(args, splits: dict[str, list[dict]], bench: dict) -> int:
    run_dir = OUT / "runs" / args.model_tag
    metrics_path = run_dir / "turn_metrics.json"
    pdir = OUT / "preds" / args.model_tag
    if not metrics_path.exists() or not pdir.is_dir():
        raise SystemExit(f"nothing to rescore for {args.model_tag}: need {metrics_path} and {pdir}")
    results = json.loads(metrics_path.read_text())
    leaked = leaked_turn_ids()
    results.update({"bench": bench, "leak_free": leak_info()})
    prompt_sha1 = (results.get("system_prompt") or {}).get("sha1", "")[:12] or None
    history = []
    for name, by_split in results["models"].items():
        for split, rows in splits.items():
            path = pdir / f"{name}__{split}.jsonl"
            if split not in by_split or not path.exists():
                continue
            preds = load_preds(path, rows)
            m = add_leak_free(rows, preds, turn_metrics(rows, preds), leaked)
            m["where"], m["source"] = by_split[split].get("where", "local"), by_split[split].get("source", "")
            by_split[split] = m
            lf = m.get("leak_free")
            log.info("rescored %-18s %-5s micro-F1 %.3f (leak-free %s, n=%s)", name, split, m["micro"]["f1"],
                     f"{lf['micro']['f1']:.3f}" if lf else "-", lf["n"] if lf else "-")
            history.append(history_line(args.model_tag, name, m["where"], split, m, bench, prompt_sha1))
    metrics_path.write_text(json.dumps(results, indent=1) + "\n")
    hist_path = OUT / "history.jsonl"
    done = {(h["model"], h["split"]) for h in history}
    old = [json.loads(l) for l in hist_path.read_text().splitlines() if l.strip()] if hist_path.exists() else []
    kept = [h for h in old if not (h.get("level") == "turn" and h.get("tag") == args.model_tag
                                   and (h["model"], h["split"]) in done)]
    with hist_path.open("w", encoding="utf-8") as f:
        for h in kept + history:
            f.write(json.dumps(h) + "\n")
    log.info("wrote %s; replaced %d history lines of %s", metrics_path.relative_to(OUT.parent.parent),
             len(old) - len(kept), args.model_tag)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model-tag", default="dev", help="version label for this run (v1, v2, ...)")
    ap.add_argument("--models", default=DEFAULT_MODELS, help=f"comma list (default {DEFAULT_MODELS})")
    ap.add_argument("--plugin", action="append", default=[], help="extra model: name=package.module:Class")
    ap.add_argument("--splits", default="clean,stt,stt_ft")
    ap.add_argument("--limit", type=int, default=0, help="first N rows only (smoke test; not logged to history)")
    ap.add_argument("--timeout", type=float, default=30.0, help="per-request timeout for local endpoints (s)")
    ap.add_argument("--no-cache", action="store_true", help="re-query the cloud baselines")
    ap.add_argument("--system-prompt", default="", help="prompt file for the LLM taggers "
                    "(default $SNITCH_SYSTEM_PROMPT, else model/system_prompt.txt)")
    ap.add_argument("--no-history", action="store_true", help="write the run files, not eval/out/history.jsonl")
    ap.add_argument("--rescore", action="store_true", help="recompute metrics from eval/out/preds/<tag>/ "
                    "(no model calls) and replace that tag's history lines")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request otherwise

    bench = frozen_status()
    if not bench["frozen"]:
        log.warning("benchmark is NOT frozen yet (no data/bench/FROZEN.json): numbers are provisional")
    elif not bench["matches"]:
        log.warning("benchmark files differ from data/bench/FROZEN.json: this run is not comparable!")

    splits = {s: load_turns(s) for s in args.splits.split(",")}
    for s, rows in list(splits.items()):
        if not rows:
            log.warning("split %s has no rows, skipped", s)
            del splits[s]
        elif args.limit:
            splits[s] = rows[: args.limit]

    if args.rescore:
        return rescore(args, splits, bench)
    leaked = leaked_turn_ids()
    run_dir = OUT / "runs" / args.model_tag
    prompt = pin_system_prompt(args.system_prompt, run_dir)  # before the adapters read it
    adapters = build_adapters([m for m in args.models.split(",") if m], args.plugin, args.timeout)
    metrics_path = run_dir / "turn_metrics.json"
    results = json.loads(metrics_path.read_text()) if metrics_path.exists() else {"models": {}}
    load_start = os.getloadavg()
    results.update({"tag": args.model_tag, "bench": bench, "system_prompt": prompt, "leak_free": leak_info(),
                    "skipped": results.get("skipped", {})})
    history = []

    for ad in adapters:
        ok, why = ad.available()
        if not ok:
            log.info("skip %-18s %s", ad.name, why)
            results["skipped"][ad.name] = why
            continue
        results["skipped"].pop(ad.name, None)
        if args.no_cache and hasattr(ad, "use_cache"):
            ad.use_cache = False
        log.info("run  %-18s %s", ad.name, why)
        for split, rows in splits.items():
            t0 = time.perf_counter()
            preds: list[Prediction] = [timed(ad, r["input"]) for r in rows]
            m = add_leak_free(rows, preds, turn_metrics(rows, preds), leaked)
            m["host_load"] = [round(x, 1) for x in os.getloadavg()]  # 1/5/15-min load average after this split
            m["where"] = ad.where
            m["source"] = why
            results["models"].setdefault(ad.name, {})[split] = m
            log.info("     %-6s n=%d micro-F1 %.3f  exact %.3f  look-alike FA %.3f  parse-fail %.3f  "
                     "errors %.3f  p50 %.1f ms  (%.0f s)", split, m["n"], m["micro"]["f1"], m["exact_match"],
                     m["lookalike_false_alarm"], m["parse_fail_rate"], m["error_rate"],
                     m["latency_ms"]["p50"], time.perf_counter() - t0)
            if m.get("leak_free"):
                log.info("     %-6s leak-free n=%d micro-F1 %.3f  exact %.3f", split, m["leak_free"]["n"],
                         m["leak_free"]["micro"]["f1"], m["leak_free"]["exact_match"])
            if m["error_rate"] > 0.2:
                log.warning("     %s had %.0f%% request errors; first: %s", ad.name, 100 * m["error_rate"],
                            next(p.error for p in preds if p.error))
            pdir = OUT / "preds" / args.model_tag
            pdir.mkdir(parents=True, exist_ok=True)
            with (pdir / f"{ad.name}__{split}.jsonl").open("w", encoding="utf-8") as f:
                for r, p in zip(rows, preds):
                    f.write(json.dumps({"id": r["id"], "kind": r["kind"], "input": r["input"], "gold": r["labels"],
                                        **({"mask": r["mask"]} if r.get("mask") else {}),
                                        "pred": on_labels(p.scores), "scores": {k: round(v, 4) for k, v in p.scores.items()},
                                        "parse_ok": p.parse_ok, "error": p.error, "latency_ms": round(p.latency_ms, 2),
                                        **({"raw": p.raw} if p.raw and not p.parse_ok else {})}) + "\n")
            history.append(history_line(args.model_tag, ad.name, ad.where, split, m, bench, prompt["sha1"][:12]))

    results["host_load"] = {"start": [round(x, 1) for x in load_start], "end": [round(x, 1) for x in os.getloadavg()],
                            "cpus": os.cpu_count(), "note": "os.getloadavg(): 1/5/15-min load average"}
    metrics_path.write_text(json.dumps(results, indent=1) + "\n")
    if args.limit or args.no_history:
        log.info("%s set: history not updated", "--limit" if args.limit else "--no-history")
    elif history:
        with (OUT / "history.jsonl").open("a", encoding="utf-8") as f:
            for h in history:
                f.write(json.dumps(h) + "\n")
    log.info("wrote %s", metrics_path.relative_to(OUT.parent.parent))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
