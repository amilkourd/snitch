#!/usr/bin/env python3
"""Stream a synthetic caller through the real audio path: macOS `say` renders each line to
16 kHz 16-bit PCM, which goes to /audio as 640-byte frames in real time, exactly like the
Vonage websocket leg. Whisper, the endpointer, the tagger, risk and warnings all run as in a
real call. Warnings the server streams back (local TTS) are counted.

Needs the server with ENABLE_SIM=1:
    ENABLE_SIM=1 uvicorn server.main:app --port 8000
    python scripts/sim_audio.py --scenario fake_police

The rendered audio is synthetic fixture audio; it is held in memory and the temp files `say`
needs are deleted at once.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from urllib.parse import urlencode, urlparse

import httpx
from websockets.asyncio.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sim_scenarios import SCENARIOS, load_lines, spoken_digits, wrong_code  # noqa: E402

FRAME = 640
GAP_S = 1.3  # silence between caller turns (> the server's 600 ms endpoint)


def say_pcm(text: str, voice: str, rate: int) -> bytes:
    if not shutil.which("say"):
        raise SystemExit("macOS `say` is required for sim_audio.py")
    tmp = tempfile.mkdtemp(prefix="snitch-sim-")
    try:
        out = Path(tmp) / "line.wav"
        cmd = ["say", "--file-format=WAVE", "--data-format=LEI16@16000", "-r", str(rate), "-o", str(out)]
        if voice:
            cmd += ["-v", voice]
        subprocess.run(cmd + [text], check=True, timeout=30, capture_output=True)
        with wave.open(str(out), "rb") as w:
            return w.readframes(w.getnframes())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def stream(ws, pcm: bytes) -> None:
    start = time.monotonic()
    for i, off in enumerate(range(0, len(pcm), FRAME)):
        frame = pcm[off: off + FRAME].ljust(FRAME, b"\x00")
        await ws.send(frame)
        delay = start + (i + 1) * 0.02 - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)


def fmt_event(ev: dict) -> str | None:
    kind = ev.get("type")
    if kind == "turn":
        r = ev["risk"]
        return (f"  TURN  {r['level']:<6} {r['score']:.2f}  {','.join(ev['tags']):<40} "
                f"stt {ev.get('stt_ms', 0):.0f}ms tag {ev['latency_ms']:.0f}ms e2e {ev.get('e2e_ms', 0):.0f}ms"
                f"  | {ev['text']}")
    if kind == "action":
        return f"  ACTION {ev['action']} via={ev.get('via', '-')}  {ev['detail']}"
    if kind == "risk":
        r = ev["risk"]
        return f"  RISK  {r['level']} {r['score']:.2f} ({r['reason']})"
    if kind == "call":
        return f"  CALL  {ev['status']} {ev.get('detail', '')}"
    return None


async def watch_ui(url: str, call_id_box: list[str], done: asyncio.Event, log: list[dict]) -> None:
    async with connect(url, max_size=2**20) as ws:
        async for raw in ws:
            ev = json.loads(raw)
            if call_id_box and ev.get("call_id") not in (None, call_id_box[0]):
                continue
            log.append(ev)
            line = fmt_event(ev)
            if line and ev.get("call_id") == (call_id_box[0] if call_id_box else None):
                print(line, flush=True)
            if ev.get("type") == "call" and ev.get("status") == "ended" and call_id_box \
                    and ev.get("call_id") == call_id_box[0]:
                done.set()
                return


async def run(args: argparse.Namespace) -> int:
    headers = {"x-ui-token": args.token} if args.token else {}
    lines = load_lines(None if args.file else args.scenario, args.file)
    base = urlparse(args.base_url)
    ws_base = ("wss" if base.scheme == "https" else "ws") + "://" + base.netloc
    ui_url = ws_base + "/ui" + (("?" + urlencode({"token": args.token})) if args.token else "")

    print(f"rendering {len(lines)} lines with say…", flush=True)
    rendered: dict[int, bytes] = {
        i: say_pcm(line, args.voice, args.rate)
        for i, line in enumerate(lines) if "{code}" not in line and "{wrong_code}" not in line
    }

    call_box: list[str] = []
    done = asyncio.Event()
    events: list[dict] = []
    async with httpx.AsyncClient(base_url=args.base_url, headers=headers, timeout=10.0) as http:
        ui_task = asyncio.create_task(watch_ui(ui_url, call_box, done, events))
        await asyncio.sleep(0.3)
        info = (await http.post("/sim/call", json={"from_number": "sim-audio"})).raise_for_status().json()
        call_box.append(info["call_id"])
        print(f"sim call {info['call_id']}", flush=True)

        received = 0

        async with connect(info["audio_url"], max_size=2**20) as audio:
            async def reader() -> None:
                nonlocal received
                try:
                    async for msg in audio:
                        if isinstance(msg, bytes):
                            received += len(msg)
                except Exception:
                    return

            rd = asyncio.create_task(reader())
            await audio.send(json.dumps({"event": "websocket:connected", "content-type": "audio/l16;rate=16000"}))
            await stream(audio, b"\x00" * (16000 * 2 // 2))  # 0.5 s of line silence
            for i, line in enumerate(lines):
                if i not in rendered:
                    otp = (await http.get(f"/sim/calls/{info['call_id']}/otp")).json()
                    code = otp.get("code")
                    line = line.replace("{code}", spoken_digits(code or "0000"))
                    line = line.replace("{wrong_code}", spoken_digits(wrong_code(code)))
                    pcm = say_pcm(line, args.voice, args.rate)
                else:
                    pcm = rendered[i]
                print(f"> caller says ({len(pcm) / 32000:.1f}s): {line}", flush=True)
                await stream(audio, pcm + b"\x00" * int(32000 * GAP_S))
                await stream(audio, b"\x00" * int(32000 * args.pause))
            await stream(audio, b"\x00" * int(32000 * args.tail))
            rd.cancel()
        try:
            await asyncio.wait_for(done.wait(), timeout=40)
        except asyncio.TimeoutError:
            print("call did not end in time", flush=True)
        ui_task.cancel()

    turns = [e for e in events if e.get("type") == "turn"]
    levels = [e["risk"]["level"] for e in turns]
    warnings = [e for e in events if e.get("action") == "warning_played"]
    print("\nsummary")
    print(f"  turns: {len(turns)}  levels: {' -> '.join(levels)}")
    print(f"  warnings: {[(w['level'], w.get('via')) for w in warnings]}")
    print(f"  warning audio received back: {received / 32000:.1f}s")
    if turns:
        e2e = sorted(t.get("e2e_ms", 0) for t in turns)
        print(f"  end of speech -> turn on screen: median {e2e[len(e2e) // 2]:.0f}ms, max {e2e[-1]:.0f}ms "
              f"(600 ms endpoint silence + STT + tagger)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", default="fake_police", choices=sorted(SCENARIOS))
    ap.add_argument("--file", help="JSON call script instead of a built-in scenario")
    ap.add_argument("--base-url", default=os.getenv("SNITCH_URL", "http://127.0.0.1:8000"))
    ap.add_argument("--token", default=os.getenv("UI_TOKEN", ""))
    ap.add_argument("--voice", default=os.getenv("SIM_VOICE", ""), help="say voice, e.g. Daniel")
    ap.add_argument("--rate", type=int, default=175, help="say words per minute")
    ap.add_argument("--pause", type=float, default=1.0, help="extra seconds after each turn")
    ap.add_argument("--tail", type=float, default=8.0, help="seconds to keep listening at the end")
    return asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
