"""Config for train top-up 2, aimed at the failure modes left after iteration 2 (model/RUNLOG.md):
officials, banks and police that speak as the institution without introducing themselves,
hand-overs to "our officer", arrests implied by bail or a release, and the look-alike where the
caller only mentions the police.

    .venv/bin/python model/scripts/topup2.py <parent-config.yaml> <out-config.yaml> <target> [<iteration>]
"""
from __future__ import annotations

import sys

import yaml

from topup1 import NEW_VALUES as TOPUP1_VALUES

NEW_VALUES = [
    "a turn from a fake utility, energy company, phone provider or tech support that never says its name but speaks as the company (your power will be cut off, your meter, your computer is infected, install this program so we can fix it)",
    "a turn from a pharmacy, hospital, clinic, doctor's office or health insurer that speaks as the institution without introducing itself (your prescription is ready, he is stable on our ward, your health card, the clinic needs a deposit)",
    "a turn from a fake bank that speaks as the bank without naming itself (our safe account, our security team, your account with us)",
    "a short turn from a fake police officer, detective or prosecutor telling her to hand over or leave cash, gold or her bank card for our officer, my colleague or the detective",
    "a turn from a scam caller who mentions bail, a release, a lawyer or a court date for her grandchild, child or nephew, so it reports an arrest without saying the word",
    "a turn from a caller who only talks about the police, a court or a hospital without speaking for them (your grandson is at the police station, the court decided, he is in hospital), with or without asking for money",
]


def main() -> None:
    src, dst, target = sys.argv[1], sys.argv[2], int(sys.argv[3])
    config = yaml.safe_load(open(src))
    syn = config["synthgen"]
    syn["train_generation_target"] = target
    if len(sys.argv) > 4:
        syn["generation_iteration_size"] = int(sys.argv[4])
    situation = next(m for m in syn["mutators"] if m["name"] == "situation")
    base_values = situation["values"][:16]
    situation["values"] = base_values + TOPUP1_VALUES + NEW_VALUES
    situation["target_distribution"] = [1] * len(base_values) + [1] * len(TOPUP1_VALUES) + [6] * len(NEW_VALUES)
    next(m for m in syn["mutators"] if m["name"] == "length")["target_distribution"] = [3, 3, 1]
    yaml.safe_dump(config, open(dst, "w"), sort_keys=False, width=10_000, allow_unicode=True)
    print(f"{dst}: target {target}, {len(situation['values'])} situation values")


if __name__ == "__main__":
    main()
