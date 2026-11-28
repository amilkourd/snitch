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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", required=True)
    ap.add_argument("--take", type=int, required=True)
    ap.add_argument("--audio", required=True)
    args = ap.parse_args()
    plan = {b["batch"]: b for b in json.loads((EL / "plan.json").read_text())}
    b = plan[args.batch]
    audio = load(Path(args.audio))
    segs = split(audio, len(b["ids"]))
    key = f"{args.batch}_{args.take}"
    log = EL / "split_log.jsonl"
    if segs is None:
        with log.open("a") as f:
            f.write(json.dumps({"key": key, "ok": False, "dur_s": round(len(audio) / SR, 1)}) + "\n")
        print(f"{key}: DROPPED (could not align {len(b['ids'])} lines)")
        return 1
    (EL / "seg").mkdir(parents=True, exist_ok=True)
    np.savez_compressed(EL / "seg" / f"{key}.npz",
                        **{f"{i}": (s * 32767).clip(-32768, 32767).astype(np.int16) for i, s in enumerate(segs)})
    man = EL / "segments.jsonl"
    with man.open("a") as f:
        for i, (lid, sp, tx, s) in enumerate(zip(b["ids"], b["spoken"], b["text"], segs)):
            f.write(json.dumps({"key": key, "idx": i, "line_id": lid, "split": b["split"], "voice": b["voice"],
                                "group": b["group"], "spoken": sp, "text": tx,
                                "dur_s": round(len(s) / SR, 2)}, ensure_ascii=False) + "\n")
    with log.open("a") as f:
        f.write(json.dumps({"key": key, "ok": True, "dur_s": round(len(audio) / SR, 1), "n": len(segs)}) + "\n")
    print(f"{key}: {len(segs)} segments, {len(audio) / SR:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
