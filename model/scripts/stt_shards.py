"""Collect the benchmark agent's whisper-noised train rows (data/stt_train/v2_part*.jsonl on branch
benchmark, read with git show: never touch its worktree) into
model/dataset/stt_aug/v2_stt.jsonl, keeping rows that are not dropped, have content WER <= 0.4,
do not come from the source lines the coordinator listed as paraphrase-level overlap (plus 381 and
802, which the benchmark agent removed), and pass the leak guard.

    .venv/bin/python model/scripts/stt_shards.py
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

from leak_filter import runs

ROOT = Path(__file__).resolve().parents[2]
BRANCH = "benchmark"
PARAPHRASE_LINES = {44, 448, 664, 894, 1086, 1332, 1524, 1603, 1607, 1622, 1883, 1978, 1998, 2036,
                    2115, 2276, 2279, 2307, 2459, 2852, 2896, 2990, 381, 802}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def main() -> None:
    block = {l.strip() for l in open(ROOT / "model/artifacts/bench_6gram_sha1.txt") if l.strip() and not l.startswith("#")}
    shards = sorted(p for p in git("ls-tree", "--name-only", BRANCH, "data/stt_train/").split()
                    if Path(p).name.startswith("v2_part"))
    kept, counts = [], {"dropped": 0, "wer": 0, "paraphrase": 0, "leak": 0}
    for shard in shards:
        for line in git("show", f"{BRANCH}:{shard}").splitlines():
            r = json.loads(line)
            if r.get("dropped"):
                counts["dropped"] += 1
            elif r["stt"].get("wer_content", r["stt"]["wer"]) > 0.4:
                counts["wer"] += 1
            elif r.get("source_line") in PARAPHRASE_LINES:
                counts["paraphrase"] += 1
            elif any(hashlib.sha1(x.encode()).hexdigest() in block for x in runs(r["input"])):
                counts["leak"] += 1
            else:
                kept.append(r)
    out = ROOT / "model/dataset/stt_aug/v2_stt.jsonl"
    out.write_text("".join(json.dumps(r) + "\n" for r in kept))
    print(f"{len(shards)} shards at {git('rev-parse', '--short', BRANCH).strip()}: kept {len(kept)}; skipped {counts}")


if __name__ == "__main__":
    main()
