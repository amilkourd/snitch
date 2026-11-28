"""Frozen copy of the benchmark's phone channel (eval/stt_pipeline.py, benchmark branch @ 88bf8e1).

The held-out WER test must hear exactly what the benchmark hears, so this file copies the
benchmark's synthesis and degradation code unchanged (same seed, voices, rates, SNR range,
band, mu-law, upsampling). Do not tune it. Training uses stt/channel.py, a wider channel.

Same key -> same voice, rate, SNR and noise -> the same audio the benchmark transcribed.
"""

from __future__ import annotations

import random
import re
import subprocess
import wave
from pathlib import Path

import numpy as np

SEED = "snitch-bench-v1"
NATURAL_VOICES = ["Samantha", "Daniel", "Karen", "Moira", "Tessa", "Rishi"]
ROBOTIC_VOICES = ["Fred", "Ralph", "Eddy (English (US))", "Reed (English (US))", "Rocko (English (US))"]
VOICES = NATURAL_VOICES * 2 + ROBOTIC_VOICES
BENCH_VOICES = sorted(set(VOICES))  # never used for training audio
RATES_WPM = [145, 160, 175, 190, 205, 220, 235]
SNR_DB = (12.0, 28.0)
BAND_HZ = (300.0, 3400.0)
MU = 255.0


def available_voices() -> list[str]:
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=True).stdout
    names = {m.group(1) for line in out.splitlines()
             if (m := re.match(r"^(.*?)\s+[a-z]{2,3}_[A-Za-z0-9]+\s+#", line))}
    voices = [v for v in VOICES if v in names]
    if not voices:
        raise RuntimeError("none of the benchmark voices are installed (macOS `say`)")
    return voices


def synthesize(text: str, voice: str, rate: int, tmp: Path, sr: int = 8000) -> np.ndarray:
    """`say` to 16-bit PCM at `sr` in a temp file, returned as float64 in [-1, 1]."""
    path = tmp / f"turn_{sr}.wav"
    subprocess.run(
        ["say", "-v", voice, "-r", str(rate), "--file-format=WAVE", f"--data-format=LEI16@{sr}",
         "-o", str(path), text],
        check=True, capture_output=True, timeout=60,
    )
    with wave.open(str(path)) as w:
        assert w.getframerate() == sr and w.getsampwidth() == 2
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        if w.getnchannels() > 1:
            pcm = pcm.reshape(-1, w.getnchannels()).mean(axis=1)
    path.unlink()
    return pcm.astype(np.float64) / 32768.0


def _bandpass(x: np.ndarray, sr: int, lo: float, hi: float) -> np.ndarray:
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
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
    q = np.round((y + 1.0) / 2.0 * 255.0) / 255.0 * 2.0 - 1.0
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
    x = x * (10 ** (rng.uniform(-24, -18) / 20) / speech_rms)
    level = np.sqrt(np.mean(x[len(pad):-len(pad)] ** 2))
    noise = _pink_noise(len(x), rng) * level / (10 ** (snr_db / 20))
    x = _bandpass(x + noise, 8000, *BAND_HZ)
    x = _mulaw_8bit(x)
    return _upsample_2x(x).astype(np.float32)


def pick_condition(key: str, voices: list[str]) -> tuple[str, int, float, int]:
    rng = random.Random(f"{SEED}:{key}")
    return rng.choice(voices), rng.choice(RATES_WPM), round(rng.uniform(*SNR_DB), 1), rng.randrange(2**31)


def bench_wer(ref: str, hyp: str) -> float:
    """The benchmark's own WER (lowercase word regex, no normalizer), to check we match it."""
    r, h = re.findall(r"[a-z0-9']+", ref.lower()), re.findall(r"[a-z0-9']+", hyp.lower())
    if not r:
        return 0.0 if not h else 1.0
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / len(r)
