"""The stt_ft split: the frozen benchmark audio through a fine-tuned whisper (the live path's STT).

    python -m eval.stt_ft --model /abs/path/to/ct2-model-dir [--verify 24]

Writes (no audio, ever):
  data/bench/turns_stt_ft.jsonl      the 230 turns, split "stt_ft"
  data/calls/stt_ft.jsonl            caller turns of the frozen call set
  data/calls_v2/stt_ft.jsonl         caller turns of the sealed second call set
  data/bench/stt_ft_manifest.json    model dir, model.bin sha1, decoding, WER, audio check
The call files and the frozen hashes are untouched: transcripts sit next to them.

Audio: exactly the `stt` split's audio. Same text, voice, rate, SNR and noise seed
(eval.stt_pipeline.pick_condition on the same key), regenerated in memory. --verify N re-decodes N
random turns with the stock model and stock decoding and checks that the stored `stt` transcript
comes back word for word. That shows the audio is the same audio.
Decoding: the live path's (server/stt.py, stt/eval_wer.py default): language en, beam 1,
best_of 1, temperature 0, no prompt, no hotwords, no timestamps, no previous-text conditioning,
no VAD, segments with no_speech_prob > 0.6 and avg_logprob < -1.0 dropped, the hallucination list
mapped to "". Text for the tagger: lowercased, whitespace collapsed (as for `stt`).
No STT masks: the stt masks were judged on the stock transcripts, so stt_ft is scored unmasked.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import random
import statistics
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import numpy as np

from eval.common import BENCH, CALL_SETS, REPO, call_files
from eval.stt_pipeline import (
    TURNS, available_voices, load_whisper, normalize_stt, phone_line, pick_condition, synthesize_8k, transcribe, wer,
)

log = logging.getLogger("stt_ft")

TURNS_FT = BENCH / "turns_stt_ft.jsonl"
MANIFEST_FT = BENCH / "stt_ft_manifest.json"
HALLUCINATIONS = {"", "you", "thank you", "thank you.", "thanks for watching!", "thanks for watching.",
                  "bye.", "bye", ".", "...", "okay.", "so"}  # = stt/eval_wer.py
DECODING = {"language": "en", "beam_size": 1, "best_of": 1, "temperature": 0.0, "condition_on_previous_text": False,
            "without_timestamps": True, "vad_filter": False}


def model_sha1(model_dir: Path) -> str:
    h = hashlib.sha1()
    with (model_dir / "model.bin").open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_ft(model_dir: Path):
    from faster_whisper import WhisperModel

    # 4 threads, 1 worker: the model and app agents share this laptop (coordinator rule)
    return WhisperModel(str(model_dir), device="cpu", compute_type="int8", cpu_threads=4, num_workers=1)


def transcribe_live(model, audio16k: np.ndarray) -> str:
    segments, _ = model.transcribe(audio16k, **DECODING)
    parts = [s.text.strip() for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -1.0)]
    text = " ".join(p for p in parts if p).strip()
    return "" if text.lower().strip() in HALLUCINATIONS else text


def audio_for(text: str, key: str, voices: list[str], tmp: Path) -> tuple[np.ndarray, dict]:
    voice, rate, snr, noise_seed = pick_condition(key, voices)
    audio = phone_line(synthesize_8k(text, voice, rate, tmp), snr, np.random.default_rng(noise_seed))
    return audio, {"voice": voice, "rate_wpm": rate, "snr_db": snr}


def items() -> list[dict]:
    """Every benchmark utterance of the stt split: (where, key, text, stored stock transcript, record)."""
    out = []
    for r in (json.loads(l) for l in TURNS.read_text(encoding="utf-8").splitlines() if l.strip()):
        out.append({"set": "turns", "key": r["id"], "text": r["input"], "row": r})
    stt_rows = {json.loads(l)["id"]: json.loads(l) for l in (BENCH / "turns_stt.jsonl").read_text().splitlines() if l.strip()}
    for it in out:
        it["stock"] = stt_rows[it["key"]]["input"]
        it["stored"] = {k: stt_rows[it["key"]]["stt"][k] for k in ("voice", "rate_wpm", "snr_db")}
    for cs in CALL_SETS:
        for p in call_files(cs):
            c = json.loads(p.read_text(encoding="utf-8"))
            for i, t in enumerate(c["turns"]):
                if t["speaker"] == "caller":
                    out.append({"set": cs, "key": f"{c['id']}:{i}", "call": c["id"], "turn": i, "text": t["text"],
                                "stock": t["stt"]["text"],
                                "stored": {k: t["stt"][k] for k in ("voice", "rate_wpm", "snr_db")}})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True, help="CTranslate2 whisper directory (read in place)")
    ap.add_argument("--verify", type=int, default=24, help="turns re-decoded with the stock model to check the audio")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("faster_whisper", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if sys.platform != "darwin":
        log.error("needs macOS `say`")
        return 1
    model_dir = Path(args.model).expanduser().resolve()
    sha = model_sha1(model_dir)
    voices = available_voices()
    work = items()
    bad = [it["key"] for it in work if pick_condition(it["key"], voices)[:3] != tuple(it["stored"].values())]
    if bad:
        log.error("%d utterances no longer get the stored voice/rate/SNR (installed voices changed?): %s", len(bad), bad[:5])
        return 1
    log.info("%d utterances; conditions reproduce the stt split exactly; model %s (model.bin sha1 %s)",
             len(work), model_dir, sha[:12])

    t0 = time.perf_counter()
    check = {"n": 0, "identical": 0, "mismatches": []}
    with tempfile.TemporaryDirectory(prefix="snitch-stt-ft-") as td:
        tmp = Path(td)
        if args.verify:
            stock = load_whisper()
            for it in random.Random("stt-ft-verify").sample(work, min(args.verify, len(work))):
                audio, _ = audio_for(it["text"], it["key"], voices, tmp)
                same = normalize_stt(transcribe(stock, audio)) == it["stock"]
                check["n"] += 1
                check["identical"] += same
                if not same:
                    check["mismatches"].append(it["key"])
            del stock
            log.info("audio check: %d/%d stock transcripts reproduced word for word", check["identical"], check["n"])
        model = load_ft(model_dir)
        transcribe_live(model, np.zeros(8000, dtype=np.float32))  # warm-up
        lat = []
        for n, it in enumerate(work, 1):
            audio, cond = audio_for(it["text"], it["key"], voices, tmp)
            s = time.perf_counter()
            raw = transcribe_live(model, audio)
            lat.append(time.perf_counter() - s)
            del audio
            it["ft"] = {"text": normalize_stt(raw), **cond, "wer": round(wer(it["text"], raw), 3)}
            if n % 50 == 0:
                log.info("%d/%d, %.0f s", n, len(work), time.perf_counter() - t0)

    turns = [it for it in work if it["set"] == "turns"]
    TURNS_FT.write_text("".join(json.dumps({
        "id": it["row"]["id"], "input": it["ft"]["text"], "labels": it["row"]["labels"], "kind": it["row"]["kind"],
        "split": "stt_ft", "style": it["row"].get("style", "plain"), "source": it["row"]["source"],
        "clean_input": it["text"], "stt": {k: it["ft"][k] for k in ("voice", "rate_wpm", "snr_db", "wer")},
    }, ensure_ascii=False) + "\n" for it in turns), encoding="utf-8")
    wers = {"turns": [it["ft"]["wer"] for it in turns]}
    for cs, d in CALL_SETS.items():
        rows = [it for it in work if it["set"] == cs]
        (d / "stt_ft.jsonl").write_text("".join(json.dumps({
            "call": it["call"], "turn": it["turn"], "clean": it["text"], **it["ft"]}, ensure_ascii=False) + "\n"
            for it in rows), encoding="utf-8")
        wers[cs] = [it["ft"]["wer"] for it in rows]
    stock_w = {"turns": [wer(it["text"], it["stock"]) for it in turns]}
    for cs in CALL_SETS:
        stock_w[cs] = [wer(it["text"], it["stock"]) for it in work if it["set"] == cs]
    MANIFEST_FT.write_text(json.dumps({
        "split": "stt_ft", "built_on": date.today().isoformat(),
        "model_dir": str(model_dir), "model_bin_sha1": sha,
        "decoding": {**DECODING, "no_speech_filter": "drop segment if no_speech_prob > 0.6 and avg_logprob < -1.0",
                     "hallucinations": sorted(HALLUCINATIONS), "prompt": None, "hotwords": None,
                     "compute_type": "int8", "device": "cpu", "cpu_threads": 4},
        "audio": "the stt split's audio, regenerated from the same text, voice, rate, SNR and noise seed",
        "audio_check": check, "masks": "none (stt masks apply to the stt split only)",
        "files": {"turns": str(TURNS_FT.relative_to(REPO)),
                  **{cs: str((d / "stt_ft.jsonl").relative_to(REPO)) for cs, d in CALL_SETS.items()}},
        "wer_mean": {k: round(statistics.mean(v), 4) for k, v in wers.items()},
        "stock_wer_mean_same_scorer": {k: round(statistics.mean(v), 4) for k, v in stock_w.items()},
        "latency_s": {"p50": round(statistics.median(lat), 3), "mean": round(statistics.mean(lat), 3)},
    }, indent=1) + "\n", encoding="utf-8")
    log.info("wrote stt_ft: mean WER %s (stock %s), decode p50 %.2f s, %.0f s total",
             {k: round(statistics.mean(v), 3) for k, v in wers.items()},
             {k: round(statistics.mean(v), 3) for k, v in stock_w.items()}, statistics.median(lat),
             time.perf_counter() - t0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
