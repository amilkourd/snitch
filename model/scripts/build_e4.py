"""Assemble train set E4: E3 plus the hard-negative rows (settings_v4) and the whisper rows of
every shard collected so far (stt_shards.py). Every row is checked against the benchmark's hashed
6-word runs again (the blocklist grows), and exact duplicates are dropped.

    .venv/bin/python model/scripts/build_e4.py <v4-download-dir> <out-dir>
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

from build_root import distil_row
from leak_filter import runs, user_text

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "model" / "artifacts"


def main() -> None:
    v4_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
    block = {l.strip() for l in open(ART / "bench_6gram_sha1.txt") if l.strip() and not l.startswith("#")}
    leaks = lambda text: any(hashlib.sha1(r.encode()).hexdigest() in block for r in runs(text))
    e3 = [json.loads(l) for l in open(ART / "dataset-uploads/v3-train-1-fixed/train.jsonl")]
    v4_new = [json.loads(l) for l in open(v4_dir / "train.jsonl")][309:]
    stt = [distil_row(r["input"], r["labels"]) for r in map(json.loads, open(ROOT / "model/dataset/stt_aug/v2_stt.jsonl"))]

    rows, seen, counts = [], set(), {}
    for name, items in (("e3", e3), ("v4_hard_negatives", v4_new), ("stt_shards_all", stt)):
        c = {"in": len(items), "leak": 0, "duplicate": 0, "kept": 0}
        for row in items:
            text = user_text(row)
            if leaks(text):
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
        shutil.copyfile(v4_dir / name, out / name)
    (out / "train.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(json.dumps({"total": len(rows), **counts}, indent=1))


if __name__ == "__main__":
    main()
