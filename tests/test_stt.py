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
