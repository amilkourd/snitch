"""Training-time phone channel: a randomized superset of the benchmark's channel.

The benchmark (bench_channel.py) uses one fixed recipe: pink noise at 12-28 dB SNR, a 300-3400 Hz
raised-cosine band, 8-bit mu-law, FFT upsampling. Training draws every step at random from a wider
space, so the model learns phone audio in general instead of that one recipe:

  speed 0.9-1.1x, reverb, caller level -32..-10 dBFS,
  noise: white / pink / brown / babble (other utterances) / hum / cafe / street, SNR 5-30 dB,
  clipping, AGC, line echo, 8 kHz resampling,
  band edges 200-450 Hz / 2900-3600 Hz (Butterworth or raised cosine),
  codec: G.711 mu-law or A-law (8-bit), or linear, sometimes extra bit loss,
  bursty packet loss of 20 ms frames (0.5-8 %) with zero / repeat / noise concealment,
  back to 16 kHz by polyphase or FFT upsampling.

About 12 % of examples stay clean (16 kHz, light noise at most) to keep wideband speech intact.

version=2 (round 2) models the mobile leg before Vonage as well: speakerphone acoustics, TV noise
(competing speech + music), AGC pumping, then a mobile codec (AMR-NB 4.75-12.2 kbit/s, GSM-FR or
Opus 6-12 kbit/s, with 0-5 % frame loss and the codec's own concealment, stt/phonecodecs.py), then the
PSTN leg (G.711 + its own packet loss). version=1 is the round-1 channel, unchanged.

    python stt/channel.py --demo   # writes a few examples to stt/data/channel_demo/ (gitignored)
"""

from __future__ import annotations

import numpy as np
from scipy import signal

SR = 16000
SR_PHONE = 8000
MU = 255.0
A = 87.6


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x ** 2)) + 1e-9)


def _colored(n: int, rng: np.random.Generator, exponent: float) -> np.ndarray:
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.arange(len(spec), dtype=np.float64)
    f[0] = 1.0
    out = np.fft.irfft(spec / f ** (exponent / 2), n=n)
    return out / (np.std(out) + 1e-12)


def _babble(n: int, rng: np.random.Generator, pool: list[np.ndarray] | None) -> np.ndarray:
    if not pool:
        return _colored(n, rng, 1.0)
    out = np.zeros(n)
    for _ in range(rng.integers(3, 7)):
        src = pool[rng.integers(len(pool))].astype(np.float64)
        if src.dtype != np.float64 or np.abs(src).max() > 2:
            src = src / 32768.0
        if len(src) == 0:
            continue
        reps = int(np.ceil(n / len(src))) + 1
        src = np.tile(src, reps)
        off = rng.integers(0, len(src) - n)
        out += src[off:off + n] / (_rms(src) + 1e-9)
    return out / (np.std(out) + 1e-12)


def make_noise(n: int, sr: int, rng: np.random.Generator, pool: list[np.ndarray] | None) -> np.ndarray:
    kind = rng.choice(["white", "pink", "brown", "babble", "hum", "cafe", "street"],
                      p=[0.12, 0.22, 0.12, 0.2, 0.08, 0.14, 0.12])
    if kind == "white":
        return rng.standard_normal(n)
    if kind == "pink":
        return _colored(n, rng, 1.0)
    if kind == "brown":
        return _colored(n, rng, 2.0)
    if kind == "babble":
        return _babble(n, rng, pool)
    if kind == "hum":
        t = np.arange(n) / sr
        f0 = rng.choice([50.0, 60.0])
        h = sum(rng.uniform(0.2, 1.0) / k * np.sin(2 * np.pi * f0 * k * t + rng.uniform(0, 6.3)) for k in range(1, 8))
        h = h + 0.3 * _colored(n, rng, 1.0)
        return h / (np.std(h) + 1e-12)
    if kind == "cafe":
        x = 0.7 * _babble(n, rng, pool) + 0.5 * _colored(n, rng, 1.0)
        return x / (np.std(x) + 1e-12)
    # street: brown rumble + passing bursts
    x = _colored(n, rng, 2.0)
    env = np.ones(n)
    for _ in range(rng.integers(0, 4)):
        c, w = rng.integers(0, n), rng.integers(sr // 4, sr * 2)
        idx = np.arange(max(0, c - w), min(n, c + w))
        env[idx] += 3 * np.exp(-((idx - c) / (w / 2.5)) ** 2)
    x = x * env + 0.3 * rng.standard_normal(n)
    return x / (np.std(x) + 1e-12)


def _reverb(x: np.ndarray, sr: int, rng: np.random.Generator) -> np.ndarray:
    rt60 = rng.uniform(0.15, 0.6)
    n = int(rt60 * sr)
    t = np.arange(n) / sr
    rir = rng.standard_normal(n) * np.exp(-6.9 * t / rt60)
    rir[0] = 1.0 / rng.uniform(0.3, 1.0)
    rir /= np.sqrt(np.sum(rir ** 2))
    wet = signal.fftconvolve(x, rir)[: len(x)]
    mix = rng.uniform(0.3, 0.9)
    return mix * wet + (1 - mix) * x


def _speed(x: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    factor = rng.uniform(0.9, 1.1)
    up = 100
    down = int(round(100 * factor))
    return signal.resample_poly(x, up, down)


def _bandpass(x: np.ndarray, sr: int, lo: float, hi: float, rng: np.random.Generator) -> np.ndarray:
    if rng.random() < 0.5:
        sos = signal.butter(int(rng.integers(2, 7)), [lo, min(hi, sr / 2 - 50)], btype="band", fs=sr, output="sos")
        return signal.sosfiltfilt(sos, x)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
    edge = rng.uniform(50, 200)
    gain = np.clip((freqs - (lo - edge)) / edge, 0, 1) * np.clip(((hi + edge) - freqs) / edge, 0, 1)
    gain = 0.5 - 0.5 * np.cos(np.pi * gain)
    return np.fft.irfft(spec * gain, n=len(x))


def _mulaw(x: np.ndarray, bits: int) -> np.ndarray:
    x = np.clip(x, -1.0, 1.0)
    y = np.sign(x) * np.log1p(MU * np.abs(x)) / np.log1p(MU)
    levels = 2 ** bits - 1
    q = np.round((y + 1.0) / 2.0 * levels) / levels * 2.0 - 1.0
    return np.sign(q) * ((1.0 + MU) ** np.abs(q) - 1.0) / MU


def _alaw(x: np.ndarray, bits: int) -> np.ndarray:
    x = np.clip(x, -1.0, 1.0)
    ax = np.abs(x)
    y = np.where(ax < 1 / A, A * ax / (1 + np.log(A)), (1 + np.log(np.maximum(A * ax, 1e-12))) / (1 + np.log(A)))
    y = np.sign(x) * y
    levels = 2 ** bits - 1
    q = np.round((y + 1.0) / 2.0 * levels) / levels * 2.0 - 1.0
    aq = np.abs(q)
    lin = np.where(aq < 1 / (1 + np.log(A)), aq * (1 + np.log(A)) / A, np.exp(aq * (1 + np.log(A)) - 1) / A)
    return np.sign(q) * lin


def _packet_loss(x: np.ndarray, sr: int, rng: np.random.Generator) -> np.ndarray:
    frame = int(0.02 * sr)
    n = len(x) // frame
    if n < 3:
        return x
    p_loss = rng.uniform(0.005, 0.08)
    mean_burst = rng.uniform(1.0, 3.0)
    p_exit = 1.0 / mean_burst
    p_enter = p_loss * p_exit / max(1e-6, 1 - p_loss)
    mode = rng.choice(["zero", "repeat", "noise"], p=[0.4, 0.4, 0.2])
    out = x.copy()
    lost = False
    level = _rms(x)
    for i in range(1, n):
        lost = (rng.random() > p_exit) if lost else (rng.random() < p_enter)
        if not lost:
            continue
        seg = slice(i * frame, (i + 1) * frame)
        if mode == "zero":
            out[seg] = 0.0
        elif mode == "repeat":
            out[seg] = out[(i - 1) * frame:i * frame] * rng.uniform(0.5, 0.9)
        else:
            out[seg] = rng.standard_normal(frame) * level * 0.05
    return out


def _agc(x: np.ndarray, sr: int, rng: np.random.Generator) -> np.ndarray:
    win = int(sr * rng.uniform(0.05, 0.3))
    env = np.sqrt(np.convolve(x ** 2, np.ones(win) / win, mode="same") + 1e-8)
    target = _rms(x)
    gain = np.clip(target / env, 0.25, rng.uniform(2.0, 6.0))
    return x * gain


def _echo(x: np.ndarray, sr: int, rng: np.random.Generator) -> np.ndarray:
    d = int(sr * rng.uniform(0.03, 0.25))
    y = x.copy()
    y[d:] += rng.uniform(0.1, 0.35) * x[:-d]
    return y


def _upsample_fft(x: np.ndarray) -> np.ndarray:
    spec = np.fft.rfft(x)
    n = len(x) * 2
    padded = np.zeros(n // 2 + 1, dtype=complex)
    padded[: len(spec)] = spec
    return np.fft.irfft(padded, n=n) * 2.0


def _speakerphone(x: np.ndarray, sr: int, rng: np.random.Generator) -> np.ndarray:
    """Phone on the table: room reverb, small loudspeaker (no lows, resonant mids), far mic."""
    rt60 = rng.uniform(0.4, 1.0)
    n = int(rt60 * sr)
    t = np.arange(n) / sr
    rir = rng.standard_normal(n) * np.exp(-6.9 * t / rt60)
    rir[0] = rng.uniform(0.2, 0.6)
    rir /= np.sqrt(np.sum(rir ** 2))
    wet = signal.fftconvolve(x, rir)[: len(x)]
    y = rng.uniform(0.6, 0.95) * wet + (1 - rng.uniform(0.6, 0.95)) * x
    sos = signal.butter(2, rng.uniform(300, 600), btype="high", fs=sr, output="sos")
    y = signal.sosfilt(sos, y)
    f0 = rng.uniform(1800, 3200)
    b, a = signal.iirpeak(f0, rng.uniform(1.5, 4.0), fs=sr)
    return 0.6 * y + 0.4 * signal.lfilter(b, a, y)


def _tv(n: int, sr: int, rng: np.random.Generator, pool: list[np.ndarray] | None) -> np.ndarray:
    """A TV in the room: one or two intelligible voices plus music."""
    speech = np.zeros(n)
    if pool:
        for _ in range(rng.integers(1, 3)):
            src = pool[rng.integers(len(pool))].astype(np.float64)
            src = src / 32768.0 if np.abs(src).max() > 2 else src
            if len(src) == 0:
                continue
            src = np.tile(src, int(np.ceil(n / len(src))) + 1)
            off = rng.integers(0, len(src) - n)
            speech += src[off:off + n] / (_rms(src) + 1e-9)
    t = np.arange(n) / sr
    music = np.zeros(n)
    beat = rng.uniform(0.3, 0.7)
    for k in range(int(n / sr / beat) + 1):
        start = int(k * beat * sr)
        if start >= n:
            break
        f = 110 * 2 ** (rng.integers(0, 24) / 12)
        seg = np.arange(n - start) / sr
        env = np.exp(-seg / rng.uniform(0.2, 0.8))
        music[start:] += env * sum(np.sin(2 * np.pi * f * h * seg) / h for h in (1, 2, 3))
    music = music / (np.std(music) + 1e-12)
    x = rng.uniform(0.5, 1.0) * speech / (np.std(speech) + 1e-12 if speech.any() else 1) + rng.uniform(0.3, 1.0) * music
    x = x + 0.2 * _colored(n, rng, 1.0)
    return x / (np.std(x) + 1e-12)


def _agc_pump(x: np.ndarray, sr: int, rng: np.random.Generator) -> np.ndarray:
    """Phone AGC with fast attack and slow release: background swells in the pauses."""
    a = np.exp(-1.0 / (sr * rng.uniform(0.002, 0.01)))
    r = np.exp(-1.0 / (sr * rng.uniform(0.15, 0.6)))
    env = np.empty_like(x)
    e = 1e-4
    ax = np.abs(x)
    for i in range(len(x)):  # sample loop at 16 kHz, fine for a few seconds of audio
        e = a * e + (1 - a) * ax[i] if ax[i] > e else r * e + (1 - r) * ax[i]
        env[i] = e
    target = _rms(x) * rng.uniform(1.0, 2.0)
    return x * np.clip(target / (env + 1e-6), 0.2, rng.uniform(4.0, 10.0))


def _degrade_v2(x: np.ndarray, rng: np.random.Generator, pool: list[np.ndarray] | None) -> np.ndarray:
    import phonecodecs as phone_codecs  # stt/phonecodecs.py: ctypes AMR-NB / GSM-FR / Opus

    pad = np.zeros(int(rng.uniform(0.05, 0.3) * SR))
    x = np.concatenate([pad, x, pad])
    u = rng.random()
    if u < 0.2:
        x = _speakerphone(x, SR, rng)
    elif u < 0.35:
        x = _reverb(x, SR, rng)
    level = 10 ** (rng.uniform(-32, -10) / 20)
    x = x * (level / _rms(x[len(pad):len(x) - len(pad)]))
    if rng.random() < 0.92:
        if rng.random() < 0.18:
            noise, snr = _tv(len(x), SR, rng, pool), rng.uniform(5, 20)
        else:
            noise, snr = make_noise(len(x), SR, rng, pool), rng.uniform(5, 30)
        x = x + noise * level / (10 ** (snr / 20))
    if rng.random() < 0.15:
        g = 10 ** (rng.uniform(6, 18) / 20)
        x = np.clip(x * g, -1, 1) if rng.random() < 0.6 else np.tanh(x * g)
    if rng.random() < 0.25:
        x = _agc_pump(x, SR, rng)
    x8 = signal.resample_poly(x, 1, 2)
    x8 = _bandpass(x8, SR_PHONE, rng.uniform(100, 350), rng.uniform(3300, 3900), rng)
    peak = np.abs(x8).max()
    if peak > 1:
        x8 = x8 / peak
    if rng.random() < 0.6:  # mobile leg
        x8, _ = phone_codecs.mobile_codec(x8, rng)
    x8 = _bandpass(x8, SR_PHONE, rng.uniform(250, 400), rng.uniform(3200, 3500), rng)  # PSTN leg
    peak = np.abs(x8).max()
    if peak > 1:
        x8 = x8 / peak
    if rng.random() < 0.85:
        x8 = _mulaw(x8, 8) if rng.random() < 0.6 else _alaw(x8, 8)
    if rng.random() < 0.25:
        x8 = _packet_loss(x8, SR_PHONE, rng)
    if rng.random() < 0.1:
        x8 = _echo(x8, SR_PHONE, rng)
    if rng.random() < 0.3:
        x8 = x8 + rng.standard_normal(len(x8)) * _rms(x8) / (10 ** (rng.uniform(25, 40) / 20))
    y = signal.resample_poly(x8, 2, 1) if rng.random() < 0.6 else _upsample_fft(x8)
    peak = np.abs(y).max()
    if peak > 1:
        y = y / peak
    return y.astype(np.float32)


def degrade(x16k: np.ndarray, rng: np.random.Generator, pool: list[np.ndarray] | None = None,
            clean_prob: float = 0.12, version: int = 1) -> np.ndarray:
    """Clean 16 kHz float audio -> randomized phone-call audio at 16 kHz (float32)."""
    x = np.asarray(x16k, dtype=np.float64)
    if len(x) < SR // 10:
        return x.astype(np.float32)
    if version == 3:  # mix: half round-1 channel, half round-2 mobile channel
        version = 1 if rng.random() < 0.5 else 2
    if rng.random() < 0.3:
        x = _speed(x, rng)
    if rng.random() < clean_prob:
        x = x * (10 ** (rng.uniform(-30, -12) / 20) / _rms(x))
        if rng.random() < 0.5:
            x = x + make_noise(len(x), SR, rng, pool) * _rms(x) / (10 ** (rng.uniform(20, 40) / 20))
        return np.clip(x, -1, 1).astype(np.float32)
    if version == 2:
        return _degrade_v2(x, rng, pool)

    pad = np.zeros(int(rng.uniform(0.05, 0.3) * SR))
    x = np.concatenate([pad, x, pad])
    if rng.random() < 0.2:
        x = _reverb(x, SR, rng)
    level = 10 ** (rng.uniform(-32, -10) / 20)
    x = x * (level / _rms(x[len(pad):len(x) - len(pad)]))
    if rng.random() < 0.92:
        snr = rng.uniform(5, 30)
        x = x + make_noise(len(x), SR, rng, pool) * level / (10 ** (snr / 20))
    if rng.random() < 0.15:  # mic / line overload
        g = 10 ** (rng.uniform(6, 18) / 20)
        x = np.clip(x * g, -1, 1) if rng.random() < 0.6 else np.tanh(x * g)
    if rng.random() < 0.2:
        x = _agc(x, SR, rng)

    x8 = signal.resample_poly(x, 1, 2)
    x8 = _bandpass(x8, SR_PHONE, rng.uniform(200, 450), rng.uniform(2900, 3600), rng)
    if rng.random() < 0.1:
        x8 = _echo(x8, SR_PHONE, rng)
    peak = np.abs(x8).max()
    if peak > 1:
        x8 = x8 / peak
    codec = rng.choice(["mulaw", "alaw", "linear"], p=[0.5, 0.3, 0.2])
    bits = 8 if rng.random() < 0.9 else int(rng.integers(6, 8))
    if codec == "mulaw":
        x8 = _mulaw(x8, bits)
    elif codec == "alaw":
        x8 = _alaw(x8, bits)
    if rng.random() < 0.4:
        x8 = _packet_loss(x8, SR_PHONE, rng)
    if rng.random() < 0.3:  # line hiss after the codec
        x8 = x8 + rng.standard_normal(len(x8)) * _rms(x8) / (10 ** (rng.uniform(25, 40) / 20))
    y = signal.resample_poly(x8, 2, 1) if rng.random() < 0.6 else _upsample_fft(x8)
    peak = np.abs(y).max()
    if peak > 1:
        y = y / peak
    return y.astype(np.float32)


if __name__ == "__main__":
    import argparse
    import wave
    from pathlib import Path

    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()
    if args.demo:
        import json
        stt = Path(__file__).resolve().parent
        man = [json.loads(l) for l in (stt / "data" / "say" / "shard_00.jsonl").read_text().splitlines()][:6]
        z = np.load(stt / "data" / "say" / "shard_00.npz")
        pool = [z[m["id"]] for m in man]
        out = stt / "data" / "channel_demo"
        out.mkdir(parents=True, exist_ok=True)
        rng = np.random.default_rng(0)
        for i, m in enumerate(man):
            y = degrade(z[m["id"]].astype(np.float32) / 32768, rng, pool)
            with wave.open(str(out / f"{i}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes((y * 32767).astype("<i2").tobytes())
        print(f"wrote {len(man)} demos to {out}")
