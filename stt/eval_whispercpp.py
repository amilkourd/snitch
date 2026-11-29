"""Score a whisper.cpp (ggml) phone build on the eval sets, the way a phone app would run it:
whisper.cpp greedy decoding, temperature 0 (no fallback), no timestamps, English.

    stt/.venv/bin/python stt/eval_whispercpp.py --ggml stt/models/phone/ft-small-v1/ggml-ft-small-v1-q5_0.bin \\
        --name phone-ft-small-v1-q5 [--threads 4] [--sets bench_turns,digits]

If `<model>-encoder.mlmodelc` sits next to the ggml file (whisper.cpp built with WHISPER_COREML),
the encoder runs on Core ML / the Neural Engine, as on an iPhone. Runs whisper.cpp's own HTTP
server on 127.0.0.1:8091 so the model loads once; latency = one request per turn.
Metrics use eval_wer.py's scoring (WER, critical-word recall, codes) via its rescore().
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import subprocess
import sys
import time
import urllib.request
import uuid
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_wer  # noqa: E402

STT = Path(__file__).resolve().parent
SERVER = STT / "data" / "tools" / "whisper.cpp" / "build" / "bin" / "whisper-server"  # built with WHISPER_COREML
SERVER_CPU = STT / "data" / "tools" / "whisper.cpp" / "build-cpu" / "bin" / "whisper-server"  # CPU only
import os

PORT = int(os.environ.get("WHISPERCPP_PORT", "8091"))  # never 8000-8002 (backend and tagger servers)
log = logging.getLogger("eval_whispercpp")


def wav_bytes(a: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def post(data: bytes) -> str:
    boundary = uuid.uuid4().hex
    fields = {"response_format": "json", "temperature": "0.0", "temperature_inc": "0.0"}
    body = b""
    for k, v in fields.items():
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"t.wav\"\r\n"
             "Content-Type: audio/wav\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/inference", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode()).get("text", "").strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ggml", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--sets", default=eval_wer.DEFAULT_SETS + ",bench_calls_v2")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--no-coreml", action="store_true", help="hide the Core ML encoder (CPU-only, like Android)")
    ap.add_argument("--limit", type=int, default=0, help="only the first N turns per set (latency runs)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    model = Path(args.ggml).resolve()
    enc = model.with_name(model.name.replace(".bin", "").rsplit("-q", 1)[0] + "-encoder.mlmodelc")
    hidden = None  # the CPU-only build never looks for the Core ML encoder
    cmd = [str(SERVER_CPU if args.no_coreml else SERVER), "-m", str(model), "-t", str(args.threads), "-l", "en", "-bo", "1", "-nf", "-nt",
           "--port", str(PORT), "--host", "127.0.0.1"]

    def start():
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(240):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2)
                break
            except Exception:  # noqa: BLE001
                if p.poll() is not None:
                    raise SystemExit("whisper-server exited")
                time.sleep(0.5)
        post(wav_bytes(np.zeros(8000)))  # warm-up (Core ML compiles on first use)
        return p

    srv = start()
    restarts = 0
    try:
        out = {"name": args.name, "model": str(model), "runtime": "whisper.cpp " + ("cpu" if args.no_coreml or not enc.exists() else "coreml-encoder"),
               "threads": args.threads, "beam": 1, "sets": {}}
        for set_name in [s for s in args.sets.split(",") if s]:
            if not (eval_wer.EVAL / f"{set_name}.npz").exists():
                continue
            meta, audio = eval_wer.load_set(set_name)
            if args.limit:
                meta = meta[: args.limit]
            rows, lat, durs = [], [], []
            for m in meta:
                a = audio[m["id"]]
                t0 = time.perf_counter()
                try:
                    hyp = post(wav_bytes(a))
                except Exception as e:  # noqa: BLE001  (a hung decode: count the turn as empty)
                    log.warning("%s: request failed (%s), restarting whisper-server", m["id"], type(e).__name__)
                    hyp = ""
                    srv.kill()
                    srv.wait()
                    srv = start()
                    restarts += 1
                lat.append(time.perf_counter() - t0)
                durs.append(len(a) / 16000)
                rows.append({"id": m["id"], "ref": m["ref"], "hyp": hyp, "latency_s": round(lat[-1], 3),
                             "voice": m.get("voice"), "kind": m.get("kind")})
            (eval_wer.HYP_DIR / f"{args.name}__{set_name}.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            la = np.array(lat)
            out["sets"][set_name] = {"n": len(rows), "latency_p50_s": round(float(np.percentile(la, 50)), 3),
                                     "latency_p95_s": round(float(np.percentile(la, 95)), 3),
                                     "audio_mean_s": round(float(np.mean(durs)), 2),
                                     "rtf": round(float(la.sum() / sum(durs)), 4), "bench_wer_mean": 0.0}
            log.info("%s: %d turns, p50 %.2fs", set_name, len(rows), out["sets"][set_name]["latency_p50_s"])
        out["server_restarts"] = restarts
        (eval_wer.RESULTS / f"{args.name}.json").write_text(json.dumps(out, indent=1) + "\n")
        eval_wer.rescore(args.name)
        res = json.loads((eval_wer.RESULTS / f"{args.name}.json").read_text())
        for k, v in res["sets"].items():
            log.info("%-18s WER %.3f crit %.3f%s p50 %.2fs", k, v["wer"], v["crit_recall"],
                     f" codes {v['code_acc']:.1%}" if "code_acc" in v else "", v["latency_p50_s"])
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except subprocess.TimeoutExpired:
            srv.kill()
        if hidden is not None:
            hidden.rename(enc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
