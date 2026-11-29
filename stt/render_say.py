"""Render the training corpus with macOS `say` (clean, 16 kHz) into shards for Modal.

Voices: English voices that stock whisper understands (stt/voice_check.py, WER <= 0.15 on clean
audio) plus Anna (German) for a share of German-accented reading. Benchmark voices are never used.
The phone channel is applied later, on the fly, during training (stt/channel.py).

    nice -n 10 stt/.venv/bin/python stt/render_say.py   # -> stt/data/say/shard_XX.npz + manifest.jsonl
"""

from __future__ import annotations

import json
import logging
import random
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_channel as bc  # noqa: E402

log = logging.getLogger("render_say")
STT = Path(__file__).resolve().parent
OUT = STT / "data" / "say"
SHARD = 500

ENGLISH_VOICES = ["Albert", "Eddy (English (UK))", "Flo (English (UK))", "Flo (English (US))",
                  "Grandma (English (UK))", "Grandma (English (US))", "Grandpa (English (UK))",
                  "Grandpa (English (US))", "Junior", "Kathy", "Reed (English (UK))", "Rocko (English (UK))",
                  "Sandy (English (UK))", "Sandy (English (US))", "Shelley (English (UK))",
                  "Shelley (English (US))"]
GERMAN_VOICES = ["Anna"]
GERMAN_SHARE = 0.15


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default=str(STT / "data" / "train_text.jsonl"))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--v2", action="store_true", help="round 2: English voices only, half the lines fast (220-290 wpm)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--prefix", default=None, help="shard name prefix (default: v2_ with --v2, else none)")
    args = ap.parse_args()
    out_dir = Path(args.out)
    if args.prefix is None:
        args.prefix = "v2_" if args.v2 else ""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    assert not set(ENGLISH_VOICES + GERMAN_VOICES) & set(bc.BENCH_VOICES)
    rows = [json.loads(l) for l in Path(args.text).read_text().splitlines()]
    rng = random.Random("snitch-say-render-v1" if not args.v2 else "snitch-say-render-v2")
    jobs = []
    for r in rows:
        if args.v2:
            voice = rng.choice(ENGLISH_VOICES)
            rate = rng.randint(220, 290) if rng.random() < 0.5 else rng.randint(150, 210)
        else:
            voice = rng.choice(GERMAN_VOICES) if rng.random() < GERMAN_SHARE else rng.choice(ENGLISH_VOICES)
            rate = rng.randint(140, 230) if voice not in GERMAN_VOICES else rng.randint(130, 190)
        jobs.append((r, voice, rate))
    OUT_ = out_dir
    OUT_.mkdir(parents=True, exist_ok=True)
    manifest = []

    def one(job):
        r, voice, rate = job
        for attempt in range(3):  # `say` sometimes hangs when other processes use speech too
            try:
                with tempfile.TemporaryDirectory(prefix="snitch-say-") as td:
                    a = bc.synthesize(r["spoken"], voice, rate, Path(td), sr=16000)
                return (a * 32767).clip(-32768, 32767).astype(np.int16)
            except Exception as e:  # noqa: BLE001
                log.warning("say failed for %s (attempt %d): %s", r["id"], attempt + 1, type(e).__name__)
        return None

    for s in range(0, len(jobs), SHARD):
        chunk = jobs[s:s + SHARD]
        shard = f"{args.prefix}shard_{s // SHARD:02d}"
        if (OUT_ / f"{shard}.npz").exists():
            manifest += [json.loads(l) for l in (OUT_ / f"{shard}.jsonl").read_text().splitlines()]
            continue
        with ThreadPoolExecutor(args.threads) as ex:
            audio = list(ex.map(one, chunk))
        kept = [(job, a) for job, a in zip(chunk, audio) if a is not None]
        chunk, audio = [j for j, _ in kept], [a for _, a in kept]
        np.savez_compressed(OUT_ / f"{shard}.npz", **{r["id"]: a for (r, _, _), a in zip(chunk, audio)})
        rows_out = [{"id": r["id"], "shard": shard, "source": "say", "voice": v, "rate_wpm": rate,
                     "cat": r.get("cat", "v2"), "text": r["text"], "spoken": r["spoken"], "dur_s": round(len(a) / 16000, 2)}
                    for (r, v, rate), a in zip(chunk, audio)]
        (OUT_ / f"{shard}.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows_out))
        manifest += rows_out
        log.info("%s done (%d/%d)", shard, s + len(chunk), len(jobs))
    (OUT_ / "manifest.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in manifest))
    log.info("total %.1f h", sum(x["dur_s"] for x in manifest) / 3600)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
