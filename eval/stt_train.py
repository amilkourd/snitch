"""STT-noised TRAINING rows: training sentences spoken, sent over a phone line, transcribed by whisper.

    python -m eval.stt_train SOURCE.jsonl [--variants 4] [--max-wer 0.5] [--name seeds]
    -> data/stt_train/<name>.jsonl  (contract format, labels copied from the source row)

Same chain as the benchmark's stt split (eval/stt_pipeline.py: macOS say -> 8 kHz mu-law phone line
-> faster-whisper base.en int8), with three differences that keep the benchmark honest:
  * other voices: training audio never uses a benchmark voice (speaker-disjoint train/test),
  * a different random seed namespace,
  * every source line is checked against the benchmark (turns + call scripts); a line too close
    to any benchmark row is dropped, and the benchmark text is never written here.
Variants that whisper garbled past --max-wer are dropped: their labels no longer match the words.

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
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from eval.common import LABELS, load_calls, load_turns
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
SHARED_NGRAM = 6


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower())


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
    """Says whether a sentence is too close to any benchmark row. Never exposes benchmark text."""

    def __init__(self) -> None:
        texts = [r["input"] for r in load_turns("clean")] + [r["input"] for r in load_turns("stt")]
        for c in load_calls():
            for t in c["turns"]:
                if t["speaker"] == "caller":
                    texts.append(t["text"])
                    if t.get("stt"):
                        texts.append(t["stt"]["text"])
        self._sets = [set(_words(t)) for t in texts]
        self._ngrams = set()
        for t in texts:
            w = _words(t)
            self._ngrams.update(tuple(w[i:i + SHARED_NGRAM]) for i in range(len(w) - SHARED_NGRAM + 1))

    def too_close(self, text: str) -> bool:
        w = _words(text)
        s = set(w)
        if any(tuple(w[i:i + SHARED_NGRAM]) in self._ngrams for i in range(len(w) - SHARED_NGRAM + 1)):
            return True
        return any(len(s & b) / len(s | b) >= JACCARD_MAX for b in self._sets if s | b)


def pick(key: str, voices: list[str]) -> tuple[str, int, float, int]:
    rng = random.Random(f"{SEED}:{key}")
    return rng.choice(voices), rng.choice(RATES_WPM), round(rng.uniform(*SNR_DB), 1), rng.randrange(2**31)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="training jsonl (never a benchmark file)")
    ap.add_argument("--name", default="", help="output name (default: source file stem)")
    ap.add_argument("--variants", type=int, default=4, help="voices per sentence (default 4)")
    ap.add_argument("--max-wer", type=float, default=0.5, help="drop variants whisper garbled more than this")
    ap.add_argument("--limit", type=int, default=0, help="first N source rows only")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if sys.platform != "darwin":
        log.error("needs macOS `say`")
        return 1
    src = Path(args.source).resolve()
    if REPO / "data" / "bench" in src.parents or src.parent == REPO / "data" / "calls" or src.name == "test.jsonl":
        log.error("refusing a benchmark file as training source: %s", src)
        return 1

    rows, bad = [], 0
    for line in src.read_text(encoding="utf-8").splitlines():
        if line.strip():
            parsed = parse_row(json.loads(line))
            bad += parsed is None
            if parsed:
                rows.append(parsed)
    seen, uniq = set(), []
    for text, labels, meta in rows:
        k = " ".join(_words(text))
        if k not in seen:
            seen.add(k)
            uniq.append((text, labels, meta))
    dups = len(rows) - len(uniq)
    if args.limit:
        uniq = uniq[: args.limit]
    guard = BenchGuard()
    keep = [r for r in uniq if not guard.too_close(r[0])]
    log.info("%d source rows (%d unparseable, %d duplicates); %d dropped as too close to the benchmark; %d used",
             len(rows) + bad, bad, dups, len(uniq) - len(keep), len(keep))

    installed = set(available_voices_any())
    voices = [v for v in TRAIN_NATURAL * 3 + TRAIN_ROBOTIC if v in installed and v not in BENCH_VOICES]
    if len(set(voices)) < args.variants:
        log.error("only %d training voices installed, need %d", len(set(voices)), args.variants)
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{args.name or src.stem}.jsonl"
    done = {json.loads(l)["key"] for l in out.read_text().splitlines() if l.strip()} if out.exists() else set()
    model = load_whisper()
    t0, made, dropped = time.perf_counter(), 0, 0
    with tempfile.TemporaryDirectory(prefix="snitch-stt-train-") as td, out.open("a", encoding="utf-8") as f:
        tmp = Path(td)
        for n, (text, labels, meta) in enumerate(keep, 1):
            sid = hashlib.sha1(text.encode()).hexdigest()[:10]
            used: set[str] = set()
            for k in range(args.variants):
                key = f"{sid}:{k}"
                voice, rate, snr, noise_seed = pick(key, voices)
                j = 0
                while voice in used:  # a different voice for every variant of a sentence
                    j += 1
                    voice, rate, snr, noise_seed = pick(f"{key}:{j}", voices)
                used.add(voice)
                if key in done:
                    continue
                audio = phone_line(synthesize_8k(text, voice, rate, tmp), snr, np.random.default_rng(noise_seed))
                raw = transcribe(model, audio)
                del audio
                w = wer(text, raw)
                if w > args.max_wer or not raw.strip():
                    dropped += 1
                    f.write(json.dumps({"key": key, "dropped": True, "wer": round(w, 3)}) + "\n")
                    continue
                f.write(json.dumps({
                    "key": key, "input": normalize_stt(raw), "labels": labels, "split": "train",
                    "source": "stt_aug", "kind": meta.get("kind", ""), "source_input": text,
                    "source_origin": meta.get("source", ""),
                    "stt": {"voice": voice, "rate_wpm": rate, "snr_db": snr, "wer": round(w, 3)},
                }, ensure_ascii=False) + "\n")
                made += 1
            if n % 25 == 0:
                f.flush()
                log.info("%d/%d sentences, %d rows kept, %d garbled dropped, %.0f s", n, len(keep), made, dropped,
                         time.perf_counter() - t0)
    rows_out = [json.loads(l) for l in out.read_text().splitlines() if l.strip()]
    kept = [r for r in rows_out if not r.get("dropped")]
    log.info("wrote %s: %d rows kept, %d dropped (WER > %.2f), mean WER %.3f, %.0f s",
             out.relative_to(REPO), len(kept), len(rows_out) - len(kept), args.max_wer,
             float(np.mean([r["stt"]["wer"] for r in kept])) if kept else 0.0, time.perf_counter() - t0)
    return 0


def available_voices_any() -> list[str]:
    """All installed voice names (stt_pipeline.available_voices only returns benchmark voices)."""
    import subprocess

    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=True).stdout
    return [m.group(1) for line in out.splitlines() if (m := re.match(r"^(.*?)\s+[a-z]{2,3}_[A-Za-z0-9]+\s+#", line))]


if __name__ == "__main__":
    raise SystemExit(main())
