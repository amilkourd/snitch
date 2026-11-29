"""Call-level benchmark: the scripted calls through a tagger + server.risk.RiskTracker.

    python -m eval.run_call_eval --model-tag v1
    python -m eval.run_call_eval --model-tag v1 --calls-set calls_v2   # the second held-out call set

Each caller turn is tagged (clean text, or the STT transcript for the `stt` / `stt_ft` split) and fed
to a fresh RiskTracker per call, imported from server/risk.py so the eval always measures the
current formula. Oma's turns only advance the clock. The OTP check is not simulated: this
measures the tagger and the formula alone.

Timing: a turn's result is known at the end of that caller turn plus the tagger latency.
Lead time = end of the first money/code/pickup ask turn (when Oma has to answer) minus the
moment the warning (orange or red) or the red level was known. Positive = before Oma answers.
Calls with a turn listed in data/bench/leaked_turns.json are flagged in the report (no separate
leak-free call view: too few calls would remain).
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
from datetime import datetime, timezone

from eval.common import (
    LEVEL, OUT, GoldAdapter, _risk_api, build_adapters, callset_status, load_calls, pin_system_prompt, timed,
    tracker_update,
)
from eval.leak_guard import LEAKED_FILE, load_leaked

log = logging.getLogger("call_eval")


def run_call(ad, call: dict, split: str) -> dict:
    risk, new_api = _risk_api()
    tracker = risk.RiskTracker()
    t, levels, lat = 0.0, [], []
    warn = red = None  # (turn index, time known)
    ends = []
    for i, turn in enumerate(call["turns"]):
        t += float(turn["sec"])
        ends.append(t)
        if turn["speaker"] != "caller":
            continue
        text = turn["text"] if split == "clean" else turn[split]["text"]
        pred = timed(ad, text)
        lat.append(pred.latency_ms)
        state = tracker_update(tracker, pred.scores, new_api)
        known = t + pred.latency_ms / 1000.0
        levels.append({"turn": i, "level": state.level, "reason": state.reason,
                       **({"score": round(state.score, 3)} if hasattr(state, "score") else {})})
        if warn is None and LEVEL[state.level] >= 1:
            warn = (i, known)
        if red is None and state.level == "red":
            red = (i, known)
    ask = call.get("first_money_ask_turn")
    t_ask = ends[ask] if ask is not None else None
    out = {
        "id": call["id"], "is_scam": call["is_scam"], "type": call["type"], "duration_s": round(t, 1),
        "final_level": levels[-1]["level"] if levels else "green", "ask_turn": ask,
        "warn_turn": warn[0] if warn else None, "red_turn": red[0] if red else None,
        "reached_red": red is not None, "reached_warning": warn is not None,
        "red_by_ask": bool(red and ask is not None and red[0] <= ask),
        "warn_lead_s": round(t_ask - warn[1], 1) + 0.0 if warn and t_ask is not None else None,
        "red_lead_s": round(t_ask - red[1], 1) + 0.0 if red and t_ask is not None else None,
        "levels": levels, "latency_ms_mean": round(sum(lat) / len(lat), 2) if lat else 0.0,
    }
    return out


def summarize(calls: list[dict]) -> dict:
    scams = [c for c in calls if c["is_scam"]]
    real = [c for c in calls if not c["is_scam"]]
    leads = [c["red_lead_s"] for c in scams if c["red_lead_s"] is not None]
    wleads = [c["warn_lead_s"] for c in scams if c["warn_lead_s"] is not None]
    return {
        "n_scam": len(scams), "n_real": len(real),
        "scams_red": sum(c["reached_red"] for c in scams),
        "scams_red_by_ask": sum(c["red_by_ask"] for c in scams),
        "scams_warned": sum(c["reached_warning"] for c in scams),
        "false_reds": sum(c["reached_red"] for c in real),
        "false_warnings": sum(c["reached_warning"] for c in real),
        "red_lead_s_median": round(statistics.median(leads), 1) if leads else None,
        "red_lead_s_min": round(min(leads), 1) if leads else None,
        "warn_lead_s_median": round(statistics.median(wleads), 1) if wleads else None,
        "calls": calls,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model-tag", default="dev")
    ap.add_argument("--models", default="rules,base,finetuned,gemini-decision-1,gemini-neon")
    ap.add_argument("--plugin", action="append", default=[])
    ap.add_argument("--splits", default="clean,stt,stt_ft")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--no-cache", action="store_true", help="re-query the cloud baselines")
    ap.add_argument("--limit", type=int, default=0, help=argparse.SUPPRESS)  # turn-eval flag, ignored here
    ap.add_argument("--system-prompt", default="", help="prompt file for the LLM taggers "
                    "(default $SNITCH_SYSTEM_PROMPT, else model/system_prompt.txt)")
    ap.add_argument("--no-history", action="store_true", help="write the run files, not eval/out/history.jsonl")
    ap.add_argument("--calls-set", default="calls", help="calls (frozen v1, default) or calls_v2")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request otherwise

    calls = load_calls(args.calls_set)
    if not calls:
        log.error("no call scripts in the %s set", args.calls_set)
        return 1
    splits = []
    for s in args.splits.split(","):
        if s != "clean" and not all(t.get(s) for c in calls for t in c["turns"] if t["speaker"] == "caller"):
            log.warning("call scripts have no %s transcripts yet (eval.stt_pipeline --calls / eval.stt_ft); skipped", s)
            continue
        splits.append(s)
    bench = callset_status(args.calls_set)
    if not bench["frozen"]:
        log.warning("call set %s is NOT frozen yet: numbers are provisional", args.calls_set)
    elif not bench["matches"]:
        log.warning("call set %s differs from its freeze record: this run is not comparable!", args.calls_set)
    risk, new_api = _risk_api()
    log.info("server.risk: %s API", "probability (CONTRACT.md)" if new_api else "tag-list (older draft)")

    gold = GoldAdapter()
    for c in calls:
        for t in c["turns"]:
            if t["speaker"] == "caller":
                gold.set_gold(t["text"], t.get("labels", []))
                for s in ("stt", "stt_ft"):
                    if t.get(s):
                        gold.set_gold(t[s]["text"], t.get("labels", []))
    run_dir = OUT / "runs" / args.model_tag
    prompt = pin_system_prompt(args.system_prompt, run_dir)  # before the adapters read it
    adapters = [gold] + build_adapters([m for m in args.models.split(",") if m], args.plugin, args.timeout)

    path = run_dir / ("call_metrics.json" if args.calls_set == "calls" else f"call_metrics_{args.calls_set}.json")
    results = json.loads(path.read_text()) if path.exists() else {"models": {}}
    leaked = load_leaked().get("call_turns", []) if LEAKED_FILE.exists() else []
    ids = {c["id"] for c in calls}
    leaked = [k for k in leaked if k.split("#")[0] in ids]
    results.update({"tag": args.model_tag, "callset": args.calls_set, "bench": bench, "risk_api": "probability" if new_api else "tags",
                    "system_prompt": prompt, "leaked_call_turns": leaked, "skipped": results.get("skipped", {})})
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
        for split in splits:
            s = summarize([run_call(ad, c, split) for c in calls])
            s["where"] = ad.where
            results["models"].setdefault(ad.name, {})[split] = s
            log.info("%-18s %-5s scams red %d/%d (by the ask %d)  false reds %d/%d  false warnings %d  "
                     "median red lead %s s", ad.name, split, s["scams_red"], s["n_scam"], s["scams_red_by_ask"],
                     s["false_reds"], s["n_real"], s["false_warnings"], s["red_lead_s_median"])
            history.append({
                "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "level": "call",
                "tag": args.model_tag, "model": ad.name, "where": ad.where, "split": split,
                "callset": args.calls_set, "bench": bench["hash"], "bench_frozen": bench["frozen"] and bench["matches"],
                "prompt_sha1": prompt["sha1"][:12], **{k: v for k, v in s.items() if k != "calls"},
            })
    path.write_text(json.dumps(results, indent=1) + "\n")
    if args.no_history:
        log.info("--no-history set: history not updated")
        return 0
    with (OUT / "history.jsonl").open("a", encoding="utf-8") as f:
        for h in history:
            f.write(json.dumps(h) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
