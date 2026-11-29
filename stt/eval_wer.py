"""Normalized WER, digit-code accuracy and CPU latency for a faster-whisper model on the eval sets.

    stt/.venv/bin/python stt/eval_wer.py --model base.en --name stock
    stt/.venv/bin/python stt/eval_wer.py --model base.en --name stock+prompt --prompt initial
    stt/.venv/bin/python stt/eval_wer.py --model stt/models/ft-base-v1 --name ft-base-v1

Decoding matches the live path (server/stt.py): language en, beam 1, temperature 0, no
timestamps, no previous-text conditioning, no VAD, the same no-speech segment filter, int8 on
4 CPU threads. --beam 5 adds the benchmark's beam width.

WER uses whisper's EnglishTextNormalizer on both sides ("thirty thousand euros" == "€30,000",
"four eight two nine" == "4829"), pooled over the set (total edits / total reference words).
Metrics go to stt/results/<name>.json (committed, no text). Hypotheses go to
stt/data/eval_out/ (gitignored), because they contain held-out benchmark text.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_channel as bc  # noqa: E402
import critical  # noqa: E402

log = logging.getLogger("eval_wer")
STT = Path(__file__).resolve().parent
EVAL = STT / "data" / "eval"
HYP_DIR = STT / "data" / "eval_out"
RESULTS = STT / "results"

DEFAULT_SETS = ("bench_turns,bench_calls,bench_clean,digits,eleven_eval,eleven_eval_phone,libri_clean,"
                "libri_clean_phone,vox_german,vox_german_phone,vox_accented,vox_accented_phone")

# Domain words for the stock model's decoder prompt (picked from the scam domain, not from the
# benchmark's failures): German banks, authorities, codes, remote-access tools, family words.
INITIAL_PROMPT = ("Phone call. Sparkasse, Commerzbank, Deutsche Bank, Volksbank, Postbank, Europol, "
                  "police, Charité hospital, TAN, photoTAN, PIN, AnyDesk, Oma, Opa. "
                  "The code is 4829. That's €5,000.")
HOTWORDS = ("Sparkasse Commerzbank Deutsche Bank Volksbank Postbank Europol Charité TAN photoTAN PIN "
            "AnyDesk Oma Opa euros")

# Same filters as server/stt.py
HALLUCINATIONS = {"", "you", "thank you", "thank you.", "thanks for watching!", "thanks for watching.",
                  "bye.", "bye", ".", "...", "okay.", "so"}

_norm = None


_DIGIT_RUN = re.compile(r"\b\d+(?: \d+)+\b")
# code-like digit strings: "1-1-6-1", "4 8 2 9", "0018" (not "30,000" or "2.50")
_CODEISH = re.compile(r"(?<![\d,.])(?:\d(?:[- ]\d)+|0\d+)(?![\d,])")
_PLACEHOLDER = re.compile(r"\bzq([a-j]+)\b")


def normalize(s: str) -> str:
    """Whisper's English normalizer, with codes kept as one digit string: "4-8-2-9", "4 8 2 9",
    "four eight two nine" and "4829" all become "4829". Code-like digit strings are hidden behind a
    letter placeholder during normalization, because the normalizer turns "1-1-6-1" into
    "one one 6 one" and "0018" into "18". Adjacent digit tokens are joined afterwards."""
    global _norm
    if _norm is None:
        from whisper_normalizer.english import EnglishTextNormalizer
        _norm = EnglishTextNormalizer()
    s = _CODEISH.sub(lambda m: " zq" + "".join(chr(97 + int(c)) for c in m.group(0) if c.isdigit()) + " ", s)
    out = _norm(s)
    out = _PLACEHOLDER.sub(lambda m: "".join(str(ord(c) - 97) for c in m.group(1)), out)
    return _DIGIT_RUN.sub(lambda m: m.group(0).replace(" ", ""), out)


_W2D = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
        "seven": "7", "eight": "8", "nine": "9"}


def digits_of(s: str) -> str:
    """Every digit the text says, in order, read straight from the raw text (digits, digit words,
    "oh", "double four"), without the normalizer, which drops leading zeros."""
    toks = re.findall(r"[a-z]+|\d+", s.lower())
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t.isdigit():
            out.append(t)
        elif t == "double" and i + 1 < len(toks) and (toks[i + 1] in _W2D or toks[i + 1].isdigit()):
            d = _W2D.get(toks[i + 1], toks[i + 1])
            out.append(d * 2)
            i += 1
        elif t in _W2D:
            out.append(_W2D[t])
        i += 1
    return "".join(out)


def edits(r: list[str], h: list[str]) -> int:
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)]


def load_set(name: str) -> tuple[list[dict], dict[str, np.ndarray]]:
    meta = [json.loads(l) for l in (EVAL / f"{name}.jsonl").read_text().splitlines() if l.strip()]
    with np.load(EVAL / f"{name}.npz") as z:
        audio = {k: z[k].astype(np.float32) / 32768.0 for k in z.files}
    return meta, audio


def make_decoder(model, beam: int, prompt: str, bench_decode: bool):
    kw = dict(language="en", beam_size=beam, condition_on_previous_text=False,
              without_timestamps=True, vad_filter=False)
    if not bench_decode:
        kw.update(best_of=1, temperature=0.0)
    if prompt in ("initial", "both"):
        kw["initial_prompt"] = INITIAL_PROMPT
    if prompt in ("hotwords", "both"):
        kw["hotwords"] = HOTWORDS

    def run(audio: np.ndarray) -> str:
        segments, _ = model.transcribe(audio, **kw)
        parts = []
        for seg in segments:
            if not bench_decode and seg.no_speech_prob > 0.6 and seg.avg_logprob < -1.0:
                continue
            parts.append(seg.text.strip())
        text = " ".join(p for p in parts if p).strip()
        if not bench_decode and text.lower().strip() in HALLUCINATIONS:
            return ""
        return text

    return run


def eval_set(run, name: str) -> tuple[dict, list[dict]]:
    meta, audio = load_set(name)
    tot_e = tot_n = 0
    per, lat, durs, rows = [], [], [], []
    code_ok = code_n = 0
    crit_said = crit_hit = 0
    for m in meta:
        a = audio[m["id"]]
        t0 = time.perf_counter()
        hyp = run(a)
        dt = time.perf_counter() - t0
        r, h = normalize(m["ref"]).split(), normalize(hyp).split()
        e = edits(r, h)
        tot_e += e
        tot_n += len(r)
        per.append(e / max(1, len(r)))
        lat.append(dt)
        durs.append(len(a) / 16000)
        cs, ch, cm = critical.score(" ".join(r), " ".join(h), normalize)
        crit_said, crit_hit = crit_said + cs, crit_hit + ch
        row = {"id": m["id"], "ref": m["ref"], "hyp": hyp, "wer": round(e / max(1, len(r)), 3),
               "crit": [cs, ch], "crit_miss": cm,
               "bench_wer": round(bc.bench_wer(m["ref"], hyp), 3), "latency_s": round(dt, 3),
               "voice": m.get("voice"), "kind": m.get("kind")}
        if "code" in m:
            code_n += 1
            ok = m["code"] in digits_of(hyp)
            code_ok += ok
            row["code_ok"] = ok
        rows.append(row)
    lat_a = np.array(lat)
    res = {
        "n": len(meta), "wer": round(tot_e / max(1, tot_n), 4),
        "mean_utt_wer": round(float(np.mean(per)), 4), "median_utt_wer": round(float(np.median(per)), 4),
        "bench_wer_mean": round(float(np.mean([r["bench_wer"] for r in rows])), 4),
        "utt_with_errors": int(sum(p > 0 for p in per)),
        "latency_p50_s": round(float(np.percentile(lat_a, 50)), 3),
        "latency_p95_s": round(float(np.percentile(lat_a, 95)), 3),
        "audio_mean_s": round(float(np.mean(durs)), 2),
        "rtf": round(float(lat_a.sum() / sum(durs)), 4),
    }
    if code_n:
        res["code_acc"] = round(code_ok / code_n, 4)
    res["crit_said"], res["crit_recall"] = crit_said, round(crit_hit / max(1, crit_said), 4)
    return res, rows


def rescore(name: str) -> None:
    """Recompute WER/code metrics of results/<name>.json from its saved hypotheses (no decoding).
    Latency and audio-length fields are kept as measured."""
    path = RESULTS / f"{name}.json"
    out = json.loads(path.read_text())
    for set_name, res in out["sets"].items():
        hyp_file = HYP_DIR / f"{name}__{set_name}.jsonl"
        if not hyp_file.exists():
            continue
        rows = [json.loads(l) for l in hyp_file.read_text().splitlines() if l.strip()]
        meta = {m["id"]: m for m in (json.loads(l) for l in (EVAL / f"{set_name}.jsonl").read_text().splitlines() if l.strip())}
        tot_e = tot_n = 0
        per, ok, n_code = [], 0, 0
        crit_said = crit_hit = 0
        for r in rows:
            ref, hyp = normalize(r["ref"]).split(), normalize(r["hyp"]).split()
            e = edits(ref, hyp)
            cs, ch, cm = critical.score(" ".join(ref), " ".join(hyp), normalize)
            crit_said, crit_hit = crit_said + cs, crit_hit + ch
            r["crit"], r["crit_miss"] = [cs, ch], cm
            tot_e, tot_n = tot_e + e, tot_n + len(ref)
            per.append(e / max(1, len(ref)))
            r["wer"] = round(e / max(1, len(ref)), 3)
            code = meta.get(r["id"], {}).get("code")
            if code:
                n_code += 1
                r["code_ok"] = code in digits_of(r["hyp"])
                ok += r["code_ok"]
        res.update({"wer": round(tot_e / max(1, tot_n), 4), "mean_utt_wer": round(float(np.mean(per)), 4),
                    "median_utt_wer": round(float(np.median(per)), 4), "utt_with_errors": int(sum(p > 0 for p in per))})
        if n_code:
            res["code_acc"] = round(ok / n_code, 4)
        res["crit_said"], res["crit_recall"] = crit_said, round(crit_hit / max(1, crit_said), 4)
        hyp_file.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    out["rescored"] = True
    path.write_text(json.dumps(out, indent=1) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="base.en", help="faster-whisper name or CTranslate2 model dir")
    ap.add_argument("--name", required=True)
    ap.add_argument("--beam", type=int, default=1)
    ap.add_argument("--prompt", choices=["none", "initial", "hotwords", "both"], default="none")
    ap.add_argument("--bench-decode", action="store_true",
                    help="decode exactly like eval/stt_pipeline.py (beam 5, temperature fallback, no filters)")
    ap.add_argument("--sets", default=DEFAULT_SETS)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--compute-type", default="int8")
    ap.add_argument("--device", default="cpu", help="cpu (live path today) or mps (Apple GPU, float16)")
    ap.add_argument("--rescore", action="store_true", help="only recompute metrics from saved hypotheses")
    args = ap.parse_args()
    if args.rescore:
        rescore(args.name)
        return 0
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("faster_whisper", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    from faster_whisper import WhisperModel

    t0 = time.perf_counter()
    model = WhisperModel(args.model, device=args.device, compute_type=args.compute_type,
                         cpu_threads=args.threads, num_workers=1)
    run = make_decoder(model, 5 if args.bench_decode else args.beam, args.prompt, args.bench_decode)
    run(np.zeros(8000, dtype=np.float32))  # warm-up
    log.info("loaded %s in %.1fs", args.model, time.perf_counter() - t0)

    out = {"name": args.name, "model": args.model, "device": args.device, "beam": 5 if args.bench_decode else args.beam,
           "prompt": args.prompt, "bench_decode": args.bench_decode, "compute_type": args.compute_type,
           "threads": args.threads, "sets": {}}
    HYP_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    for name in [s.strip() for s in args.sets.split(",") if s.strip()]:
        if not (EVAL / f"{name}.npz").exists():
            log.warning("skip %s (not rendered)", name)
            continue
        res, rows = eval_set(run, name)
        out["sets"][name] = res
        (HYP_DIR / f"{args.name}__{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        log.info("%-12s n=%3d WER %.3f crit %.3f (mean %.3f, bench-style %.3f)%s  p50 %.2fs p95 %.2fs",
                 name, res["n"], res["wer"], res["crit_recall"], res["mean_utt_wer"], res["bench_wer_mean"],
                 f"  codes {res['code_acc']:.1%}" if "code_acc" in res else "",
                 res["latency_p50_s"], res["latency_p95_s"])
    (RESULTS / f"{args.name}.json").write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
