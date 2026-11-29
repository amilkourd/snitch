"""Config for train top-up 1, aimed at the failure modes of iteration 1 (model/RUNLOG.md):
officials other than tax offices and doctors, indirect police/court claims, family terms other
than oma/grandma, code requests other than a TAN, hand-over pickups, and scam-warning look-alikes.

    .venv/bin/python model/scripts/topup1.py <parent-config.yaml> <out-config.yaml> <target> [<iteration>]
"""
from __future__ import annotations

import sys

import yaml

NEW_VALUES = [
    "a turn from a fake utility, energy company, phone or internet provider, or tech support (Microsoft, Telekom) who threatens a cut-off, demands a fee or asks her to install remote-access software such as AnyDesk or TeamViewer",
    "a turn from a fake health insurer, pension office, clinic billing department or benefits office asking for a fee, a payment, an SMS code or her login details",
    "a turn from a fake court, court bailiff, prosecutor or police detective who is named only indirectly (our detective, the court courier, my colleague at the station, the duty officer) while arranging a payment or a handover",
    "a turn from a fake grandchild, son, daughter, niece or nephew who calls her mum, mom, auntie, gran, nana or grandpa instead of oma or grandma, in trouble or asking for money",
    "a turn from a real son, daughter, niece or grandchild who calls her mum, auntie, gran or nana, with ordinary news or bad news and no request",
    "a turn from a scam caller who asks for an online banking login, a password, remote access to her computer, or the code an app or website shows, rather than a TAN",
    "a turn from a scam caller who tells her to hand over or leave cash, gold, jewellery or her bank card for a courier, officer, detective or friend",
    "a turn from a scam caller asking for a PIN, TAN, SMS or verification code, a card number or the digits on the back, with or without saying who is calling",
]


def main() -> None:
    src, dst, target = sys.argv[1], sys.argv[2], int(sys.argv[3])
    config = yaml.safe_load(open(src))
    syn = config["synthgen"]
    syn["train_generation_target"] = target
    if len(sys.argv) > 4:
        syn["generation_iteration_size"] = int(sys.argv[4])
    situation = next(m for m in syn["mutators"] if m["name"] == "situation")
    old = situation["values"][:16]
    situation["values"] = old + NEW_VALUES
    weights = [1] * len(old) + [5] * len(NEW_VALUES)
    weights[15] = 4  # scam warnings: the look-alike for code requests and hand-overs
    situation["target_distribution"] = weights
    next(m for m in syn["mutators"] if m["name"] == "length")["target_distribution"] = [3, 3, 1]
    yaml.safe_dump(config, open(dst, "w"), sort_keys=False, width=10_000, allow_unicode=True)
    print(f"{dst}: target {target}, {len(situation['values'])} situation values")


if __name__ == "__main__":
    main()
