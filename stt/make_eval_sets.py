"""Render the held-out eval audio once, into stt/data/eval/<set>.npz + <set>.jsonl (gitignored).

Sets (all synthetic eval fixtures we generate ourselves; none of this text is ever trained on):
  bench_turns  the benchmark's 230 turns, exactly as the benchmark hears them (bench_channel.py)
  bench_calls  the caller turns of the benchmark's 10 call scripts, same channel
  bench_clean  the same 230 turns, same voice and rate, clean 16 kHz (no phone line)
  digits       held-out spoken OTP/TAN codes in eval-only carrier phrases, benchmark voices + channel
  accent_tts   80 benchmark turns read by German/French/Polish/Russian voices, benchmark channel
               (these voices also read *other* lines in training, so only the sentences are held out)

    stt/.venv/bin/python stt/make_eval_sets.py [--bench-dir DIR] [--only bench_turns,digits]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_channel as bc  # noqa: E402

log = logging.getLogger("make_eval_sets")
STT = Path(__file__).resolve().parent
REPO = STT.parent
OUT = STT / "data" / "eval"
DEFAULT_BENCH = REPO  # the checkout that holds data/bench/

# Eval-only digit carriers. corpus.py refuses to emit any of these patterns.
DIGIT_EVAL_CARRIERS = [
    "okay the code is {c}",
    "it says {c}",
    "the number in the message is {c}",
    "grandma the code they sent me is {c}",
    "i have it here {c}",
    "yes it's {c}",
    "let me read it to you {c}",
    "the numbers are {c}",
    "hang on {c} that's the code",
    "so it's {c} is that right",
]
DIGIT_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
ACCENT_EVAL_VOICES = ["Anna", "Thomas", "Zosia", "Milena"]


def bench_dir(arg: str | None) -> Path:
    for cand in [Path(arg)] if arg else [REPO, DEFAULT_BENCH]:
        if (cand / "data" / "bench" / "turns.jsonl").exists():
            return cand
    raise SystemExit("no data/bench/turns.jsonl found; pass --bench-dir")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def spoken_code(code: str, rng: random.Random) -> str:
    words = [DIGIT_WORDS[int(d)] for d in code]
    if rng.random() < 0.15:  # "double four two nine"
        for i in range(len(words) - 1):
            if words[i] == words[i + 1]:
                words[i:i + 2] = [f"double {words[i]}"]
                break
    return " ".join(words)


def items_for(name: str, bdir: Path) -> list[dict]:
    """Each item: id, text (what `say` reads), ref (reference transcript), key, mode, voice?."""
    if name in ("bench_turns", "bench_clean"):
        rows = read_jsonl(bdir / "data" / "bench" / "turns.jsonl")
        return [{"id": r["id"], "text": r["input"], "ref": r["input"], "key": r["id"],
                 "kind": r["kind"], "mode": "clean16" if name == "bench_clean" else "bench"} for r in rows]
    if name in ("bench_calls", "bench_calls_v2", "bench_calls_v2_clean"):
        out = []
        sub = "calls" if name == "bench_calls" else "calls_v2"
        mode = "clean16" if name.endswith("_clean") else "bench"
        for path in sorted((bdir / "data" / sub).glob("*.json")):
            if path.name in ("FROZEN.json", "stt_manifest.json"):
                continue
            call = json.loads(path.read_text(encoding="utf-8"))
            for i, t in enumerate(call["turns"]):
                if t["speaker"] == "caller":
                    key = f"{call['id']}:{i}"
                    out.append({"id": key, "text": t["text"], "ref": t["text"], "key": key,
                                "kind": "scam" if call.get("is_scam") else "real", "mode": mode})
        return out
    if name == "digits":
        rng = random.Random("snitch-stt-digits-eval")
        out = []
        for i in range(120):
            code = "".join(rng.choice("0123456789") for _ in range(4 if i < 80 else 6))
            carrier = DIGIT_EVAL_CARRIERS[i % len(DIGIT_EVAL_CARRIERS)]
            out.append({"id": f"d{i:03d}", "text": carrier.format(c=spoken_code(code, rng)),
                        "ref": carrier.format(c=" ".join(DIGIT_WORDS[int(d)] for d in code)),
                        "code": code, "key": f"digits:{i}", "kind": "digits", "mode": "bench"})
        return out
    if name == "accent_tts":
        rows = read_jsonl(bdir / "data" / "bench" / "turns.jsonl")
        rng = random.Random("snitch-stt-accent-eval")
        rows = rng.sample(rows, 80)
        return [{"id": f"a_{r['id']}", "text": r["input"], "ref": r["input"], "key": f"accent:{r['id']}",
                 "kind": r["kind"], "mode": "bench", "voice": ACCENT_EVAL_VOICES[i % len(ACCENT_EVAL_VOICES)]}
                for i, r in enumerate(rows)]
    raise SystemExit(f"unknown set {name}")


def render(item: dict, voices: list[str], tmp: Path) -> tuple[np.ndarray, dict]:
    voice, rate, snr, seed = bc.pick_condition(item["key"], voices)
    voice = item.get("voice", voice)
    if item["mode"] == "clean16":
        audio = bc.synthesize(item["text"], voice, rate, tmp, sr=16000).astype(np.float32)
        return audio, {"voice": voice, "rate_wpm": rate}
    clean = bc.synthesize(item["text"], voice, rate, tmp, sr=8000)
    audio = bc.phone_line(clean, snr, np.random.default_rng(seed))
    return audio, {"voice": voice, "rate_wpm": rate, "snr_db": snr}


def build(name: str, bdir: Path, voices: list[str]) -> None:
    items = items_for(name, bdir)

    def one(item: dict) -> tuple[str, np.ndarray, dict]:
        with tempfile.TemporaryDirectory(prefix="snitch-stt-eval-") as td:
            audio, cond = render(item, voices, Path(td))
        return item["id"], audio, cond

    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(one, items))
    arrays = {i: (a * 32767).clip(-32768, 32767).astype(np.int16) for i, a, _ in results}
    conds = {i: c for i, _, c in results}
    OUT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT / f"{name}.npz", **arrays)
    meta = [{k: v for k, v in it.items() if k not in ("mode",)} | conds[it["id"]] for it in items]
    (OUT / f"{name}.jsonl").write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in meta))
    dur = sum(len(a) for a in arrays.values()) / 16000
    log.info("%s: %d items, %.0f s of audio", name, len(items), dur)


def save_set(name: str, meta: list[dict], arrays: dict[str, np.ndarray]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT / f"{name}.npz",
                        **{k: (v * 32767).clip(-32768, 32767).astype(np.int16) for k, v in arrays.items()})
    (OUT / f"{name}.jsonl").write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in meta))
    log.info("%s: %d items, %.0f s of audio", name, len(meta), sum(len(a) for a in arrays.values()) / 16000)


def phone_version(clean_name: str) -> None:
    """<set>.npz (clean 16 kHz) -> <set>_phone.npz through the benchmark's channel, seeded per id."""
    from scipy import signal
    meta = [json.loads(l) for l in (OUT / f"{clean_name}.jsonl").read_text().splitlines() if l.strip()]
    with np.load(OUT / f"{clean_name}.npz") as z:
        clean = {k: z[k].astype(np.float64) / 32768 for k in z.files}
    arrays, out_meta = {}, []
    for m in meta:
        rng = random.Random(f"{bc.SEED}:{clean_name}:{m['id']}")
        snr = round(rng.uniform(*bc.SNR_DB), 1)
        x8 = signal.resample_poly(clean[m["id"]], 1, 2)
        arrays[m["id"]] = bc.phone_line(x8, snr, np.random.default_rng(rng.randrange(2**31)))
        out_meta.append({**m, "snr_db": snr})
    save_set(f"{clean_name}_phone", out_meta, arrays)


def eleven_eval() -> None:
    """ElevenLabs eval voices (never used for training) reading stt/eleven_eval_lines.txt."""
    el = STT / "data" / "eleven"
    rows = [json.loads(l) for l in (el / "segments.jsonl").read_text().splitlines() if l.strip()]
    ok = {}
    for line in (el / "split_log.jsonl").read_text().splitlines():
        j = json.loads(line)
        ok[j["key"]] = j["ok"]
    rows = [r for r in rows if r["split"] == "eval" and ok.get(r["key"])]
    arrays, meta, seen = {}, [], set()
    for r in rows:
        iid = f"{r['key']}_{r['idx']}"
        if iid in seen:
            continue
        seen.add(iid)
        with np.load(el / "seg" / f"{r['key']}.npz") as z:
            arrays[iid] = z[str(r["idx"])].astype(np.float64) / 32768
        meta.append({"id": iid, "ref": r["text"], "kind": "eleven_eval", "voice": r["voice"], "group": r["group"]})
    save_set("eleven_eval", meta, arrays)
    phone_version("eleven_eval")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench-dir")
    ap.add_argument("--only", default="bench_turns,bench_calls,bench_clean,digits,accent_tts")
    ap.add_argument("--phone", default="", help="comma list of clean sets to also render through the bench channel")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    names = [n.strip() for n in args.only.split(",") if n.strip()]
    if "eleven_eval" in names:
        names.remove("eleven_eval")
        eleven_eval()
    if names:
        bdir = bench_dir(args.bench_dir)
        log.info("benchmark from %s", bdir)
        voices = bc.available_voices()
        for name in names:
            build(name, bdir, voices)
    for name in [n.strip() for n in args.phone.split(",") if n.strip()]:
        phone_version(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
