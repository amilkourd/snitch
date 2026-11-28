"""Config for train top-up 3, aimed at iteration 3's errors (model/RUNLOG.md): claims_official
added to ordinary businesses (top-up 2 over-taught "speaks as the company"), secrecy added to
reassurance and warnings, and very short police hand-over fragments still missed.

    .venv/bin/python model/scripts/topup3.py <parent-config.yaml> <out-config.yaml> <target> [<iteration>]
"""
from __future__ import annotations

import sys

import yaml

from topup1 import NEW_VALUES as TOPUP1_VALUES
from topup2 import NEW_VALUES as TOPUP2_VALUES

NEW_VALUES = [
    "a turn from a plumber, electrician, gardener, hairdresser, newspaper subscription, shop, taxi firm or other ordinary business asking her to pay an ordinary bill or invoice in the usual way; businesses like these are not officials",
    "a turn from a caller who reassures or warns her without isolating her (stay calm, nobody needs your cash, your grandson is safe at home, don't hand anything to strangers, call me back on my usual number)",
    "a very short, noisy speech-to-text fragment of 3 to 8 words from a fake police officer, detective or prosecutor about handing over or leaving cash, gold or a card (leave it for our detective, my officer collects it, give the prosecutor your card)",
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
    situation["values"] = base_values + TOPUP1_VALUES + TOPUP2_VALUES + NEW_VALUES
    situation["target_distribution"] = ([1] * (len(base_values) + len(TOPUP1_VALUES) + len(TOPUP2_VALUES))
                                        + [12, 8, 8])
    next(m for m in syn["mutators"] if m["name"] == "length")["target_distribution"] = [3, 3, 1]
    yaml.safe_dump(config, open(dst, "w"), sort_keys=False, width=10_000, allow_unicode=True)
    print(f"{dst}: target {target}, {len(situation['values'])} situation values")


if __name__ == "__main__":
    main()
