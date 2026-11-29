"""Real STT split: macOS `say` -> phone-line degradation -> faster-whisper base.en (int8).

For every benchmark row (and every caller turn of the call scripts) this:
  1. synthesizes the clean text with `say`, rotating voices and speaking rates,
  2. degrades it like a phone call: 8 kHz, background noise, 300-3400 Hz band, 8-bit mu-law,
     then back to 16 kHz (what the Vonage websocket hands the live path),
  3. transcribes it with faster-whisper base.en int8, the live-path STT model,
  4. stores the transcript (lowercased) as the `stt` version with the clean row's labels.

Audio only ever lives in a temp dir and in memory; nothing audio is written to the repo.
The output is committed and frozen: rerunning only fills in rows that are missing or whose
clean text changed (use --force to redo everything).

    python -m eval.stt_pipeline            # data/bench/turns.jsonl -> data/bench/turns_stt.jsonl
    python -m eval.stt_pipeline --calls    # adds "stt" to every caller turn in data/calls/*.json
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("stt_pipeline")

REPO = Path(__file__).resolve().parent.parent
BENCH = REPO / "data" / "bench"
TURNS = BENCH / "turns.jsonl"
TURNS_STT = BENCH / "turns_stt.jsonl"
CALLS_DIR = REPO / "data" / "calls"
MANIFEST = BENCH / "stt_manifest.json"

SEED = "snitch-bench-v1"
WHISPER_MODEL = "base.en"
COMPUTE_TYPE = "int8"
BEAM_SIZE = 5
# Natural voices (US, GB, AU, IE, ZA, IN accents) count twice; five robotic US voices add variety.
# A first pass with all 22 English voices gave mean WER 0.25: the UK Eloquence voices, Kathy and
# Grandma/Grandpa (0.29-0.43) garble far more than a human caller would, so they are left out.
NATURAL_VOICES = ["Samantha", "Daniel", "Karen", "Moira", "Tessa", "Rishi"]
ROBOTIC_VOICES = ["Fred", "Ralph", "Eddy (English (US))", "Reed (English (US))", "Rocko (English (US))"]
VOICES = NATURAL_VOICES * 2 + ROBOTIC_VOICES
RATES_WPM = [145, 160, 175, 190, 205, 220, 235]
SNR_DB = (12.0, 28.0)
BAND_HZ = (300.0, 3400.0)
MU = 255.0


# ---------------------------------------------------------------------------- synthesis

def available_voices() -> list[str]:
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=True).stdout
    # lines look like "Eddy (English (UK)) en_GB    # Hello! My name is Eddy."
    names = {m.group(1) for line in out.splitlines()
             if (m := re.match(r"^(.*?)\s+[a-z]{2,3}_[A-Za-z0-9]+\s+#", line))}
    voices = [v for v in VOICES if v in names]
    if not voices:
        raise RuntimeError("none of the benchmark voices are installed (macOS `say`)")
    return voices


def synthesize_8k(text: str, voice: str, rate: int, tmp: Path) -> np.ndarray:
    """`say` straight to 8 kHz 16-bit PCM in a temp file, returned as float in [-1, 1]."""
    path = tmp / "turn.wav"
    subprocess.run(
        ["say", "-v", voice, "-r", str(rate), "--file-format=WAVE", "--data-format=LEI16@8000",
         "-o", str(path), text],
        check=True, capture_output=True, timeout=60,
    )
    with wave.open(str(path)) as w:
        assert w.getframerate() == 8000 and w.getsampwidth() == 2
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        if w.getnchannels() > 1:
            pcm = pcm.reshape(-1, w.getnchannels()).mean(axis=1)
    path.unlink()
    return pcm.astype(np.float64) / 32768.0


# ---------------------------------------------------------------------------- phone line

def _bandpass(x: np.ndarray, sr: int, lo: float, hi: float) -> np.ndarray:
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
    # raised-cosine edges (100 Hz wide) instead of a brick wall, to avoid ringing
    gain = np.clip((freqs - (lo - 100)) / 100, 0, 1) * np.clip(((hi + 100) - freqs) / 100, 0, 1)
    gain = 0.5 - 0.5 * np.cos(np.pi * gain)
    return np.fft.irfft(spec * gain, n=len(x))


def _pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    white = rng.standard_normal(n)
    spec = np.fft.rfft(white)
    f = np.arange(len(spec), dtype=np.float64)
    f[0] = 1.0
    pink = np.fft.irfft(spec / np.sqrt(f), n=n)
    return pink / (np.std(pink) + 1e-12)


def _mulaw_8bit(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, -1.0, 1.0)
    y = np.sign(x) * np.log1p(MU * np.abs(x)) / np.log1p(MU)
    q = np.round((y + 1.0) / 2.0 * 255.0) / 255.0 * 2.0 - 1.0  # 256 levels, like G.711
    return np.sign(q) * ((1.0 + MU) ** np.abs(q) - 1.0) / MU


def _upsample_2x(x: np.ndarray) -> np.ndarray:
    spec = np.fft.rfft(x)
    n = len(x) * 2
    padded = np.zeros(n // 2 + 1, dtype=complex)
    padded[: len(spec)] = spec
    return np.fft.irfft(padded, n=n) * 2.0


def phone_line(x8k: np.ndarray, snr_db: float, rng: np.random.Generator) -> np.ndarray:
    """8 kHz clean speech -> noisy, band-limited, mu-law coded speech at 16 kHz (float32)."""
    pad = np.zeros(int(0.25 * 8000))
    x = np.concatenate([pad, x8k, pad])
    speech_rms = np.sqrt(np.mean(x8k ** 2)) + 1e-9
    x = x * (10 ** (rng.uniform(-24, -18) / 20) / speech_rms)  # caller level -24..-18 dBFS
    level = np.sqrt(np.mean(x[len(pad):-len(pad)] ** 2))
    noise = _pink_noise(len(x), rng) * level / (10 ** (snr_db / 20))
    x = _bandpass(x + noise, 8000, *BAND_HZ)
    x = _mulaw_8bit(x)
    return _upsample_2x(x).astype(np.float32)


# ---------------------------------------------------------------------------- STT

def load_whisper():
    from faster_whisper import WhisperModel

    # 4 threads, 1 worker: the model and app agents share this laptop (coordinator rule)
    return WhisperModel(WHISPER_MODEL, device="cpu", compute_type=COMPUTE_TYPE, cpu_threads=4, num_workers=1)


def transcribe(model, audio16k: np.ndarray) -> str:
    segments, _info = model.transcribe(
        audio16k, language="en", beam_size=BEAM_SIZE, vad_filter=False,
        condition_on_previous_text=False, without_timestamps=True,
    )
    return " ".join(s.text.strip() for s in segments).strip()


def normalize_stt(raw: str) -> str:
    """What the tagger sees: whisper text lowercased, punctuation and digits left as whisper wrote them."""
    return " ".join(raw.lower().split())


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower())


def wer(ref: str, hyp: str) -> float:
    r, h = _words(ref), _words(hyp)
    if not r:
        return 0.0 if not h else 1.0
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / len(r)


def pick_condition(key: str, voices: list[str]) -> tuple[str, int, float, int]:
    rng = random.Random(f"{SEED}:{key}")
    return rng.choice(voices), rng.choice(RATES_WPM), round(rng.uniform(*SNR_DB), 1), rng.randrange(2**31)


def run_one(model, text: str, key: str, voices: list[str], tmp: Path) -> dict:
    voice, rate, snr, noise_seed = pick_condition(key, voices)
    clean = synthesize_8k(text, voice, rate, tmp)
    audio = phone_line(clean, snr, np.random.default_rng(noise_seed))
    raw = transcribe(model, audio)
    del clean, audio  # never kept
    return {"raw": raw, "voice": voice, "rate_wpm": rate, "snr_db": snr, "wer": round(wer(text, raw), 3)}


# ---------------------------------------------------------------------------- drivers

def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def build_turns(model, voices: list[str], force: bool) -> None:
    rows = _read_jsonl(TURNS)
    old = {r["id"]: r for r in _read_jsonl(TURNS_STT)} if TURNS_STT.exists() and not force else {}
    out, done = [], 0
    with tempfile.TemporaryDirectory(prefix="snitch-stt-") as td:
        tmp = Path(td)
        for i, row in enumerate(rows, 1):
            prev = old.get(row["id"])
            mask = []
            if prev and prev.get("clean_input") == row["input"]:
                stt = prev["stt"]
                mask = prev.get("mask", [])  # review masks survive reruns; new text drops them
            else:
                stt = run_one(model, row["input"], row["id"], voices, tmp)
                done += 1
                if done % 20 == 0:
                    log.info("%d/%d transcribed", i, len(rows))
            out.append({
                "id": row["id"], "input": normalize_stt(stt["raw"]), "labels": row["labels"],
                "kind": row["kind"], "split": "stt", "style": row.get("style", "plain"),
                "source": row["source"], "clean_input": row["input"], "stt": stt,
                **({"mask": [l for l in mask if l in row["labels"]]} if mask else {}),
            })
    TURNS_STT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
    w = [r["stt"]["wer"] for r in out]
    log.info("wrote %s: %d rows (%d new), mean WER %.3f, rows with WER>0: %d",
             TURNS_STT.relative_to(REPO), len(out), done, float(np.mean(w)), sum(x > 0 for x in w))


def build_calls(model, voices: list[str], force: bool, calls_dir: Path = CALLS_DIR) -> None:
    with tempfile.TemporaryDirectory(prefix="snitch-stt-") as td:
        tmp = Path(td)
        for path in sorted(p for p in calls_dir.glob("*.json") if p.name not in ("FROZEN.json", "stt_manifest.json")):
            call = json.loads(path.read_text(encoding="utf-8"))
            changed = False
            for i, turn in enumerate(call["turns"]):
                if turn["speaker"] != "caller":
                    continue
                prev = turn.get("stt")
                if prev and prev.get("clean") == turn["text"] and not force:
                    continue
                stt = run_one(model, turn["text"], f"{call['id']}:{i}", voices, tmp)
                turn["stt"] = {"text": normalize_stt(stt["raw"]), "clean": turn["text"],
                               **{k: v for k, v in stt.items() if k != "raw"}}
                changed = True
            if changed:
                path.write_text(json.dumps(call, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
                log.info("transcribed caller turns of %s", path.name)


def write_manifest(voices: list[str], path: Path | None = None) -> None:
    (path or MANIFEST).write_text(json.dumps({
        "chain": "macOS say @8 kHz -> pink noise -> 300-3400 Hz band -> 8-bit mu-law -> 16 kHz -> faster-whisper",
        "whisper_model": WHISPER_MODEL, "compute_type": COMPUTE_TYPE, "beam_size": BEAM_SIZE,
        "language": "en", "vad_filter": False, "normalization": "lowercase, whitespace collapsed",
        "seed": SEED, "voices": voices, "rates_wpm": RATES_WPM, "snr_db": list(SNR_DB),
        "band_hz": list(BAND_HZ), "macos": subprocess.run(["sw_vers", "-productVersion"],
                                                          capture_output=True, text=True).stdout.strip(),
    }, indent=1) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--calls", action="store_true", help="transcribe the call scripts' caller turns")
    ap.add_argument("--turns", action="store_true", help="transcribe the turn-level set (default)")
    ap.add_argument("--force", action="store_true", help="redo every row, not only new/changed ones")
    ap.add_argument("--calls-set", default="calls", help="call set for --calls: calls (frozen v1) or calls_v2")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if sys.platform != "darwin":
        log.error("needs macOS `say`; the committed transcripts are the frozen split")
        return 1
    voices = available_voices()
    t0 = time.perf_counter()
    model = load_whisper()
    from eval.common import CALL_SETS

    if args.calls and args.calls_set != "calls":  # a later held-out call set: its own manifest, nothing else
        build_calls(model, voices, args.force, CALL_SETS[args.calls_set])
        write_manifest(voices, CALL_SETS[args.calls_set] / "stt_manifest.json")
        log.info("done in %.0f s", time.perf_counter() - t0)
        return 0
    if args.turns or not args.calls:
        build_turns(model, voices, args.force)
    if args.calls:
        build_calls(model, voices, args.force)
    write_manifest(voices)
    log.info("done in %.0f s", time.perf_counter() - t0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
