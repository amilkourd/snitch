"""Local fix (distil-cli make-rows Step 6): rewrite every answer with the 10 keys in the
contract's order. Values are kept; only the order changes.

    .venv/bin/python model/scripts/fix_key_order.py <in-dir> <out-dir>
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from seeds import LABELS


def main() -> None:
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("config.yaml", "job_description.json", "test.jsonl"):
        shutil.copyfile(src / name, dst / name)
    fixed, rows = 0, []
    for line in (src / "train.jsonl").read_text().splitlines():
        row = json.loads(line)
        answer = json.loads(row["messages"][-1]["content"])
        if list(answer) != LABELS:
            fixed += 1
        row["messages"][-1]["content"] = json.dumps({k: answer[k] for k in LABELS})
        rows.append(json.dumps(row))
    (dst / "train.jsonl").write_text("\n".join(rows) + "\n")
    print(f"{len(rows)} train rows, {fixed} reordered")


if __name__ == "__main__":
    main()
