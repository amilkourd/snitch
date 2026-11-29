"""Synthetic test calls for the phone app: benchmark call scripts -> caller-side phone audio.

Reads call scripts (data/calls/*.json on the benchmark branch: synthetic fixtures, never
data/calls_v2/) and renders what the /phone websocket would carry: the caller's side only, 16 kHz
16-bit mono PCM. Caller turns go through the benchmark's own channel (eval/stt_pipeline.py:
macOS `say` at 8 kHz -> pink noise at the turn's SNR -> 300-3400 Hz band -> 8-bit mu-law -> 16 kHz),
with the voice and rate the benchmark recorded for that turn. Oma's turns become silence of
their length, so the 600 ms endpointer sees the same turn breaks as on a real call.

Outputs (both gitignored: audio stays out of git):
  mobile/fixtures/<call_id>.wav           for the server's sim and for listening
  mobile/src/generated/fixtures.ts        base64 PCM + expected labels, bundled into the app

    uv run --with numpy python mobile/scripts/make_fixtures.py scam_police_bail real_doctor_reminder
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import tempfile
import wave
import zlib
from pathlib import Path

import numpy as np

MOBILE = Path(__file__).resolve().parent.parent
BENCH_BRANCH = "benchmark"
SR = 16000
BAND_HZ = (300.0, 3400.0)
MU = 255.0
GAP_S = 1.0  # between two caller turns with no Oma turn in between
LEAD_S = 0.5


def load_call(call_id: str) -> dict:
    if "calls_v2" in call_id:
        sys.exit("data/calls_v2/ is the sealed test set: not used here")
    path = f"data/calls/{call_id}.json"
    out = subprocess.run(["git", "show", f"{BENCH_BRANCH}:{path}"], capture_output=True, text=True,
                         check=True, cwd=MOBILE)
    return json.loads(out.stdout)


def say_8k(text: str, voice: str, rate: int, tmp: Path) -> np.ndarray:
    path = tmp / "turn.wav"
    subprocess.run(["say", "-v", voice, "-r", str(rate), "--file-format=WAVE",
                    "--data-format=LEI16@8000", "-o", str(path), text],
                   check=True, capture_output=True, timeout=60)
    with wave.open(str(path)) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        if w.getnchannels() > 1:
            pcm = pcm.reshape(-1, w.getnchannels()).mean(axis=1)
    path.unlink()
    return pcm.astype(np.float64) / 32768.0


def bandpass(x: np.ndarray, sr: int, lo: float, hi: float) -> np.ndarray:
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
    gain = np.clip((freqs - (lo - 100)) / 100, 0, 1) * np.clip(((hi + 100) - freqs) / 100, 0, 1)
    gain = 0.5 - 0.5 * np.cos(np.pi * gain)
    return np.fft.irfft(spec * gain, n=len(x))


def pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.arange(len(spec), dtype=np.float64)
    f[0] = 1.0
    pink = np.fft.irfft(spec / np.sqrt(f), n=n)
    return pink / (np.std(pink) + 1e-12)


def mulaw_8bit(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, -1.0, 1.0)
    y = np.sign(x) * np.log1p(MU * np.abs(x)) / np.log1p(MU)
    q = np.round((y + 1.0) / 2.0 * 255.0) / 255.0 * 2.0 - 1.0
    return np.sign(q) * ((1.0 + MU) ** np.abs(q) - 1.0) / MU


def upsample_2x(x: np.ndarray) -> np.ndarray:
    spec = np.fft.rfft(x)
    n = len(x) * 2
    padded = np.zeros(n // 2 + 1, dtype=complex)
    padded[: len(spec)] = spec
    return np.fft.irfft(padded, n=n) * 2.0


def phone_line(x8k: np.ndarray, snr_db: float, rng: np.random.Generator) -> np.ndarray:
    pad = np.zeros(int(0.25 * 8000))
    x = np.concatenate([pad, x8k, pad])
    x = x * (10 ** (rng.uniform(-24, -18) / 20) / (np.sqrt(np.mean(x8k ** 2)) + 1e-9))
    level = np.sqrt(np.mean(x[len(pad):-len(pad)] ** 2))
    x = bandpass(x + pink_noise(len(x), rng) * level / (10 ** (snr_db / 20)), 8000, *BAND_HZ)
    return upsample_2x(mulaw_8bit(x))


def render(call: dict, tmp: Path) -> tuple[np.ndarray, list[dict]]:
    rng = np.random.default_rng(zlib.crc32(call["id"].encode()))
    parts: list[np.ndarray] = [np.zeros(int(LEAD_S * SR))]
    expected: list[dict] = []
    prev_caller = False
    for turn in call["turns"]:
        if turn["speaker"] != "caller":
            parts.append(np.zeros(int(float(turn.get("sec", 2.0)) * SR)))
            prev_caller = False
            continue
        if prev_caller:
            parts.append(np.zeros(int(GAP_S * SR)))
        stt = turn.get("stt") or {}
        audio = phone_line(say_8k(turn["text"], stt.get("voice", "Samantha"), int(stt.get("rate_wpm", 190)), tmp),
                           float(stt.get("snr_db", 22.0)), rng)
        parts.append(audio)
        expected.append({"text": turn["text"], "labels": turn.get("labels", [])})
        prev_caller = True
    parts.append(np.zeros(int(1.0 * SR)))
    return np.concatenate(parts), expected


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("calls", nargs="+", help="call ids from data/calls/ on the benchmark branch")
    args = ap.parse_args()
    (MOBILE / "fixtures").mkdir(exist_ok=True)
    (MOBILE / "src" / "generated").mkdir(parents=True, exist_ok=True)
    entries = []
    with tempfile.TemporaryDirectory() as td:
        for call_id in args.calls:
            call = load_call(call_id)
            audio, expected = render(call, Path(td))
            pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
            with wave.open(str(MOBILE / "fixtures" / f"{call_id}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes(pcm.tobytes())
            entries.append({"id": call["id"], "title": call.get("type", call["id"]),
                            "isScam": bool(call.get("is_scam")), "seconds": round(len(pcm) / SR, 1),
                            "expected": expected, "pcmBase64": base64.b64encode(pcm.tobytes()).decode()})
            print(f"{call_id}: {len(pcm) / SR:.1f} s, {len(expected)} caller turns")
    ts = ("// Generated by mobile/scripts/make_fixtures.py from the benchmark's synthetic call scripts.\n"
          "// Gitignored: audio stays out of git.\n"
          "import type { Fixture } from '../fixtureTypes';\n\n"
          f"export const FIXTURES: Fixture[] = {json.dumps(entries)};\n")
    (MOBILE / "src" / "generated" / "fixtures.ts").write_text(ts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
