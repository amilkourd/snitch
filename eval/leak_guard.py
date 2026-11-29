"""Benchmark leak guard: a hashed 6-word blocklist for training-data validators, and the list of
benchmark turns a training set touches (data/bench/leaked_turns.json, the leak-free view's exclusions).

    python -m eval.leak_guard blocklist OUT.txt            # sha1 of every normalized 6-word run in the benchmark
    python -m eval.leak_guard leaked TRAIN.jsonl --name v2 # add the turns TRAIN touches to leaked_turns.json

Normalization: lowercase, curly apostrophe -> ', words = runs of [a-z0-9'] (everything else separates
words), a 6-word run = 6 consecutive words joined by one space, hash = sha1 hex of its UTF-8 bytes.
Benchmark text = turns.jsonl + turns_stt.jsonl + every turn of every call set (data/calls, data/calls_v2;
clean and STT, caller and Oma).

A benchmark turn is leaked by a training set when its clean or STT text shares a 6-word run with a
training row, or when a training row's word set has Jaccard >= 0.5 with it. The blocklist file holds
hashes only, never benchmark text, so training-data validators can use it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from eval.common import BENCH, CALL_SETS, load_calls, load_turns

log = logging.getLogger("leak_guard")

N = 6
JACCARD = 0.5
LEAKED_FILE = BENCH / "leaked_turns.json"
NORMALIZATION = ("lowercase; curly apostrophe -> '; words = runs of [a-z0-9'] (all else separates); "
                 "6-word run = 6 consecutive words joined by one space; hash = sha1 hex of the UTF-8 bytes")

CHECK_SNIPPET = '''import hashlib, re
BLOCK = {l.strip() for l in open("bench_6gram_sha1.txt") if l.strip() and not l.startswith("#")}

def check_row(text: str) -> bool:
    """True = OK to train on; False = shares a 6-word run with the benchmark (drop or rewrite it)."""
    w = re.findall(r"[a-z0-9']+", text.lower().replace("\\u2019", "'"))
    runs = (" ".join(w[i:i + 6]) for i in range(len(w) - 5))
    return not any(hashlib.sha1(r.encode("utf-8")).hexdigest() in BLOCK for r in runs)
'''


def norm_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


def runs(text: str, n: int = N) -> set[str]:
    w = norm_words(text)
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def sha1(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def bench_texts() -> list[tuple[str, str]]:
    """(turn key, text): t### for benchmark turns (clean and STT), <call>#<index> for call turns."""
    out = [(r["id"], r["input"]) for r in load_turns("clean") + load_turns("stt") + load_turns("stt_ft")]
    for c in (c for cs in CALL_SETS for c in load_calls(cs)):
        for i, t in enumerate(c["turns"]):
            out.append((f"{c['id']}#{i}", t["text"]))
            for s in ("stt", "stt_ft"):
                if t.get(s):
                    out.append((f"{c['id']}#{i}", t[s]["text"]))
    return out


def bench_runs() -> set[str]:
    return set().union(*(runs(t) for _, t in bench_texts()))


def train_texts(path: Path) -> list[str]:
    from eval.stt_train import parse_row

    texts = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            parsed = parse_row(json.loads(line))
            if parsed:
                texts.append(parsed[0])
    return texts


def touched_turns(texts: list[str]) -> dict[str, dict[str, int]]:
    """{turn key: {"ngram": rows sharing a 6-word run, "similar": rows with Jaccard >= 0.5}}."""
    by_run: dict[str, set[str]] = defaultdict(set)
    sets: dict[str, list[set[str]]] = defaultdict(list)
    for key, text in bench_texts():
        for r in runs(text):
            by_run[r].add(key)
        sets[key].append(set(norm_words(text)))
    hits: dict[str, dict[str, int]] = defaultdict(lambda: {"ngram": 0, "similar": 0})
    for text in texts:
        keys = set().union(*(by_run.get(r, set()) for r in runs(text)))
        for k in keys:
            hits[k]["ngram"] += 1
        s = set(norm_words(text))
        for k, bench_sets in sets.items():
            if any(s | b and len(s & b) / len(s | b) >= JACCARD for b in bench_sets):
                hits[k]["similar"] += 1
    return dict(hits)


def load_leaked() -> dict:
    if LEAKED_FILE.exists():
        return json.loads(LEAKED_FILE.read_text())
    return {"rule": f"A benchmark turn is leaked by a training set when its clean or STT text shares a normalized "
                    f"{N}-word run with a training row, or a training row's word set has Jaccard >= {JACCARD} with "
                    "it. The leak-free view leaves leaked turns out; calls with a leaked turn are flagged.",
            "normalization": NORMALIZATION, "sources": [], "turns": [], "call_turns": []}


def leaked_turn_ids() -> set[str]:
    """Benchmark turn ids (t###) the leak-free view leaves out."""
    return set(load_leaked().get("turns", [])) if LEAKED_FILE.exists() else set()


def leaked_calls() -> set[str]:
    return {k.split("#")[0] for k in load_leaked().get("call_turns", [])} if LEAKED_FILE.exists() else set()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("blocklist", help="write the hashed 6-word blocklist")
    b.add_argument("out")
    ov = sub.add_parser("overlap", help="list benchmark turns of one call set sharing a 6-word run with training files")
    ov.add_argument("--callset", required=True)
    ov.add_argument("train", nargs="+")
    lk = sub.add_parser("leaked", help="add the turns a training set touches to data/bench/leaked_turns.json")
    lk.add_argument("train")
    lk.add_argument("--name", required=True, help="short name of the training set, e.g. v2")
    lk.add_argument("--model", default="", help="served model(s) trained on it, e.g. qwen06-it4")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.cmd == "blocklist":
        hashes = sorted({sha1(r) for r in bench_runs()})
        head = ["# Snitch benchmark leak guard: sha1 of every normalized 6-word run in the benchmark",
                f"# (turns, STT transcripts, all call turns of {', '.join(CALL_SETS)}). {len(hashes)} hashes, no text.",
                f"# Normalization: {NORMALIZATION}.", "#"] + ["# " + l for l in CHECK_SNIPPET.splitlines()] + ["#"]
        Path(args.out).write_text("\n".join(head + hashes) + "\n", encoding="utf-8")
        log.info("wrote %s: %d hashes", args.out, len(hashes))
        return 0

    if args.cmd == "overlap":  # benchmark side only: prints benchmark text
        train = {}
        for f in args.train:
            for l in Path(f).read_text(encoding="utf-8").splitlines():
                if not l.strip():
                    continue
                row = json.loads(l)
                for t in [row.get(k) for k in ("input", "source_input", "question", "text")] + \
                        [m.get("content") for m in row.get("messages") or [] if m.get("role") == "user"]:
                    if isinstance(t, str):
                        for r in runs(t):
                            train.setdefault(r, Path(f).name)
        n = 0
        for c in load_calls(args.callset):
            for i, t in enumerate(c["turns"]):
                for text in [t["text"]] + [t[s]["text"] for s in ("stt", "stt_ft") if t.get(s)]:
                    shared = sorted(r for r in runs(text) if r in train)
                    if shared:
                        n += 1
                        log.info("%s#%d shares %s", c["id"], i, [(r, train[r]) for r in shared])
        log.info("%s: %d turn texts share a %d-word run with %d training files (%d distinct runs)",
                 args.callset, n, N, len(args.train), len(train))
        return 1 if n else 0

    src = Path(args.train).resolve()
    texts = train_texts(src)
    hits = touched_turns(texts)
    data = load_leaked()
    data["sources"] = [s for s in data["sources"] if s["name"] != args.name] + [{
        "name": args.name, "file": src.name, "sha1": hashlib.sha1(src.read_bytes()).hexdigest()[:12],
        "rows": len(texts), "checked_on": date.today().isoformat(), **({"models": args.model} if args.model else {}),
        "turns": {k: v for k, v in sorted(hits.items())},
    }]
    all_keys = set().union(*(s["turns"].keys() for s in data["sources"]))
    data["turns"] = sorted(k for k in all_keys if "#" not in k)
    data["call_turns"] = sorted(k for k in all_keys if "#" in k)
    data["turn_sources"] = {k: [s["name"] for s in data["sources"] if k in s["turns"]] for k in sorted(all_keys)}
    LEAKED_FILE.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    log.info("%s: %d rows touch %d benchmark turns and %d call turns (%d by a shared %d-word run, %d by Jaccard "
             ">= %.1f only); leaked total now %d turns, %d call turns in %d calls", args.name, len(texts),
             sum("#" not in k for k in hits), sum("#" in k for k in hits),
             sum(1 for v in hits.values() if v["ngram"]), N, sum(1 for v in hits.values() if not v["ngram"]),
             JACCARD, len(data["turns"]), len(data["call_turns"]), len({k.split('#')[0] for k in data["call_turns"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
