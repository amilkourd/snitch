"""STT-noised TRAINING rows: training sentences spoken, sent over a phone line, transcribed by whisper.

    python -m eval.stt_train SOURCE.jsonl [--variants 4] [--max-wer 0.5] [--name seeds]
    -> data/stt_train/<name>.jsonl  (contract format, labels copied from the source row)
    python -m eval.stt_train SOURCE.jsonl --name v2 --shard-size 500 --shard 1
    -> data/stt_train/v2_part01.jsonl  (source lines 1-500; run --shard 2, 3, ... for the rest)

Same chain as the benchmark's stt split (eval/stt_pipeline.py: macOS say -> 8 kHz mu-law phone line
-> faster-whisper base.en int8), with three differences that keep the benchmark honest:
  * other voices: training audio never uses a benchmark voice (speaker-disjoint train/test),
  * a different random seed namespace,
  * every source line is checked against the benchmark (turns + STT transcripts + call scripts);
    a line too close to any benchmark row is dropped, and the benchmark text is never written here.
    Four tiers are counted: exact (same normalized words), near (token Jaccard >= 0.8), similar
    (Jaccard >= 0.5) and ngram (only a shared 6-word sequence). --drop picks the dropped tiers
    (default: all four). A shared 6-word run is often a stock phrase from the contract's rule examples
    rather than a copy of a row, so a large generated set may keep that tier (--drop exact,near,similar).
Variants that whisper garbled past --max-wer are dropped: their labels no longer match the words.
The cut uses content WER: filler words (um, uh, er, ...) are removed from both sides first, because
whisper leaves them out and that changes no label. Rows keep both `wer` (raw, comparable with the
benchmark's stt split) and `wer_content`.

Accepted source rows: {"input", "labels"} (contract), {"input", "output": {"tactics"}},
{"question", "answer"}, or Distil {"messages": [..., user, assistant]}.
Resumable: rerunning skips variants already in the output file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import random
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import numpy as np

from eval.common import LABELS
from eval.stt_pipeline import (
    NATURAL_VOICES, RATES_WPM, ROBOTIC_VOICES, SNR_DB, available_voices, load_whisper, normalize_stt,
    phone_line, synthesize_8k, transcribe, wer,
)

log = logging.getLogger("stt_train")

REPO = Path(__file__).resolve().parent.parent
OUT_DIR = REPO / "data" / "stt_train"
SEED = "snitch-train-v1"  # not the benchmark's seed
BENCH_VOICES = set(NATURAL_VOICES) | set(ROBOTIC_VOICES)
# Voices the benchmark never uses. The two natural Indian-English voices count three times.
TRAIN_NATURAL = ["Aman (English (India))", "Tara (English (India))"]
TRAIN_ROBOTIC = [
    "Flo (English (US))", "Flo (English (UK))", "Shelley (English (US))", "Shelley (English (UK))",
    "Sandy (English (US))", "Sandy (English (UK))", "Grandma (English (US))", "Grandma (English (UK))",
    "Grandpa (English (US))", "Grandpa (English (UK))", "Eddy (English (UK))", "Reed (English (UK))",
    "Rocko (English (UK))", "Kathy", "Albert", "Junior",
]
JACCARD_MAX = 0.5
NEAR_JACCARD = 0.8  # the data-isolation rule; the guard below it is stricter
TIERS = ("exact", "near", "similar", "ngram")
SHARED_NGRAM = 6


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower().replace("\u2019", "'"))  # = eval.leak_guard.norm_words


FILLERS = re.compile(r"\b(um+|uh+|uhm|erm?|ah+|hmm+|mm+)\b[,.]?", re.IGNORECASE)


_TITLES = [(re.compile(r"\bmrs\b\.?", re.IGNORECASE), "missus"), (re.compile(r"\bmr\b\.?", re.IGNORECASE), "mister"),
           (re.compile(r"\bdr\b\.?", re.IGNORECASE), "doctor")]


def speakable(text: str) -> str:
    """What `say` is given: lowercase titles expanded (it spells "mrs" as M-R-S). The WER reference stays the source."""
    for rx, word in _TITLES:
        text = rx.sub(word, text)
    return text


def content_wer(ref: str, hyp: str) -> float:
    """WER with filler words removed from both sides (whisper drops them; no label depends on them)."""
    return wer(FILLERS.sub(" ", ref), FILLERS.sub(" ", hyp))


def parse_row(row: dict) -> tuple[str, list[str], dict] | None:
    """(text, labels, metadata) from any of the accepted source formats."""
    text, labels = None, None
    if "messages" in row:
        msgs = row["messages"]
        user = [m["content"] for m in msgs if m.get("role") == "user"]
        asst = [m["content"] for m in msgs if m.get("role") == "assistant"]
        if user and asst:
            text, answer = user[-1], asst[-1]
            obj = json.loads(answer) if isinstance(answer, str) else answer
            labels = [l for l in LABELS if obj.get(l) in (1, "1", True)]
    elif "question" in row and "answer" in row:
        text = row["question"]
        obj = json.loads(row["answer"]) if isinstance(row["answer"], str) else row["answer"]
        labels = [l for l in LABELS if obj.get(l) in (1, "1", True)]
    elif "input" in row and "labels" in row:
        text, labels = row["input"], [l for l in LABELS if l in row["labels"]]
    elif "input" in row and "output" in row:
        text, labels = row["input"], [l for l in LABELS if l in row["output"].get("tactics", [])]
    if not text or labels is None:
        return None
    meta = {k: row[k] for k in ("kind", "source") if k in row}
    return text.strip(), labels, meta


class BenchGuard:
    """Says how close a sentence is to the benchmark. Never exposes benchmark text.

    Same normalization and text set as eval/leak_guard.py (the hashed blocklist training data is checked against).
    """

    def __init__(self) -> None:
        from eval.leak_guard import bench_texts

        items = bench_texts()
        self._ids = [i for i, _ in items]
        self._sets = [set(_words(t)) for _, t in items]
        self._exact = {" ".join(_words(t)) for _, t in items}
        self._ngrams = set()
        for _, t in items:
            w = _words(t)
            self._ngrams.update(tuple(w[i:i + SHARED_NGRAM]) for i in range(len(w) - SHARED_NGRAM + 1))

    def check(self, text: str) -> tuple[str, float, str]:
        """(tier, max Jaccard, closest benchmark id); tier is ok, exact, near, similar or ngram."""
        w = _words(text)
        s = set(w)
        best, best_id = 0.0, ""
        for i, b in zip(self._ids, self._sets):
            j = len(s & b) / len(s | b) if s | b else 0.0
            if j > best:
                best, best_id = j, i
        if " ".join(w) in self._exact:
            return "exact", best, best_id
        if best >= NEAR_JACCARD:
            return "near", best, best_id
        if best >= JACCARD_MAX:
            return "similar", best, best_id
        if any(tuple(w[i:i + SHARED_NGRAM]) in self._ngrams for i in range(len(w) - SHARED_NGRAM + 1)):
            return "ngram", best, best_id
        return "ok", best, best_id

    def too_close(self, text: str) -> bool:
        return self.check(text)[0] != "ok"


def pick(key: str, voices: list[str]) -> tuple[str, int, float, int]:
    rng = random.Random(f"{SEED}:{key}")
    return rng.choice(voices), rng.choice(RATES_WPM), round(rng.uniform(*SNR_DB), 1), rng.randrange(2**31)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="training jsonl (never a benchmark file)")
    ap.add_argument("--name", default="", help="output name (default: source file stem)")
    ap.add_argument("--variants", type=int, default=4, help="voices per sentence (default 4)")
    ap.add_argument("--max-wer", type=float, default=0.5,
                    help="drop variants whose content WER (fillers removed) is above this")
    ap.add_argument("--limit", type=int, default=0, help="first N source rows only")
    ap.add_argument("--shard-size", type=int, default=0, help="source lines per output shard (0 = one file)")
    ap.add_argument("--shard", type=int, default=0, help="1-based shard to build (0 = all, one after the other)")
    ap.add_argument("--isolation-report", default="", help="write per-line isolation results (json) here; "
                    "keep it outside the repo and out of every training input")
    ap.add_argument("--check-only", action="store_true", help="isolation check and shard plan only, no audio")
    ap.add_argument("--drop", default=",".join(TIERS), help=f"benchmark tiers to drop (default {','.join(TIERS)})")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if sys.platform != "darwin":
        log.error("needs macOS `say`")
        return 1
    src = Path(args.source).resolve()
    if REPO / "data" / "bench" in src.parents or src.parent == REPO / "data" / "calls" or src.name == "test.jsonl":
        log.error("refusing a benchmark file as training source: %s", src)
        return 1

    # Every source line gets a status: ok, unparseable, duplicate, or a dropped benchmark tier.
    drop = {t for t in args.drop.split(",") if t}
    if drop - set(TIERS):
        log.error("--drop takes %s", ",".join(TIERS))
        return 1
    guard = BenchGuard()
    plan: list[dict] = []
    seen: set[str] = set()
    for lineno, line in enumerate(src.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        parsed = parse_row(json.loads(line))
        if parsed is None:
            plan.append({"line": lineno, "status": "unparseable"})
            continue
        text, labels, meta = parsed
        k = " ".join(_words(text))
        if k in seen:
            plan.append({"line": lineno, "status": "duplicate"})
            continue
        seen.add(k)
        tier, jac, bench_id = guard.check(text)
        plan.append({"line": lineno, "status": tier if tier in drop else "ok", "tier": tier, "text": text,
                     "labels": labels, "meta": meta, "jaccard": round(jac, 3), "bench_id": bench_id})
    if args.limit:
        plan = plan[: args.limit]
    counts = Counter(p["status"] for p in plan)
    tiers = Counter(p["tier"] for p in plan if "tier" in p)
    log.info("%d source lines: %d to speak, %d unparseable, %d duplicates, %d dropped for the benchmark",
             len(plan), counts["ok"], counts["unparseable"], counts["duplicate"], sum(counts[t] for t in TIERS))
    log.info("benchmark tiers found (dropped: %s): exact %d, near (Jaccard >= %.1f) %d, similar (>= %.1f) %d, "
             "ngram (only a shared %d-word run) %d", ",".join(sorted(drop)), tiers["exact"], NEAR_JACCARD,
             tiers["near"], JACCARD_MAX, tiers["similar"], SHARED_NGRAM, tiers["ngram"])
    if args.isolation_report:
        rep = [{k: p[k] for k in ("line", "status", "tier", "jaccard", "bench_id") if k in p}
               for p in plan if p.get("tier", p["status"]) != "ok"]
        Path(args.isolation_report).write_text(json.dumps({"source": str(src), "counts": dict(counts),
                                                           "dropped": rep}, indent=1) + "\n")
        log.info("isolation report: %s", args.isolation_report)

    size = args.shard_size or len(plan) or 1
    shards = [plan[i:i + size] for i in range(0, len(plan), size)]
    name = args.name or src.stem
    targets = [args.shard] if args.shard else list(range(1, len(shards) + 1))
    if any(t < 1 or t > len(shards) for t in targets):
        log.error("--shard must be 1..%d", len(shards))
        return 1
    log.info("%d shard(s) of up to %d source lines", len(shards), size)
    if args.check_only:
        for i, sh in enumerate(shards, 1):
            c = Counter(p["status"] for p in sh)
            log.info("  shard %d: lines %d-%d, %d to speak", i, sh[0]["line"], sh[-1]["line"], c["ok"])
        return 0

    installed = set(available_voices_any())
    voices = [v for v in TRAIN_NATURAL * 3 + TRAIN_ROBOTIC if v in installed and v not in BENCH_VOICES]
    if len(set(voices)) < args.variants:
        log.error("only %d training voices installed, need %d", len(set(voices)), args.variants)
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    model = load_whisper()
    for t in targets:
        out = OUT_DIR / (f"{name}_part{t:02d}.jsonl" if args.shard_size else f"{name}.jsonl")
        build(shards[t - 1], out, model, voices, args.variants, args.max_wer)
    return 0


def build(plan: list[dict], out: Path, model, voices: list[str], variants: int, max_wer: float) -> None:
    """Speaks every ok line of `plan` in `variants` voices into `out` (appends; skips keys already there)."""
    done = {json.loads(l)["key"] for l in out.read_text().splitlines() if l.strip()} if out.exists() else set()
    todo = [p for p in plan if p["status"] == "ok"]
    t0, made, dropped = time.perf_counter(), 0, 0
    with tempfile.TemporaryDirectory(prefix="snitch-stt-train-") as td, out.open("a", encoding="utf-8") as f:
        tmp = Path(td)
        for n, p in enumerate(todo, 1):
            text, labels, meta = p["text"], p["labels"], p["meta"]
            sid = hashlib.sha1(text.encode()).hexdigest()[:10]
            used: set[str] = set()
            for k in range(variants):
                key = f"{sid}:{k}"
                voice, rate, snr, noise_seed = pick(key, voices)
                j = 0
                while voice in used:  # a different voice for every variant of a sentence
                    j += 1
                    voice, rate, snr, noise_seed = pick(f"{key}:{j}", voices)
                used.add(voice)
                if key in done:
                    continue
                wav = None
                for attempt in range(2):  # `say` can hang when another process speaks at the same time
                    try:
                        wav = synthesize_8k(speakable(text), voice, rate, tmp)
                        break
                    except subprocess.TimeoutExpired:
                        log.warning("say timed out (%s, attempt %d)", voice, attempt + 1)
                if wav is None:
                    dropped += 1
                    f.write(json.dumps({"key": key, "dropped": True, "reason": "tts_timeout"}) + "\n")
                    continue
                audio = phone_line(wav, snr, np.random.default_rng(noise_seed))
                raw = transcribe(model, audio)
                del audio
                w, wc = wer(text, raw), content_wer(text, raw)
                if wc > max_wer or not raw.strip():
                    dropped += 1
                    f.write(json.dumps({"key": key, "dropped": True, "wer": round(w, 3),
                                        "wer_content": round(wc, 3)}) + "\n")
                    continue
                f.write(json.dumps({
                    "key": key, "input": normalize_stt(raw), "labels": labels, "split": "train",
                    "source": "stt_aug", "kind": meta.get("kind", ""), "source_input": text,
                    "source_origin": meta.get("source", ""), "source_line": p["line"],
                    "stt": {"voice": voice, "rate_wpm": rate, "snr_db": snr, "wer": round(w, 3),
                            "wer_content": round(wc, 3)},
                }, ensure_ascii=False) + "\n")
                made += 1
            if n % 25 == 0:
                f.flush()
                log.info("%s: %d/%d sentences, %d rows kept, %d garbled dropped, %.0f s", out.name, n, len(todo),
                         made, dropped, time.perf_counter() - t0)
    rows_out = [json.loads(l) for l in out.read_text().splitlines() if l.strip()]
    kept = [r for r in rows_out if not r.get("dropped")]
    c = Counter(p["status"] for p in plan)
    summary = {
        "file": str(out.relative_to(REPO)), "source_lines": [plan[0]["line"], plan[-1]["line"]],
        "sentences": len(todo), "rows": len(kept), "garbled_dropped": len(rows_out) - len(kept),
        "max_wer_content": max_wer,
        "mean_wer": round(float(np.mean([r["stt"]["wer"] for r in kept])), 3) if kept else None,
        "mean_wer_content": round(float(np.mean([r["stt"].get("wer_content", r["stt"]["wer"]) for r in kept])), 3)
        if kept else None,
        "sentences_covered": len({r["key"].split(":")[0] for r in kept}),
        "isolation_dropped": sum(c[t] for t in TIERS), "duplicates": c["duplicate"],
        "unparseable": c["unparseable"], "seconds": round(time.perf_counter() - t0),
    }
    log.info("SHARD_SUMMARY %s", json.dumps(summary))


def available_voices_any() -> list[str]:
    """All installed voice names (stt_pipeline.available_voices only returns benchmark voices)."""
    import subprocess

    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=True).stdout
    return [m.group(1) for line in out.splitlines() if (m := re.match(r"^(.*?)\s+[a-z]{2,3}_[A-Za-z0-9]+\s+#", line))]


if __name__ == "__main__":
    raise SystemExit(main())
