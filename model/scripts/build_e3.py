"""Assemble train set v3 (E3): E2's seeds and generated rows minus the paraphrase-level source
lines (stt_shards.PARAPHRASE_LINES), the v3 generated rows, and every whisper-noised shard
collected so far (model/dataset/stt_aug/v2_stt.jsonl, from stt_shards.py). Every row is checked against the
benchmark's hashed 6-word runs; the counts go to model/RUNLOG.md.

    .venv/bin/python model/scripts/build_e3.py <v3-download-dir> <out-dir>
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

from build_root import distil_row
from leak_filter import runs, user_text
from stt_shards import PARAPHRASE_LINES

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "model" / "artifacts"
STT_SRC = ART / "model-train-v2-for-stt.jsonl"  # the v2 train text sent for STT noising (gitignored)


def main() -> None:
    v3_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
    block = {l.strip() for l in open(ART / "bench_6gram_sha1.txt") if l.strip() and not l.startswith("#")}
    leaks = lambda text: any(hashlib.sha1(r.encode()).hexdigest() in block for r in runs(text))
    src = [json.loads(l)["input"] for l in open(STT_SRC)]
    paraphrase = {src[i - 1] for i in PARAPHRASE_LINES if i <= len(src)}

    e2 = [json.loads(l) for l in open(ART / "dataset-uploads/v2-train-2/train.jsonl")]
    seeds_gen = e2[: 309 + 2771]                     # E2 = 309 seeds + 2,771 generated + 561 STT
    v3_new = [json.loads(l) for l in open(v3_dir / "train.jsonl")][309:]
    stt = [json.loads(l) for l in open(ROOT / "model/dataset/stt_aug/v2_stt.jsonl")]

    rows, seen, counts = [], set(), {}
    for name, items in (("e2_seeds_and_generated", seeds_gen), ("v3_generated", v3_new),
                        ("stt_shards", [distil_row(r["input"], r["labels"]) for r in stt])):
        c = {"in": len(items), "paraphrase": 0, "leak": 0, "duplicate": 0, "kept": 0}
        for row in items:
            text = user_text(row)
            if text in paraphrase:
                c["paraphrase"] += 1
            elif leaks(text):
                c["leak"] += 1
            elif text in seen:
                c["duplicate"] += 1
            else:
                seen.add(text)
                rows.append({"messages": [m for m in row["messages"] if m["role"] != "system"]})
                c["kept"] += 1
        counts[name] = c
    out.mkdir(parents=True, exist_ok=True)
    for name in ("config.yaml", "job_description.json", "test.jsonl"):
        shutil.copyfile(v3_dir / name, out / name)
    (out / "train.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(json.dumps({"total": len(rows), **counts}, indent=1))


if __name__ == "__main__":
    main()
