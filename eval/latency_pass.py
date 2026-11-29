"""Dedicated latency pass: every local tagger, same request as the live path, round-robin, load written down.

    python -m eval.latency_pass --endpoint it4=http://127.0.0.1:8001 --endpoint lfm-e2=http://127.0.0.1:8003 ...
        [--rounds 1] [--warmup 10] [--note "shards paused, iOS build idle"]

For each benchmark turn (clean text) the endpoints are called one after the other, in an order that rotates
per turn, so slow drifts in machine load hit every model alike. Records p50 / p95 / mean per model, the GGUF
and its sha1, the 1/5/15-min load average before and after, the CPU count and a free-text note.
Writes eval/out/latency/<UTC timestamp>.json; eval/report.py shows the latest pass.
Run it only when the laptop is otherwise quiet: pause the STT shard build first.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
import time
from datetime import datetime, timezone

from eval.common import OUT, LlamaServerAdapter, load_turns, pin_system_prompt

log = logging.getLogger("latency_pass")


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--endpoint", action="append", required=True, help="name=url (llama-server)")
    ap.add_argument("--rounds", type=int, default=1, help="passes over the 230 clean turns")
    ap.add_argument("--warmup", type=int, default=10, help="untimed requests per endpoint first")
    ap.add_argument("--system-prompt", required=True, help="the prompt the models were trained with")
    ap.add_argument("--limit", type=int, default=0, help="first N turns only (smoke test; nothing written)")
    ap.add_argument("--note", default="", help="what else ran on the laptop (written into the result)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = OUT / "latency"
    prompt = pin_system_prompt(args.system_prompt, out_dir / stamp)
    ads = []
    for spec in args.endpoint:
        name, _, url = spec.partition("=")
        ad = LlamaServerAdapter("latency:" + name, url, timeout_s=30)
        ok, why = ad.available()
        if not ok:
            raise SystemExit(f"{name}: {why}")
        ad.label, ad.source = name, why
        ads.append(ad)
    texts = [r["input"] for r in load_turns("clean")][: args.limit or None]
    for ad in ads:
        for t in texts[: args.warmup]:
            ad.predict(t)
    load_before = os.getloadavg()
    lat: dict[str, list[float]] = {ad.label: [] for ad in ads}
    t0 = time.perf_counter()
    for r in range(args.rounds):
        for i, text in enumerate(texts):
            k = (i + r) % len(ads)
            for ad in ads[k:] + ads[:k]:
                lat[ad.label].append(ad.predict(text).latency_ms)
    load_after = os.getloadavg()
    res = {
        "at": stamp, "note": args.note, "cpus": os.cpu_count(), "system_prompt_sha1": prompt["sha1"][:12],
        "load_before": [round(x, 1) for x in load_before], "load_after": [round(x, 1) for x in load_after],
        "requests_per_model": len(texts) * args.rounds, "seconds": round(time.perf_counter() - t0, 1),
        "models": {ad.label: {"source": ad.source, "p50_ms": round(statistics.median(lat[ad.label]), 1),
                              "p95_ms": round(pct(lat[ad.label], 0.95), 1),
                              "mean_ms": round(statistics.mean(lat[ad.label]), 1)} for ad in ads},
    }
    if args.limit:
        import shutil

        shutil.rmtree(out_dir / stamp, ignore_errors=True)
        log.info("--limit: smoke test, nothing written")
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{stamp}.json").write_text(json.dumps(res, indent=1) + "\n")
    for name, m in res["models"].items():
        log.info("%-12s p50 %6.1f ms  p95 %6.1f ms  mean %6.1f ms  %s", name, m["p50_ms"], m["p95_ms"], m["mean_ms"],
                 m["source"])
    log.info("load before %s, after %s (cpus %s)%s", res["load_before"], res["load_after"], res["cpus"],
             "" if args.limit else f"; wrote eval/out/latency/{stamp}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
