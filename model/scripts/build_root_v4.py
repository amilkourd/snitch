"""Build the v4 root Dataset (model/dataset/<name>/): frozen prompt, test set v2, the 62 seeds plus
the benchmark agent's STT-noised seed variants (model/dataset/stt_aug), and settings_v4.

    .venv/bin/python model/scripts/build_root_v4.py r6 --target 1200
"""
from __future__ import annotations

import argparse
import json
import shutil

from build_root import MODEL, ROOT, base_config, distil_row, job_description, write_yaml
import settings_v4 as settings_v2


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--target", type=int, default=3000)
    args = parser.parse_args()

    out = MODEL / "dataset" / args.name
    out.mkdir(parents=True, exist_ok=True)
    write_yaml(out / "config.yaml", settings_v2.apply(base_config(), args.target))
    jd = job_description(MODEL / "system_prompt.txt")
    jd["synthetic_data_generation_instructions"] = settings_v2.GENERATION_INSTRUCTIONS
    (out / "job_description.json").write_text(json.dumps(jd, indent=2) + "\n")

    rows = [json.loads(l) for l in (ROOT / "data" / "train.jsonl").read_text().splitlines() if l]
    rows += [json.loads(l) for l in (MODEL / "dataset" / "stt_aug" / "seeds_stt.jsonl").read_text().splitlines() if l]
    seen, train = set(), []
    for r in rows:
        if r["input"] in seen:
            continue
        seen.add(r["input"])
        train.append(distil_row(r["input"], r["labels"]))
    (out / "train.jsonl").write_text("".join(json.dumps(r) + "\n" for r in train))
    shutil.copyfile(MODEL / "dataset" / "test" / "test.jsonl", out / "test.jsonl")
    print(f"{out}: {len(train)} train rows, target {args.target}")


if __name__ == "__main__":
    main()
