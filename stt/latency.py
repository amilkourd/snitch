"""Per-turn STT latency on this laptop, live-path decoding, CPU (4 threads) and MPS if available.

    stt/.venv/bin/python stt/latency.py base.en stt/models/ft-base-v3 stt/models/ft-small-v2

End-to-end turn latency in the live path = endpointing silence (server/stt.py END_SILENCE_MS,
600 ms) + this transcription time.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

import numpy as np

STT = Path(__file__).resolve().parent
END_SILENCE_S = 0.6


def bench_audio(n: int = 80) -> list[np.ndarray]:
    meta = [json.loads(l) for l in (STT / "data" / "eval" / "bench_turns.jsonl").read_text().splitlines()][:n]
    with np.load(STT / "data" / "eval" / "bench_turns.npz") as z:
        return [z[m["id"]].astype(np.float32) / 32768 for m in meta]


def measure(model_ref: str, device: str, compute_type: str, audio: list[np.ndarray]) -> dict | None:
    from faster_whisper import WhisperModel
    try:
        m = WhisperModel(model_ref, device=device, compute_type=compute_type, cpu_threads=4)
        kw = dict(language="en", beam_size=1, best_of=1, temperature=0.0, condition_on_previous_text=False,
                  without_timestamps=True, vad_filter=False)
        list(m.transcribe(audio[0], **kw)[0])  # warm-up
        times = []
        for a in audio:
            t0 = time.perf_counter()
            list(m.transcribe(a, **kw)[0])
            times.append(time.perf_counter() - t0)
    except Exception as e:  # noqa: BLE001
        print(f"{model_ref} {device}/{compute_type}: unavailable ({type(e).__name__}: {e})"[:200])
        return None
    t = np.array(times)
    return {"model": model_ref, "device": device, "compute_type": compute_type,
            "p50_s": round(float(np.percentile(t, 50)), 3), "p95_s": round(float(np.percentile(t, 95)), 3),
            "e2e_p95_s": round(float(np.percentile(t, 95)) + END_SILENCE_S, 3)}


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    audio = bench_audio()
    print(f"{len(audio)} benchmark turns, mean {np.mean([len(a) for a in audio]) / 16000:.1f} s")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    combos = (("mps", "float16"),) if "--mps-only" in sys.argv else (("cpu", "int8"), ("mps", "float16"))
    out_name = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--out=")), "latency.json")
    rows = []
    for ref in args:
        for device, ct in combos:
            r = measure(ref, device, ct, audio)
            if r:
                rows.append(r)
                print(json.dumps(r))
    (STT / "results" / out_name).write_text(json.dumps(rows, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
