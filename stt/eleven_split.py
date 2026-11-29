"""Cut an ElevenLabs batch clip back into its caller lines.

Each request joined N lines with <break time="1.2s" />, so the clip should have N-1 long
silences. We take the N-1 longest silent gaps as the cuts and keep the clip only when those
gaps are clearly longer than any pause inside a line; otherwise the whole take is dropped
(never regenerated: that would be billed again).

    stt/.venv/bin/python stt/eleven_split.py --batch tr000 --take 0 --audio stt/data/eleven/raw/tr000_0.mp3

Segments go to stt/data/eleven/seg/<batch>_<take>.npz (int16, 16 kHz) with a manifest line in
stt/data/eleven/segments.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

STT = Path(__file__).resolve().parent
EL = STT / "data" / "eleven"
SR = 16000
FRAME = 160  # 10 ms
MIN_CUT_S = 0.70  # every cut gap must be at least this long
PAD_S = 0.15


def load(path: Path) -> np.ndarray:
    from faster_whisper.audio import decode_audio
    return decode_audio(str(path), sampling_rate=SR)


def gaps(audio: np.ndarray) -> list[tuple[int, int]]:
    """Silent runs (start_frame, end_frame), relative to the clip's loud level."""
    n = len(audio) // FRAME
    rms = np.sqrt(np.mean(audio[: n * FRAME].reshape(n, FRAME) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    loud = np.percentile(db, 90)
    silent = db < loud - 35
    runs, start = [], None
    for i, s in enumerate(silent):
        if s and start is None:
            start = i
        elif not s and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, n))
    # drop leading/trailing silence
    return [(a, b) for a, b in runs if a > 0 and b < n]


def split(audio: np.ndarray, n_lines: int) -> list[np.ndarray] | None:
    g = gaps(audio)
    if len(g) < n_lines - 1:
        return None
    g_sorted = sorted(g, key=lambda ab: ab[1] - ab[0], reverse=True)
    cuts = g_sorted[: n_lines - 1]
    shortest_cut = min((b - a) for a, b in cuts) * FRAME / SR if cuts else 9.9
    next_longest = (g_sorted[n_lines - 1][1] - g_sorted[n_lines - 1][0]) * FRAME / SR if len(g_sorted) >= n_lines else 0.0
    if shortest_cut < MIN_CUT_S or next_longest > 0.8 * shortest_cut:
        return None
    cuts = sorted(cuts)
    bounds = [0] + [((a + b) // 2) * FRAME for a, b in cuts] + [len(audio)]
    pad = int(PAD_S * SR)
    segs = []
    for i in range(n_lines):
        seg = audio[bounds[i]:bounds[i + 1]]
        # trim silence, keep a small pad
        n = len(seg) // FRAME
        if n == 0:
            return None
        rms = np.sqrt(np.mean(seg[: n * FRAME].reshape(n, FRAME) ** 2, axis=1) + 1e-12)
        db = 20 * np.log10(rms)
        voiced = np.where(db > db.max() - 35)[0]
        s, e = voiced[0] * FRAME, (voiced[-1] + 1) * FRAME
        segs.append(seg[max(0, s - pad):min(len(seg), e + pad)])
    return segs


def _trim(seg: np.ndarray) -> np.ndarray | None:
    n = len(seg) // FRAME
    if n == 0:
        return None
    rms = np.sqrt(np.mean(seg[: n * FRAME].reshape(n, FRAME) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    voiced = np.where(db > db.max() - 35)[0]
    pad = int(PAD_S * SR)
    s, e = voiced[0] * FRAME, (voiced[-1] + 1) * FRAME
    return seg[max(0, s - pad):min(len(seg), e + pad)]


NUMBER_WORDS = {"zero", "oh", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
                "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
                "hundred", "thousand", "million", "double", "and", "euros", "euro", "a"}


def _cut_in(audio: np.ndarray, lo_s: float, hi_s: float, db: np.ndarray, thr: float) -> int:
    """Sample index of the middle of the longest silent run in [lo_s, hi_s] (else its quietest frame)."""
    lo, hi = max(0, int(lo_s * SR / FRAME)), min(len(db), int(hi_s * SR / FRAME))
    if hi - lo < 2:
        return int(((lo_s + hi_s) / 2) * SR)
    w = db[lo:hi] < thr
    best, best_len, run = None, 0, None
    for i, sil in enumerate(list(w) + [False]):
        if sil and run is None:
            run = i
        elif not sil and run is not None:
            if i - run > best_len:
                best, best_len = (run + i) // 2, i - run
            run = None
    if best is None:
        best = int(np.argmin(db[lo:hi]))
    return (lo + best) * FRAME


def split_by_alignment(audio: np.ndarray, spoken: list[str]) -> list[np.ndarray | None] | None:
    """Fallback: whisper word timestamps aligned to the known lines on their non-number words.

    Each line whose words align (>= 60 % of its non-number words, in order) is cut on its own,
    at the longest silence between it and its neighbours; other lines come back as None."""
    import difflib
    import logging
    import re

    from faster_whisper import WhisperModel

    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    model = WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=2)
    segs, _ = model.transcribe(audio, language="en", beam_size=1, word_timestamps=True,
                               condition_on_previous_text=False, vad_filter=False)
    words = [(w.word, w.start, w.end) for s in segs for w in s.words]

    def toks(s: str) -> list[str]:
        return [t for t in re.findall(r"[a-z']+", s.lower()) if t not in NUMBER_WORDS]

    hyp, hyp_t = [], []
    for w, s0, e0 in words:
        for t in toks(w):
            hyp.append(t)
            hyp_t.append((s0, e0))
    ref, ref_line = [], []
    for i, line in enumerate(spoken):
        for t in toks(line):
            ref.append(t)
            ref_line.append(i)
    sm = difflib.SequenceMatcher(a=ref, b=hyp, autojunk=False)
    match = {}
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            match[blk.a + k] = blk.b + k
    n = len(spoken)
    span: list[tuple[float, float] | None] = [None] * n
    good = [False] * n
    for i in range(n):
        js = [j for j, li in enumerate(ref_line) if li == i]
        idx = [match[j] for j in js if j in match]
        if idx:
            span[i] = (hyp_t[min(idx)][0], hyp_t[max(idx)][1])
        good[i] = bool(js) and len(idx) / len(js) >= 0.6
    # spans must be in order; drop lines that overlap the previous kept span
    last_end = -1.0
    for i in range(n):
        if span[i] is None:
            continue
        if span[i][0] < last_end - 0.05:
            span[i], good[i] = None, False
            continue
        last_end = span[i][1]
    m = len(audio) // FRAME
    db = 20 * np.log10(np.sqrt(np.mean(audio[: m * FRAME].reshape(m, FRAME) ** 2, axis=1) + 1e-12))
    thr = np.percentile(db, 90) - 30
    dur = len(audio) / SR
    out: list[np.ndarray | None] = []
    for i in range(n):
        if not good[i] or span[i] is None:
            out.append(None)
            continue
        prev_end = next((span[k][1] for k in range(i - 1, -1, -1) if span[k]), max(0.0, span[i][0] - 4.0))
        next_start = next((span[k][0] for k in range(i + 1, n) if span[k]), min(dur, span[i][1] + 4.0))
        a = _cut_in(audio, prev_end, span[i][0], db, thr) if i > 0 else 0
        b = _cut_in(audio, span[i][1], next_start, db, thr) if i < n - 1 else len(audio)
        out.append(_trim(audio[a:b]) if b - a > SR // 4 else None)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", required=True)
    ap.add_argument("--take", type=int, required=True)
    ap.add_argument("--audio", required=True)
    args = ap.parse_args()
    plan = {b["batch"]: b for b in json.loads((EL / "plan.json").read_text())}
    b = plan[args.batch]
    audio = load(Path(args.audio))
    method = "silence"
    segs: list[np.ndarray | None] | None = split(audio, len(b["ids"]))
    if segs is None:
        method = "align"
        segs = split_by_alignment(audio, b["spoken"])
    key = f"{args.batch}_{args.take}"
    log = EL / "split_log.jsonl"
    if segs is None or sum(s is not None for s in segs) < len(b["ids"]) // 2:
        with log.open("a") as f:
            f.write(json.dumps({"key": key, "ok": False, "dur_s": round(len(audio) / SR, 1)}) + "\n")
        print(f"{key}: DROPPED (could not align {len(b['ids'])} lines)")
        return 1
    (EL / "seg").mkdir(parents=True, exist_ok=True)
    keep = [(i, s) for i, s in enumerate(segs) if s is not None]
    np.savez_compressed(EL / "seg" / f"{key}.npz",
                        **{f"{i}": (s * 32767).clip(-32768, 32767).astype(np.int16) for i, s in keep})
    man = EL / "segments.jsonl"
    with man.open("a") as f:
        for i, s in keep:
            f.write(json.dumps({"key": key, "idx": i, "line_id": b["ids"][i], "split": b["split"], "voice": b["voice"],
                                "group": b["group"], "spoken": b["spoken"][i], "text": b["text"][i],
                                "dur_s": round(len(s) / SR, 2), "method": method}, ensure_ascii=False) + "\n")
    with log.open("a") as f:
        f.write(json.dumps({"key": key, "ok": True, "dur_s": round(len(audio) / SR, 1), "n": len(keep),
                            "method": method}) + "\n")
    print(f"{key}: {len(keep)}/{len(b['ids'])} segments ({method}), {len(audio) / SR:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
