"""Bookkeeping for the ElevenLabs batches, so no batch is ever generated (and billed) twice.

    python stt/eleven_job.py status                       # done / started / todo per batch
    python stt/eleven_job.py prompt tr005                 # voice_id, takes and the exact prompt
    python stt/eleven_job.py record tr005 GEN1 GEN2 --credits 4508
    python stt/eleven_job.py ingest tr005 0 'https://...content.mp3?...'   # download + split take 0

State lives in stt/data/eleven/jobs.jsonl (gitignored). `prompt` refuses a batch that was already
recorded unless --force.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

STT = Path(__file__).resolve().parent
EL = STT / "data" / "eleven"
FLOW_ID = "mNDKLqJzODQWAU2E4xF0"
MODEL = "eleven_multilingual_v2"


def plan() -> dict[str, dict]:
    return {b["batch"]: b for b in json.loads((EL / "plan.json").read_text())}


def jobs() -> dict[str, dict]:
    out: dict[str, dict] = {}
    p = EL / "jobs.jsonl"
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                j = json.loads(line)
                out.setdefault(j["batch"], {}).update(j)
    return out


def split_done() -> dict[str, bool]:
    p = EL / "split_log.jsonl"
    res: dict[str, bool] = {}
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                j = json.loads(line)
                res[j["key"]] = j["ok"]
    return res


def check(max_wer: float) -> int:
    """Transcribe 4 segments per kept take with base.en; a take whose mean WER is above max_wer is
    marked bad in split_log (its segments are then ignored by training)."""
    import logging

    import numpy as np
    from faster_whisper import WhisperModel
    sys.path.insert(0, str(STT))
    from eval_wer import edits, normalize
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    model = WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=4)
    man = [json.loads(l) for l in (EL / "segments.jsonl").read_text().splitlines() if l.strip()]
    by_key: dict[str, list[dict]] = {}
    for r in man:
        by_key.setdefault(r["key"], []).append(r)
    bad = []
    with (EL / "check.jsonl").open("w") as out:
        for key, rows in sorted(by_key.items()):
            if not split_done().get(key):
                continue
            z = np.load(EL / "seg" / f"{key}.npz")
            sample = rows[:: max(1, len(rows) // 4)][:4]
            ws = []
            for r in sample:
                a = z[str(r["idx"])].astype(np.float32) / 32768
                segs, _ = model.transcribe(a, language="en", beam_size=1, without_timestamps=True)
                hyp = " ".join(s.text for s in segs)
                ref = normalize(r["text"]).split()
                ws.append(edits(ref, normalize(hyp).split()) / max(1, len(ref)))
            w = float(np.mean(ws))
            out.write(json.dumps({"key": key, "wer": round(w, 3)}) + "\n")
            if w > max_wer:
                bad.append(key)
                with (EL / "split_log.jsonl").open("a") as f:
                    f.write(json.dumps({"key": key, "ok": False, "reason": f"check wer {w:.2f}"}) + "\n")
    print(f"checked {len(by_key)} takes, marked bad: {bad}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("prompt")
    p.add_argument("batch")
    p.add_argument("--force", action="store_true")
    r = sub.add_parser("record")
    r.add_argument("batch")
    r.add_argument("gen_ids", nargs="+")
    r.add_argument("--credits", type=float, default=None)
    i = sub.add_parser("ingest")
    i.add_argument("batch")
    i.add_argument("take", type=int)
    i.add_argument("url")
    sub.add_parser("resplit")
    c = sub.add_parser("check")
    c.add_argument("--max-wer", type=float, default=0.35)
    args = ap.parse_args()
    pl, jb, sd = plan(), jobs(), split_done()

    if args.cmd == "status":
        for b in pl:
            takes = pl[b]["takes"]
            keys = [f"{b}_{t}" for t in range(takes)]
            state = ("done" if all(k in sd for k in keys) else "started" if b in jb else "todo")
            extra = " ".join(f"{k}={'ok' if sd.get(k) else 'drop'}" for k in keys if k in sd)
            print(f"{b}\t{state}\t{pl[b]['voice']}\t{extra}")
        return 0
    if args.cmd == "resplit":  # retry every dropped take with the current splitter (no regeneration)
        for key, ok in sd.items():
            if ok:
                continue
            batch, take = key.rsplit("_", 1)
            subprocess.call([sys.executable, str(STT / "eleven_split.py"), "--batch", batch, "--take", take,
                             "--audio", str(EL / "raw" / f"{key}.mp3")])
        return 0
    if args.cmd == "check":  # catch takes whose audio does not match the batch text
        return check(args.max_wer)
    b = pl[args.batch]
    if args.cmd == "prompt":
        if args.batch in jb and not args.force:
            print(f"REFUSED: {args.batch} was already generated ({jb[args.batch].get('gen_ids')}). Do not generate it again.")
            return 2
        print(f"flow_id: {FLOW_ID}\nmodel_id: {b.get('model', MODEL)}\nvoice_id: {b['voice_id']}\ngenerations_count: {b['takes']}\n"
              f"prompt (copy exactly, between the markers):\n<<<\n{b['prompt']}\n>>>")
        return 0
    if args.cmd == "record":
        with (EL / "jobs.jsonl").open("a") as f:
            f.write(json.dumps({"batch": args.batch, "gen_ids": args.gen_ids, "credits": args.credits,
                                "chars": len(b["prompt"]), "voice": b["voice"]}) + "\n")
        print(f"recorded {args.batch}")
        return 0
    if args.cmd == "ingest":
        raw = EL / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        dst = raw / f"{args.batch}_{args.take}.mp3"
        if not dst.exists():
            with urllib.request.urlopen(args.url, timeout=120) as resp:
                dst.write_bytes(resp.read())
        key = f"{args.batch}_{args.take}"
        if key in sd:
            print(f"{key}: already split ({'ok' if sd[key] else 'dropped'})")
            return 0
        return subprocess.call([sys.executable, str(STT / "eleven_split.py"), "--batch", args.batch,
                                "--take", str(args.take), "--audio", str(dst)])
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
