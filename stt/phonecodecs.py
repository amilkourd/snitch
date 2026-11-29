"""Mobile-network speech codecs for the training channel, through ctypes (no subprocesses):
AMR-NB (libopencore-amrnb), GSM-FR 06.10 (libgsm) and Opus (libopus), each at 8 kHz with 20 ms
frames and the codec's own packet-loss concealment for lost frames.

The libraries come from Debian packages in the Modal image (libopencore-amrnb0, libgsm1, libopus0).
On a machine without them, `available()` is empty and channel.py skips this stage.
"""

from __future__ import annotations

import ctypes
import ctypes.util

import numpy as np

FRAME = 160  # 20 ms at 8 kHz
AMR_MODES = [4750, 5150, 5900, 6700, 7400, 7950, 10200, 12200]  # bit/s, mode index 0..7


def _load(names: list[str]):
    for n in names:
        path = ctypes.util.find_library(n) or n
        try:
            return ctypes.CDLL(path)
        except OSError:
            continue
    return None


_amr = _load(["opencore-amrnb", "libopencore-amrnb.so.0"])
_gsm = _load(["gsm", "libgsm.so.1"])
_opus = _load(["opus", "libopus.so.0"])


def available() -> list[str]:
    return [n for n, lib in (("amr", _amr), ("gsm", _gsm), ("opus", _opus)) if lib is not None]


def _frames(x: np.ndarray) -> np.ndarray:
    pcm = np.clip(np.round(x * 32767), -32768, 32767).astype(np.int16)
    n = int(np.ceil(len(pcm) / FRAME)) * FRAME
    return np.pad(pcm, (0, n - len(pcm))).reshape(-1, FRAME)


def _loss_mask(n: int, rng: np.random.Generator, p_loss: float) -> np.ndarray:
    """Bursty (Gilbert-Elliott) frame loss."""
    if p_loss <= 0:
        return np.zeros(n, dtype=bool)
    mean_burst = rng.uniform(1.0, 3.0)
    p_exit = 1.0 / mean_burst
    p_enter = p_loss * p_exit / max(1e-6, 1 - p_loss)
    lost, out = False, np.zeros(n, dtype=bool)
    for i in range(n):
        lost = (rng.random() > p_exit) if lost else (rng.random() < p_enter)
        out[i] = lost
    return out


def amr_nb(x8: np.ndarray, rng: np.random.Generator, p_loss: float = 0.0) -> np.ndarray:
    """AMR-NB at a random mode (4.75-12.2 kbit/s); lost frames decoded with bfi=1 (AMR concealment)."""
    f = _frames(x8)
    mode = int(rng.integers(0, 8))
    _amr.Encoder_Interface_init.restype = ctypes.c_void_p
    _amr.Decoder_Interface_init.restype = ctypes.c_void_p
    enc = ctypes.c_void_p(_amr.Encoder_Interface_init(0))
    dec = ctypes.c_void_p(_amr.Decoder_Interface_init())
    buf = (ctypes.c_ubyte * 64)()
    out = np.zeros_like(f)
    lost = _loss_mask(len(f), rng, p_loss)
    try:
        for i, frame in enumerate(f):
            fr = np.ascontiguousarray(frame)
            _amr.Encoder_Interface_Encode(enc, mode, fr.ctypes.data_as(ctypes.POINTER(ctypes.c_short)), buf, 0)
            o = np.zeros(FRAME, dtype=np.int16)
            _amr.Decoder_Interface_Decode(dec, buf, o.ctypes.data_as(ctypes.POINTER(ctypes.c_short)), int(lost[i]))
            out[i] = o
    finally:
        _amr.Encoder_Interface_exit(enc)
        _amr.Decoder_Interface_exit(dec)
    return out.reshape(-1)[: len(x8)].astype(np.float64) / 32768.0


def gsm_fr(x8: np.ndarray, rng: np.random.Generator, p_loss: float = 0.0) -> np.ndarray:
    """GSM 06.10 full rate (13 kbit/s); a lost frame repeats the previous decoded frame, faded."""
    f = _frames(x8)
    _gsm.gsm_create.restype = ctypes.c_void_p
    enc = ctypes.c_void_p(_gsm.gsm_create())
    dec = ctypes.c_void_p(_gsm.gsm_create())
    buf = (ctypes.c_ubyte * 33)()
    out = np.zeros_like(f)
    lost = _loss_mask(len(f), rng, p_loss)
    prev = np.zeros(FRAME, dtype=np.int16)
    try:
        for i, frame in enumerate(f):
            fr = np.ascontiguousarray(frame)
            _gsm.gsm_encode(enc, fr.ctypes.data_as(ctypes.POINTER(ctypes.c_short)), buf)
            o = np.zeros(FRAME, dtype=np.int16)
            _gsm.gsm_decode(dec, buf, o.ctypes.data_as(ctypes.POINTER(ctypes.c_short)))
            if lost[i]:
                o = (prev * 0.6).astype(np.int16)
            out[i] = o
            prev = o
    finally:
        _gsm.gsm_destroy(enc)
        _gsm.gsm_destroy(dec)
    return out.reshape(-1)[: len(x8)].astype(np.float64) / 32768.0


OPUS_APPLICATION_VOIP = 2048
OPUS_SET_BITRATE_REQUEST = 4002


def opus(x8: np.ndarray, rng: np.random.Generator, p_loss: float = 0.0) -> np.ndarray:
    """Opus at 8 kHz, 6-12 kbit/s, VoIP mode; lost packets decoded as NULL (Opus PLC)."""
    f = _frames(x8)
    err = ctypes.c_int()
    _opus.opus_encoder_create.restype = ctypes.c_void_p
    _opus.opus_decoder_create.restype = ctypes.c_void_p
    enc = ctypes.c_void_p(_opus.opus_encoder_create(8000, 1, OPUS_APPLICATION_VOIP, ctypes.byref(err)))
    dec = ctypes.c_void_p(_opus.opus_decoder_create(8000, 1, ctypes.byref(err)))
    _opus.opus_encoder_ctl(enc, OPUS_SET_BITRATE_REQUEST, ctypes.c_int(int(rng.integers(6000, 12001))))
    buf = (ctypes.c_ubyte * 400)()
    out = np.zeros_like(f)
    lost = _loss_mask(len(f), rng, p_loss)
    try:
        for i, frame in enumerate(f):
            fr = np.ascontiguousarray(frame)
            n = _opus.opus_encode(enc, fr.ctypes.data_as(ctypes.POINTER(ctypes.c_short)), FRAME, buf, 400)
            o = np.zeros(FRAME, dtype=np.int16)
            ptr = None if lost[i] or n < 0 else buf
            _opus.opus_decode(dec, ptr, 0 if ptr is None else n, o.ctypes.data_as(ctypes.POINTER(ctypes.c_short)),
                              FRAME, 0)
            out[i] = o
    finally:
        _opus.opus_encoder_destroy(enc)
        _opus.opus_decoder_destroy(dec)
    return out.reshape(-1)[: len(x8)].astype(np.float64) / 32768.0


def mobile_codec(x8: np.ndarray, rng: np.random.Generator) -> tuple[np.ndarray, str]:
    """One random mobile codec with 0-5 % bursty frame loss; returns (audio, name)."""
    have = available()
    if not have:
        return x8, "none"
    weights = {"amr": 0.5, "gsm": 0.2, "opus": 0.3}
    names = [n for n in weights if n in have]
    p = np.array([weights[n] for n in names])
    name = str(rng.choice(names, p=p / p.sum()))
    p_loss = float(rng.uniform(0.0, 0.05)) if rng.random() < 0.5 else 0.0
    peak = np.abs(x8).max()
    x = x8 / peak * 0.9 if peak > 0.9 else x8
    y = {"amr": amr_nb, "gsm": gsm_fr, "opus": opus}[name](x, rng, p_loss)
    return y, name
