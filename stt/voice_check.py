"""Screen macOS `say` voices for training: render a few corpus lines per voice (clean, 16 kHz),
transcribe with stock base.en, and print the WER per voice. Benchmark voices are excluded.

    stt/.venv/bin/python stt/voice_check.py > stt/data/voice_check.tsv
"""

from __future__ import annotations

import json
import logging
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_channel as bc  # noqa: E402
from eval_wer import edits, normalize  # noqa: E402

STT = Path(__file__).resolve().parent
NOVELTY = {"Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Good News", "Jester", "Organ",
           "Superstar", "Trinoids", "Whisper", "Wobble", "Zarvox"}
SKIP_LOCALES = ("ja_", "ko_", "zh_", "th_", "ar_", "he_", "hi_", "bn_", "kn_", "ta_", "te_", "vi_")


def candidates() -> list[tuple[str, str]]:
    import re
    import subprocess
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=True).stdout
    seen, res = set(), []
    for line in out.splitlines():
        m = re.match(r"^(.*?)\s+([a-z]{2,3}_[A-Za-z0-9]+)\s+#", line)
        if not m:
            continue
        name, loc = m.group(1), m.group(2)
        if name in seen or name in NOVELTY or name in bc.BENCH_VOICES or loc.startswith(SKIP_LOCALES):
            continue
        seen.add(name)
        res.append((name, loc))
    return res


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    from faster_whisper import WhisperModel
    model = WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=4)
    rows = [json.loads(l) for l in (STT / "data" / "train_text.jsonl").read_text().splitlines()]
    lines = [r for r in rows if r["cat"] in ("scam_police", "lookalike", "smalltalk", "scam_bank")][:6]
    voices = candidates()

    def render(v: str) -> list[np.ndarray]:
        with tempfile.TemporaryDirectory() as td:
            return [bc.synthesize(r["spoken"], v, 175, Path(td), sr=16000).astype(np.float32) for r in lines]

    with ThreadPoolExecutor(4) as ex:
        audio = dict(zip([v for v, _ in voices], ex.map(lambda vl: render(vl[0]), voices)))
    print("voice\tlocale\twer")
    for v, loc in voices:
        e = n = 0
        for r, a in zip(lines, audio[v]):
            segs, _ = model.transcribe(a, language="en", beam_size=5, without_timestamps=True,
                                       condition_on_previous_text=False)
            hyp = " ".join(s.text for s in segs)
            ref = normalize(r["text"]).split()
            e += edits(ref, normalize(hyp).split())
            n += len(ref)
        print(f"{v}\t{loc}\t{e / n:.3f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
