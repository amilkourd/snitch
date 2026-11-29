"""Dev set for finding confusions (never a held-out claim): stt/data/dev_text.jsonl spoken by
macOS `say` (normal and fast rates) and by the 4 ElevenLabs dev voices, then sent through the
round-2 phone channel on Modal (codecs need the Linux libraries).

    stt/.venv/bin/python stt/make_dev.py say        # -> stt/data/dev/clean_say.{npz,jsonl}
    stt/.venv/bin/python stt/make_dev.py eleven     # -> stt/data/dev/clean_eleven.{npz,jsonl}
    (Modal) train_modal.py::dev_phone               # -> /vol/dev/dev_phone.{npz,jsonl}
"""

from __future__ import annotations

import json
import random
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_channel as bc  # noqa: E402
from render_say import ENGLISH_VOICES  # noqa: E402

STT = Path(__file__).resolve().parent
DEV = STT / "data" / "dev"


def save(name: str, meta: list[dict], arrays: dict[str, np.ndarray]) -> None:
    DEV.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(DEV / f"{name}.npz", **{k: (v * 32767).clip(-32768, 32767).astype(np.int16) for k, v in arrays.items()})
    (DEV / f"{name}.jsonl").write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in meta))
    print(f"{name}: {len(meta)} items, {sum(len(a) for a in arrays.values()) / 16000:.0f} s")


def say() -> None:
    rows = [json.loads(l) for l in (STT / "data" / "dev_text.jsonl").read_text().splitlines() if l.strip()]
    rng = random.Random("snitch-dev-say")
    jobs = []
    for r in rows:
        jobs.append((r, rng.choice(ENGLISH_VOICES), rng.randint(160, 200), "normal"))
        jobs.append((r, rng.choice(ENGLISH_VOICES), rng.randint(240, 290), "fast"))

    def one(job):
        r, v, rate, _ = job
        with tempfile.TemporaryDirectory() as td:
            return bc.synthesize(r["spoken"], v, rate, Path(td), sr=16000)

    with ThreadPoolExecutor(4) as ex:
        audio = list(ex.map(one, jobs))
    meta, arrays = [], {}
    for i, ((r, v, rate, speed), a) in enumerate(zip(jobs, audio)):
        iid = f"ds{i:04d}"
        arrays[iid] = a
        meta.append({"id": iid, "ref": r["text"], "line": r["id"], "voice": v, "rate_wpm": rate, "speed": speed,
                     "source": "say"})
    save("clean_say", meta, arrays)


def eleven() -> None:
    el = STT / "data" / "eleven"
    ok = {}
    for line in (el / "split_log.jsonl").read_text().splitlines():
        j = json.loads(line)
        ok[j["key"]] = j["ok"]
    rows = [json.loads(l) for l in (el / "segments.jsonl").read_text().splitlines() if l.strip()]
    rows = [r for r in rows if r["split"] == "dev" and ok.get(r["key"])]
    meta, arrays, seen = [], {}, set()
    for r in rows:
        iid = f"de_{r['key']}_{r['idx']}"
        if iid in seen:
            continue
        seen.add(iid)
        with np.load(el / "seg" / f"{r['key']}.npz") as z:
            arrays[iid] = z[str(r["idx"])].astype(np.float64) / 32768
        meta.append({"id": iid, "ref": r["text"], "line": r["line_id"], "voice": r["voice"], "source": "eleven"})
    save("clean_eleven", meta, arrays)


if __name__ == "__main__":
    {"say": say, "eleven": eleven}[sys.argv[1]]()
