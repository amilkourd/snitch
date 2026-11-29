"""Round-2 ElevenLabs batches: a dev set (4 voices, for finding confusions only) and targeted
training lines (17 voices: English accents, older and fast speakers). No voice overlaps round 1's
train or eval voices; the split is written to stt/eleven_voices_v2.json.

    stt/.venv/bin/python stt/eleven_plan2.py dev                          # stt/data/dev_text.jsonl
    stt/.venv/bin/python stt/eleven_plan2.py train --model eleven_flash_v2_5 --lines 3000

Batches go to stt/data/eleven/plan.json (appended, ids dv*/t2*), so eleven_job.py and
eleven_split.py work unchanged.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eleven_plan import BREAK, EVAL_VOICES, TRAIN_VOICES  # noqa: E402

STT = Path(__file__).resolve().parent
EL = STT / "data" / "eleven"

DEV_VOICES = {
    "Charlie - Australian, energetic": "IKne3meq5aSn9XLyUdCD",
    "Sean - Irish Training Narrator": "tRqj2rLkZmeP61CMmIX4",
    "Iona - Scottish female": "r3jX8PdCqoCV8ddsyMEg",
    "Bill - older American": "pqHfZKP75CvOlQylNhV4",
}
TRAIN2_VOICES = {
    "Carolynne - Australian female": "CB1ktWU43OyItIrGzi3H",
    "Isla - Australian female": "Zf3eYnA1HBAoX9FO09bK",
    "Scotty - Australian male": "jFRMk1U1iyAQ8goTyLZa",
    "Aoife - Irish female": "63T2Z5X6a8FKjTpmpqjH",
    "Sean - Dublin": "dT5SO0OPYGxTs2qJ5Cg2",
    "Sinead - Irish female": "HHgUYJWWgtxj4ev19y6l",
    "Dee - Scottish female": "ZfF6sWTRbMG1GrWpYwR9",
    "Ewan - Scottish male": "vMIed7vJke9L7ACW0REf",
    "Sinclair - Scottish male": "s4PhRwAGIyeEpXr8rZJf",
    "Martyn Stewart - older West Midlands": "C8LbYZ6lgOO7HSVjhAeV",
    "Gerald - older British": "fGIZlgPQ75MMlvQ6WxgY",
    "Chris Smith - British male": "n7YPePSJZyvV6ibSLhSP",
    "Maria Moody - older American female": "wGcFBfKz5yUQqhqr0mVy",
    "John Jay - older Midwest American": "2qnbMAl08RtkidYFI0Sr",
    "Tom - older American": "9CO1Vnmc0M3ePKa8DujS",
    "Victor - fast-talking sales voice": "t8Np6Kzi4OFDJT2X3tfD",
    "Vaikunthan - older Indian English": "xo3pkHo1LLuYznzuyHou",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["dev", "train"])
    ap.add_argument("--model", default="eleven_multilingual_v2")
    ap.add_argument("--lines", type=int, default=3000)
    ap.add_argument("--per-batch", type=int, default=32)
    args = ap.parse_args()
    used = {v for v, _ in TRAIN_VOICES.values()} | {v for v, _ in EVAL_VOICES.values()}
    assert not used & set(DEV_VOICES.values()) and not used & set(TRAIN2_VOICES.values())
    assert not set(DEV_VOICES.values()) & set(TRAIN2_VOICES.values())
    plan_path = EL / "plan.json"
    plan = json.loads(plan_path.read_text())
    have = {b["batch"] for b in plan}
    src = STT / "data" / ("dev_text.jsonl" if args.what == "dev" else "train_text_v2.jsonl")
    rows = [json.loads(l) for l in src.read_text().splitlines() if l.strip()]
    rows = [r for r in rows if len(r["spoken"]) <= 220][: args.lines]
    voices = DEV_VOICES if args.what == "dev" else TRAIN2_VOICES
    names = list(voices)
    prefix = "dv" if args.what == "dev" else "t2"
    rng = random.Random(f"snitch-eleven-{prefix}")
    new = []
    for b in range(0, len(rows), args.per_batch):
        chunk = rows[b:b + args.per_batch]
        bid = f"{prefix}{b // args.per_batch:03d}"
        if bid in have:
            continue
        name = names[(b // args.per_batch) % len(names)] if args.what == "dev" else rng.choice(names)
        new.append({"batch": bid, "split": args.what, "voice": name, "voice_id": voices[name],
                    "group": "english_v2", "model": args.model, "ids": [r["id"] for r in chunk],
                    "spoken": [r["spoken"] for r in chunk], "text": [r["text"] for r in chunk],
                    "prompt": BREAK.join(r["spoken"] for r in chunk), "takes": 1})
    plan_path.write_text(json.dumps(plan + new, indent=1, ensure_ascii=False))
    (STT / "eleven_voices_v2.json").write_text(json.dumps({
        "dev": DEV_VOICES, "train_v2": TRAIN2_VOICES,
        "note": "round 2; disjoint from round-1 train and eval voices (eleven_voices.json)"}, indent=1) + "\n")
    chars = sum(len(b["prompt"]) for b in new)
    print(f"added {len(new)} {args.what} batches ({sum(len(b['ids']) for b in new)} lines, {chars} chars, model {args.model})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
