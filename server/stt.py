"""Streaming STT for the caller's audio: 16 kHz 16-bit PCM frames -> caller turns.

Energy-based endpointing cuts the stream into turns (about 600 ms of silence ends a turn, 8 s
max per segment), and faster-whisper transcribes each turn in a worker thread.

Audio lives only in memory (numpy buffers that are dropped after transcription). Nothing here
writes audio or text to disk, and transcripts are never logged at INFO.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_MS = 20
FRAME_BYTES = SAMPLE_RATE * 2 * FRAME_MS // 1000  # 640
END_SILENCE_MS = 600
MAX_SEGMENT_S = 8.0
PRE_ROLL_MS = 200
MIN_SPEECH_MS = 250
MIN_RMS = 250.0  # absolute floor for "speech" (int16 RMS)
NOISE_FACTOR = 3.0  # speech when RMS > NOISE_FACTOR * noise floor
NOISE_WINDOW_S = 2.0  # noise floor = 10th percentile of frame RMS over this window
NOISE_PERCENTILE = 10

_END_FRAMES = END_SILENCE_MS // FRAME_MS
_MAX_FRAMES = int(MAX_SEGMENT_S * 1000 / FRAME_MS)
_PRE_FRAMES = PRE_ROLL_MS // FRAME_MS
_MIN_SPEECH_FRAMES = MIN_SPEECH_MS // FRAME_MS
_NOISE_FRAMES = int(NOISE_WINDOW_S * 1000 / FRAME_MS)


@dataclass
class Segment:
    pcm: bytes  # 16-bit little-endian mono
    speech_frames: int
    ended_at: float  # time.monotonic() when the endpointer closed the segment

    @property
    def duration_s(self) -> float:
        return len(self.pcm) / (SAMPLE_RATE * 2)


def frame_rms(frame: bytes) -> float:
    samples = np.frombuffer(frame, dtype="<i2").astype(np.float32)
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples * samples)))


class Endpointer:
    """Turns a stream of PCM bytes into speech segments. Not thread-safe; one per call."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._pre: deque[bytes] = deque(maxlen=_PRE_FRAMES)
        self._seg: list[bytes] = []
        self._speech = 0
        self._silence = 0
        # Rolling frame energies; starts at a quiet prior so the first words are caught, then
        # follows the line's steady background (hiss is not speech).
        self._energy: deque[float] = deque([MIN_RMS / NOISE_FACTOR] * _NOISE_FRAMES, maxlen=_NOISE_FRAMES)
        self._noise = MIN_RMS / NOISE_FACTOR

    @property
    def in_speech(self) -> bool:
        return bool(self._seg)

    def _is_speech(self, rms: float) -> bool:
        return rms > max(MIN_RMS, self._noise * NOISE_FACTOR)

    def feed(self, data: bytes) -> list[Segment]:
        """Add raw PCM (any length). Returns the segments that closed."""
        self._buf.extend(data)
        out: list[Segment] = []
        while len(self._buf) >= FRAME_BYTES:
            frame = bytes(self._buf[:FRAME_BYTES])
            del self._buf[:FRAME_BYTES]
            seg = self._frame(frame)
            if seg is not None:
                out.append(seg)
        return out

    def _frame(self, frame: bytes) -> Segment | None:
        rms = frame_rms(frame)
        self._energy.append(rms)
        self._noise = float(np.percentile(np.fromiter(self._energy, dtype=np.float32), NOISE_PERCENTILE))
        speech = self._is_speech(rms)
        if not self._seg:
            if speech:
                self._seg = list(self._pre) + [frame]
                self._pre.clear()
                self._speech, self._silence = 1, 0
            else:
                self._pre.append(frame)
            return None

        self._seg.append(frame)
        if speech:
            self._speech += 1
            self._silence = 0
        else:
            self._silence += 1
        if self._silence >= _END_FRAMES or len(self._seg) >= _MAX_FRAMES:
            return self._close()
        return None

    def _close(self) -> Segment | None:
        frames, speech = self._seg, self._speech
        self._seg, self._speech, self._silence = [], 0, 0
        if speech < _MIN_SPEECH_FRAMES:
            return None
        # Drop the trailing silence; whisper doesn't need it.
        keep = len(frames) - max(0, self._silence_tail(frames))
        return Segment(b"".join(frames[:keep]), speech, time.monotonic())

    def _silence_tail(self, frames: list[bytes]) -> int:
        tail = 0
        for f in reversed(frames):
            if self._is_speech(frame_rms(f)):
                break
            tail += 1
        return max(0, tail - 5)  # keep ~100 ms of tail

    def flush(self) -> Segment | None:
        """Close the open segment at end of stream."""
        if not self._seg:
            return None
        return self._close()


# ---- whisper ----------------------------------------------------------------------------------

# Whisper's classic outputs on noise/silence. Dropped when they are the whole turn.
_HALLUCINATIONS = {
    "", "you", "thank you", "thank you.", "thanks for watching!", "thanks for watching.",
    "bye.", "bye", ".", "...", "okay.", "so",
}


DEVICES = ("cpu", "mps")
FALLBACK_DEVICE, FALLBACK_COMPUTE = "cpu", "int8"
CPU_THREADS = 4  # the laptop also runs the tagger and the web app


def default_compute_type(device: str) -> str:
    """int8 on the CPU, float16 on the Mac GPU (CTranslate2's fast path on Metal)."""
    return "float16" if device == "mps" else "int8"


class Transcriber:
    """faster-whisper wrapper. Loads the model once; transcribe() is called from one worker
    thread at a time (it holds a lock).

    device="mps" runs CTranslate2 on the Mac GPU, which CTranslate2 marks experimental. If the
    model fails to load, warm up or decode there, the transcriber logs a warning and switches
    to cpu int8 for the rest of the process (the failed turn is retried on the CPU), so a call
    never dies over the GPU."""

    def __init__(self, model_name: str = "base.en", compute_type: str = "", device: str = "cpu") -> None:
        device = (device or "cpu").lower()
        if device not in DEVICES:
            log.warning("WHISPER_DEVICE=%s is not one of %s; using cpu", device, "|".join(DEVICES))
            device = "cpu"
        self._model_name = model_name
        self.device = device
        self.compute_type = compute_type or default_compute_type(device)
        self._model: Any = None
        self._lock = threading.Lock()
        self.ready = False
        self.fell_back = ""  # why the GPU was given up, "" if it wasn't

    def load(self) -> None:
        with self._lock:
            if self._model is None:
                self._load_locked()

    def _load_locked(self) -> None:
        start = time.perf_counter()
        try:
            self._open(self.device, self.compute_type)
        except Exception as exc:
            if self.device == FALLBACK_DEVICE and self.compute_type == FALLBACK_COMPUTE:
                raise
            self._fall_back_locked(f"load failed: {type(exc).__name__}: {exc}")
        self.ready = True
        log.info("whisper %s on %s (%s) ready in %.1fs", self._model_name, self.device,
                 self.compute_type, time.perf_counter() - start)

    def _open(self, device: str, compute_type: str) -> None:
        from faster_whisper import WhisperModel  # heavy import, keep it lazy

        self._model = WhisperModel(self._model_name, device=device, compute_type=compute_type,
                                   cpu_threads=CPU_THREADS)
        # Warm-up so the first real turn isn't slow (and a broken GPU path fails here).
        self._run(np.zeros(SAMPLE_RATE // 2, dtype=np.float32))

    def _fall_back_locked(self, why: str) -> None:
        log.warning("whisper on %s (%s) %s; falling back to %s %s", self.device, self.compute_type,
                    why, FALLBACK_DEVICE, FALLBACK_COMPUTE)
        self.fell_back = f"{self.device} {self.compute_type}: {why}"
        self._model = None
        self.device, self.compute_type = FALLBACK_DEVICE, FALLBACK_COMPUTE
        self._open(self.device, self.compute_type)

    def _run(self, audio: np.ndarray) -> str:
        segments, _info = self._model.transcribe(
            audio,
            language="en",
            beam_size=1,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=False,
        )
        parts = []
        for seg in segments:
            if seg.no_speech_prob > 0.6 and seg.avg_logprob < -1.0:
                continue
            parts.append(seg.text.strip())
        return " ".join(p for p in parts if p).strip()

    def transcribe(self, pcm: bytes) -> str:
        """PCM16 mono 16 kHz -> text ("" for noise). Runs in the caller's thread."""
        if self._model is None:
            self.load()
        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        with self._lock:
            try:
                text = self._run(audio)
            except Exception as exc:
                if self.device == FALLBACK_DEVICE:
                    raise
                self._fall_back_locked(f"decode failed: {type(exc).__name__}: {exc}")
                text = self._run(audio)
        if text.lower().strip() in _HALLUCINATIONS:
            return ""
        return text
