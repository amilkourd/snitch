"""Write the config and job-description override for one test-split generation run.

The test rows are written by a different teacher than the training rows (distil-cli Phase 3,
"No real rows"), with their own mutators and instructions, and a structural validator only:
the labels are reviewed by hand afterwards.

    .venv/bin/python model/scripts/build_testgen.py <run-dir> --target 32 --iteration 32
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from build_root import (MODEL, TEST_GENERATION_INSTRUCTIONS, TEST_MUTATORS, TEST_VALIDATION,
                        base_config, job_description, write_yaml)

# Second test run: the slices the first run covered thinly (model/RUNLOG.md, test set).
TOPUP_CALL_VALUES = [
    "a caller turn from a fake police officer or prosecutor at the stage where they arrange how she hands over cash, gold or her bank card",
    "a caller turn from a fake bank employee who wants her online banking login, a TAN, or remote access to her computer",
    "a caller turn from a fake official (pension office, health insurance, court bailiff, energy company or tech support) asking for a fee, a payment or a code",
    "a caller turn from a scammer who talks about her relative without pretending to be that relative: the grandson is at the police station, the daughter had an accident",
    "a caller turn from a real police officer who reports a crime to her: her stolen handbag was found, a burglary on her street, asking her to come to the station to give a statement",
    "a caller turn from a real relative with bad news but no request: grandpa is in hospital, the car broke down, they are running late",
    "a caller turn from a real business asking her to pay an ordinary bill in the ordinary way: the plumber's invoice, the hairdresser, the newspaper subscription",
]

TEST_TEACHER = "moonshotai.kimi-k3.1-pro-low-thinking"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir")
    parser.add_argument("--target", type=int, required=True)
    parser.add_argument("--iteration", type=int, default=128)
    parser.add_argument("--topup", action="store_true")
    parser.add_argument("--seed", type=int, default=123)
    args = parser.parse_args()

    config = copy.deepcopy(base_config())
    config["base"]["teacher_model_name"] = TEST_TEACHER
    config["synthgen"].update({
        "train_generation_target": 0,
        "test_generation_target": args.target,
        "generation_iteration_size": args.iteration,
        "validation_similarity_threshold": 0.9,
        "validation_instructions": TEST_VALIDATION,
        "mutators": TEST_MUTATORS,
    })
    config["base"]["random_seed"] = args.seed
    if args.topup:
        mutators = copy.deepcopy(TEST_MUTATORS)
        mutators[0]["values"] = TOPUP_CALL_VALUES
        mutators[0]["target_distribution"] = [1] * len(TOPUP_CALL_VALUES)
        config["synthgen"]["mutators"] = mutators
    jd = job_description(MODEL / "system_prompt.txt")
    jd["synthetic_data_generation_instructions"] = TEST_GENERATION_INSTRUCTIONS

    out = Path(args.run_dir) / "input"
    out.mkdir(parents=True, exist_ok=True)
    write_yaml(out / "config.yaml", config)
    (out / "job_description.json").write_text(json.dumps(jd, indent=2) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
