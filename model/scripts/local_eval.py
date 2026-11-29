"""Run the internal test set through a local llama-server exactly as the contract says.

System prompt model/system_prompt.txt verbatim, user = the caller turn, temperature 0,
logprobs true, top_logprobs 5. Per tactic, p = probability of the token "1" (with or without a
leading space) at its value position, 0.0 if "1" is not in the top 5. Writes one JSON line per
row: input, prediction (raw text), probs, latency_ms. Then score it with score.py.

    .venv/bin/python model/scripts/local_eval.py --port 8001 --out preds.jsonl [--limit 20]
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from pathlib import Path

import httpx

from seeds import LABELS

MODEL = Path(__file__).resolve().parents[1]
PROMPT = (MODEL / "system_prompt.txt").read_text().strip()
TEST = MODEL / "dataset" / "test" / "test_labels.jsonl"


def label_probs(logprobs: list[dict]) -> dict[str, float]:
    """p("1") at each label's value position, from llama-server's logprobs.content."""
    text, spans = "", []
    for item in logprobs:
        spans.append((len(text), len(text) + len(item["token"]), item))
        text += item["token"]
    probs = {}
    for label in LABELS:
        key = f'"{label}"'
        at = text.find(key)
        if at < 0:
            probs[label] = 0.0
            continue
        colon = text.find(":", at + len(key))
        digit = next((i for i in range(colon + 1, len(text)) if text[i] in "01"), None) if colon >= 0 else None
        token = next((it for start, end, it in spans if digit is not None and start <= digit < end), None)
        if token is None:
            probs[label] = 0.0
            continue
        candidates = token.get("top_logprobs") or [{"token": token["token"], "logprob": token["logprob"]}]
        probs[label] = sum(math.exp(c["logprob"]) for c in candidates if c["token"].strip() == "1")
    return probs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--out", required=True)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    rows = [json.loads(line) for line in TEST.read_text().splitlines() if line.strip()]
    if args.limit:
        rows = rows[: args.limit]
    url = f"http://127.0.0.1:{args.port}/v1/chat/completions"
    latencies = []
    with httpx.Client(timeout=30) as client, open(args.out, "w") as out:
        for row in rows:
            body = {"messages": [{"role": "system", "content": PROMPT},
                                 {"role": "user", "content": row["input"]}],
                    "temperature": 0, "max_tokens": 160, "logprobs": True, "top_logprobs": 5}
            start = time.perf_counter()
            resp = client.post(url, json=body)
            ms = (time.perf_counter() - start) * 1000
            resp.raise_for_status()
            choice = resp.json()["choices"][0]
            content = choice["message"].get("content") or ""
            lp = (choice.get("logprobs") or {}).get("content") or []
            latencies.append(ms)
            out.write(json.dumps({"input": row["input"], "prediction": content,
                                  "probs": label_probs(lp), "latency_ms": round(ms, 1),
                                  "has_logprobs": bool(lp)}) + "\n")
    latencies.sort()
    p95 = latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))]
    print(f"{len(rows)} rows, latency p50 {statistics.median(latencies):.0f} ms, p95 {p95:.0f} ms")


if __name__ == "__main__":
    main()
