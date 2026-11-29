import numpy as np

from server.stt import FRAME_BYTES, MAX_SEGMENT_S, SAMPLE_RATE, Endpointer


def tone(seconds: float, amp: int = 6000) -> bytes:
    """Speech-like signal: 220 Hz "syllables" of 200 ms with 80 ms gaps."""
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    gate = ((t * 1000) % 280) < 200
    return (amp * np.sin(2 * np.pi * 220 * t) * gate).astype("<i2").tobytes()


def silence(seconds: float) -> bytes:
    return np.zeros(int(seconds * SAMPLE_RATE), dtype="<i2").tobytes()


def feed_all(ep: Endpointer, pcm: bytes, chunk: int = FRAME_BYTES):
    out = []
    for i in range(0, len(pcm), chunk):
        out += ep.feed(pcm[i:i + chunk])
    return out


def test_frame_size():
    assert FRAME_BYTES == 640


def test_two_turns_split_by_silence():
    ep = Endpointer()
    segs = feed_all(ep, silence(0.5) + tone(1.0) + silence(0.8) + tone(1.5) + silence(0.8))
    assert len(segs) == 2
    assert 1.0 <= segs[0].duration_s <= 1.5
    assert 1.5 <= segs[1].duration_s <= 2.0


def test_short_pause_does_not_split():
    ep = Endpointer()
    segs = feed_all(ep, tone(1.0) + silence(0.3) + tone(1.0) + silence(0.8))
    assert len(segs) == 1


def test_long_speech_is_cut_at_max_segment():
    ep = Endpointer()
    segs = feed_all(ep, tone(MAX_SEGMENT_S + 3) + silence(0.8))
    assert len(segs) == 2
    assert abs(segs[0].duration_s - MAX_SEGMENT_S) < 0.05


def test_clicks_are_ignored():
    ep = Endpointer()
    assert feed_all(ep, silence(0.5) + tone(0.1) + silence(1.0)) == []


def test_odd_chunk_sizes_and_flush():
    ep = Endpointer()
    segs = feed_all(ep, tone(1.0), chunk=333)
    assert segs == [] and ep.in_speech
    seg = ep.flush()
    assert seg is not None and seg.duration_s > 0.9


def test_noise_floor_adapts_to_steady_hiss():
    ep = Endpointer()
    noise = (np.random.default_rng(0).normal(0, 400, SAMPLE_RATE * 3)).astype("<i2").tobytes()
    feed_all(ep, noise)  # at most one junk segment while the floor settles
    assert feed_all(ep, noise) == []  # after that, hiss is not speech
    segs = feed_all(ep, tone(1.0, amp=8000) + noise)
    assert len(segs) == 1
    assert 0.9 <= segs[0].duration_s <= 1.6


# ---- device selection and the mps -> cpu fallback (fake faster_whisper, no real model) ----------

import logging
import sys
import types

import pytest

from server.stt import Transcriber, default_compute_type


class _Seg:
    def __init__(self, text: str) -> None:
        self.text, self.no_speech_prob, self.avg_logprob = text, 0.0, -0.1


def _fake_whisper(monkeypatch, *, fail_load_on=(), fail_decode_on=(), decode_failures=1):
    opened: list[tuple[str, str]] = []
    left = {"decode": decode_failures}

    class WhisperModel:
        def __init__(self, name, device, compute_type, cpu_threads):
            if device in fail_load_on:
                raise RuntimeError(f"no {device}")
            self.device = device
            opened.append((device, compute_type))

        def transcribe(self, audio, **kw):
            if self.device in fail_decode_on and audio.size > 8000 and left["decode"] > 0:
                left["decode"] -= 1
                raise RuntimeError("metal kernel failed")
            return iter([_Seg(f"hello from {self.device}")]), None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    return opened


PCM = b"\x10\x00" * SAMPLE_RATE  # 1 s


def test_compute_type_defaults_follow_the_device():
    assert default_compute_type("cpu") == "int8"
    assert default_compute_type("mps") == "float16"
    assert Transcriber("m").compute_type == "int8"
    assert Transcriber("m", device="mps").compute_type == "float16"
    assert Transcriber("m", "int8_float16", "mps").compute_type == "int8_float16"
    assert Transcriber("m", device="cuda").device == "cpu"  # not supported here -> cpu


def test_mps_loads_on_mps(monkeypatch):
    opened = _fake_whisper(monkeypatch)
    tr = Transcriber("m", device="mps")
    tr.load()
    assert opened == [("mps", "float16")]
    assert tr.transcribe(PCM) == "hello from mps"
    assert not tr.fell_back


def test_mps_load_failure_falls_back_to_cpu_int8(monkeypatch, caplog):
    opened = _fake_whisper(monkeypatch, fail_load_on=("mps",))
    tr = Transcriber("m", device="mps")
    with caplog.at_level(logging.WARNING, logger="server.stt"):
        tr.load()
    assert opened == [("cpu", "int8")]
    assert (tr.device, tr.compute_type, tr.ready) == ("cpu", "int8", True)
    assert "load failed" in tr.fell_back
    assert any("falling back to cpu int8" in r.message for r in caplog.records)
    assert tr.transcribe(PCM) == "hello from cpu"


def test_mps_decode_failure_retries_the_turn_on_cpu(monkeypatch):
    opened = _fake_whisper(monkeypatch, fail_decode_on=("mps",))
    tr = Transcriber("m", device="mps")
    tr.load()  # warm-up audio is short, so it passes on mps
    assert tr.transcribe(PCM) == "hello from cpu"  # same turn, retried
    assert opened == [("mps", "float16"), ("cpu", "int8")]
    assert "decode failed" in tr.fell_back
    assert tr.transcribe(PCM) == "hello from cpu"  # stays on cpu


def test_cpu_failure_is_not_hidden(monkeypatch):
    _fake_whisper(monkeypatch, fail_load_on=("cpu",))
    with pytest.raises(RuntimeError):
        Transcriber("m").load()
