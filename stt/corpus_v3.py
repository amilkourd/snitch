"""Round-2b training text: the model agent's v2 caller turns (diverse, LLM-written), as screened by the
benchmark agent for data/stt_train (no 6-word run or Jaccard >= 0.5 with any benchmark turn or call
set, incl. calls_v2), screened again here against every held-out line (exact, 6-word run, Jaccard),
and without lines carrying German words (round-2 instruction). Targets come later from large-v3 on
the clean render (whisper style), kept only where it agrees with the source sentence.

    stt/.venv/bin/python stt/corpus_v3.py --src <benchmark worktree>/data/stt_train --out stt/data/train_text_v3.jsonl
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus  # noqa: E402
from corpus_v2 import jaccard  # noqa: E402

GERMAN = {"guten", "tag", "oma", "opa", "frau", "herr", "polizei", "kriminalpolizei", "sparkasse", "volksbank",
          "commerzbank", "postbank", "deutsche", "finanzamt", "staatsanwaltschaft", "amtsgericht", "bezirksamt",
          "stadtwerke", "charite", "charité", "vivantes", "rentenversicherung", "krankenkasse", "aok", "barmer",
          "liebling", "schatz", "hallo", "ja", "nein", "bitte", "danke", "tschüss", "berlin", "hamburg", "munich",
          "münchen", "cologne", "köln", "frankfurt", "freiburg", "stuttgart", "leipzig", "dresden", "hanover",
          "düsseldorf", "potsdam", "spandau", "kreuzberg", "neukölln", "lka", "bka", "zoll", "euro"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from whisper_normalizer.english import EnglishTextNormalizer
    norm = EnglishTextNormalizer()
    held = corpus.heldout_texts(corpus.DEFAULT_BENCH)
    held_norm = {norm(t) for t in held}
    held_sets = [set(norm(t).split()) for t in held]
    held_grams: set = set()
    for t in held:
        held_grams |= corpus.ngrams(norm(t).split(), 6)
    seen, out = set(), []
    stats = {"rows": 0, "dup": 0, "german": 0, "heldout": 0, "non_ascii": 0}
    for p in sorted(glob.glob(f"{args.src}/v2_part*.jsonl")) + sorted(glob.glob(f"{args.src}/seeds_*.jsonl")):
        for line in Path(p).read_text().splitlines():
            r = json.loads(line)
            src = (r.get("source_input") or "").strip()
            if not src:
                continue
            stats["rows"] += 1
            key = norm(src)
            if key in seen:
                stats["dup"] += 1
                continue
            seen.add(key)
            toks = re.findall(r"[a-zà-ÿß']+", src.lower())
            if any(t in GERMAN or t.endswith(("strasse", "straße")) for t in toks) or re.search(r"[äöüß]", src.lower()):
                stats["german"] += 1
                continue
            if not src.isascii():
                stats["non_ascii"] += 1
                continue
            k = key.split()
            if key in held_norm or corpus.ngrams(k, 6) & held_grams or any(jaccard(set(k), h) >= 0.5 for h in held_sets):
                stats["heldout"] += 1
                continue
            out.append({"id": f"v3_{len(out):05d}", "spoken": src, "text": src, "source": r.get("source_origin")})
    Path(args.out).write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out))
    print(f"wrote {len(out)} lines; {json.dumps(stats)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
