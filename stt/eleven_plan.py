"""Plan the ElevenLabs batches: which corpus lines each voice reads, 25 lines per request.

The ElevenLabs connector makes one clip per call, so each request carries many caller lines
separated by <break time="1.2s" />; eleven_split.py cuts the clip back into lines.

Voice split (user's choice, 2026-11-28): 30% German-accented English, 70% British/American.
Train and eval voices are disjoint; eval voices read only stt/eleven_eval_lines.txt (hand-written,
never the benchmark). The split is written to stt/eleven_voices.json (committed).

    stt/.venv/bin/python stt/eleven_plan.py --lines 2000
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

STT = Path(__file__).resolve().parent
OUT = STT / "data" / "eleven"
BREAK = ' <break time="1.2s" /> '
PER_BATCH = 25
MODEL = "eleven_multilingual_v2"

# name: (voice_id, group)
TRAIN_VOICES = {
    # German-accented English
    "Otto English - German Accent": ("vIERrrzU4FdRcAQVRMYE", "german"),
    "Joe - Deep, Warm & Witty": ("ETg78gm5zdJNsGAMeu97", "german"),
    "Petra - Captivating, Subtle & Warm": ("B1XJcNFgnONPp6VvKGJ6", "german"),
    "Michael (everyday German)": ("COD96vfwrPlMeaUXwauW", "german"),
    "Max - Pleasant & Smooth young guy": ("zNGIoP4Eckj0qRgP1Z9z", "german"),
    "Ilona - Calm & Confident (70, German accent)": ("SDm2FQORi7Hju7z9CyTa", "german"),
    "Viktoria - Business Excellence": ("tiq5i5xgbt0ucBmI9CTU", "german"),
    "Michael - Amateur with German Accent": ("IsC5x9dr2Ii3Qcxbkusu", "german"),
    # British
    "Matt British Man": ("1vx2V7JQuYbvDqHJrbPk", "british_american"),
    "Liam - Conversational South East UK": ("v7O9mv7bFwcJWzbi7zc4", "british_american"),
    "Ellen London accent": ("wvy9cZf97unambpU8hFd", "british_american"),
    "Jack Anthony - Confident Advisor": ("sp7QaEHmiNEd5HgrXuOo", "british_american"),
    "Catherine - British English": ("lrivmCHEM3HUU4GFbeDS", "british_american"),
    "Phil Smith (Northern British)": ("tWZ6sbznORyzWaRkNJTg", "british_american"),
    "Dusty Miller": ("iZ6BlQ9w8LYVdZKD58my", "british_american"),
    "Nella - Clear & Friendly": ("zyV9NExnnYtqebp4RJmF", "british_american"),
    # American
    "Roger - Laid-Back, Casual": ("CwhRBWXzGAHq8TQ4Fs17", "british_american"),
    "Jessica - Playful, Bright, Warm": ("cgSgspJ2msm6clMCkdW9", "british_american"),
    "Eric - Smooth, Trustworthy": ("cjVigY5qzO86Huf0OWal", "british_american"),
    "Nana Margaret - Little Old Lady": ("xIzR6egd3S3LJZbVW0c1", "british_american"),
    "Frank Sullivan - Warm & Authentic (60s)": ("bRlp5mUWs01wX4H4oW4X", "british_american"),
    "Ava - Casual Girl Next Door": ("acEJdA1FtEuGPjGmYhtp", "british_american"),
    "Jim - Casual Guy Next Door": ("A334SjOh3NP58fm2aId7", "british_american"),
    "Lyra": ("4AgcviCJZTjIebe5INcE", "british_american"),
}
EVAL_VOICES = {
    "Gerrit - Friendly German Accent": ("k9IoIFgHU1p8OEu6LGem", "german"),
    "Chrissy - Calm, German-Accent": ("L2VAaZdFwi5QvefZw36d", "german"),
    "Tobias - German accent": ("VmPkIaPdP997cjIfBWRB", "german"),
    "Richard - Confident British Entrepreneur": ("NIm95hMzqF8Cwl94CnWu", "british_american"),
    "Daniel - Warm Southern British": ("d1m8Ymi40kmfxA6QQi8F", "british_american"),
    "Chris - Charming, Down-to-Earth": ("iP95p4xoKVk53GoZ742B", "british_american"),
    "Elise Hart - Warm, Clear & Engaging": ("8fwYhwfiWkLjR4FKLHSQ", "british_american"),
    "Will - Relaxed Optimist": ("bIHbv24MWmeRgasZH58o", "british_american"),
}
GROUP_SHARE = {"german": 0.30, "british_american": 0.70}


def eval_lines() -> list[str]:
    return [l.strip() for l in (STT / "eleven_eval_lines.txt").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lines", type=int, default=2000)
    ap.add_argument("--seed", default="snitch-eleven-v1")
    args = ap.parse_args()
    assert not set(v for v, _ in TRAIN_VOICES.values()) & set(v for v, _ in EVAL_VOICES.values())
    rng = random.Random(args.seed)
    rows = [json.loads(l) for l in (STT / "data" / "train_text.jsonl").read_text().splitlines()]
    rows = [r for r in rows if len(r["spoken"]) <= 180 and "<" not in r["spoken"]]
    rng.shuffle(rows)
    rows = rows[: args.lines]

    batches = []
    by_group = {g: [n for n, (_, gg) in TRAIN_VOICES.items() if gg == g] for g in GROUP_SHARE}
    n_batches = (len(rows) + PER_BATCH - 1) // PER_BATCH
    n_german = round(n_batches * GROUP_SHARE["german"])
    voice_seq = [by_group["german"][i % len(by_group["german"])] for i in range(n_german)]
    voice_seq += [by_group["british_american"][i % len(by_group["british_american"])]
                  for i in range(n_batches - n_german)]
    rng.shuffle(voice_seq)
    for b in range(n_batches):
        chunk = rows[b * PER_BATCH:(b + 1) * PER_BATCH]
        name = voice_seq[b]
        vid, group = TRAIN_VOICES[name]
        batches.append({"batch": f"tr{b:03d}", "split": "train", "voice": name, "voice_id": vid,
                        "group": group, "ids": [r["id"] for r in chunk],
                        "spoken": [r["spoken"] for r in chunk], "text": [r["text"] for r in chunk],
                        "prompt": BREAK.join(r["spoken"] for r in chunk), "takes": 2})
    ev = eval_lines()
    names = list(EVAL_VOICES)
    per = (len(ev) + len(names) - 1) // len(names)
    for i, name in enumerate(names):
        chunk = ev[i * per:(i + 1) * per]
        vid, group = EVAL_VOICES[name]
        batches.append({"batch": f"ev{i:02d}", "split": "eval", "voice": name, "voice_id": vid,
                        "group": group, "ids": [f"e{i:02d}_{j:02d}" for j in range(len(chunk))],
                        "spoken": chunk, "text": chunk, "prompt": BREAK.join(chunk), "takes": 1})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "plan.json").write_text(json.dumps(batches, indent=1, ensure_ascii=False))
    (STT / "eleven_voices.json").write_text(json.dumps({
        "model": MODEL, "group_share": GROUP_SHARE,
        "train": {n: {"voice_id": v, "group": g} for n, (v, g) in TRAIN_VOICES.items()},
        "eval": {n: {"voice_id": v, "group": g} for n, (v, g) in EVAL_VOICES.items()},
    }, indent=1) + "\n")
    chars = sum(len(b["prompt"]) * b["takes"] for b in batches)
    print(f"{len(batches)} batches ({sum(b['split'] == 'train' for b in batches)} train), "
          f"{sum(len(b['ids']) for b in batches)} lines, ~{chars} characters billed incl. takes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
