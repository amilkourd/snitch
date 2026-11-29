"""Play Vonage's role against the Cloudflare hub: open a sim call, stream a fixture WAV (16 kHz mono
PCM) to /audio in real time, and print what the hub decides (levels, warnings, actions) from /ui.
The phone app, connected to the same hub, does the speech-to-text and tagging. No transcript text
is printed.

    uv run --with websockets python mobile/cloud-relay/test/sim_call.py \
        --base https://snitch-relay.<account>.workers.dev --ui-token-file /path/to/ui_token \
        --wav mobile/fixtures/scam_police_bail.wav
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import urllib.request
import wave

import websockets

FRAME = 640  # 20 ms of 16 kHz 16-bit mono
UA = "snitch-sim/1.0"  # Cloudflare refuses the default Python-urllib user agent (error 1010)


def post(url: str, token: str, body: dict) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {token}", "User-Agent": UA})
    return json.load(urllib.request.urlopen(req, timeout=10))


async def watch_ui(ws_url: str, token: str, call_id: str, done: asyncio.Event, t0: float) -> None:
    async with websockets.connect(ws_url) as ws:
        await ws.send(json.dumps({"type": "auth", "token": token}))
        async for raw in ws:
            ev = json.loads(raw)
            if ev.get("call_id") not in (None, call_id):
                continue
            t = f"{time.monotonic() - t0:6.1f}s"
            kind = ev.get("type")
            if kind == "turn":
                r = ev["risk"]
                print(f"{t} TURN {ev['turn']}: {','.join(ev['tags']):45s} {r['level']:6s} {r['score']:.2f} "
                      f"stt {ev.get('stt_ms', 0):.0f} ms tagger {ev.get('latency_ms', 0):.0f} ms | {r['reason']}")
            elif kind == "action":
                print(f"{t} ACTION {ev['action']} via={ev.get('via', '-')}")
            elif kind in ("analyser", "phone"):
                print(f"{t} {kind.upper()} {ev.get('analyser', '')} {ev.get('reason', ev.get('connected', ''))}")
            elif kind == "call":
                print(f"{t} CALL {ev['status']} {ev.get('detail', '')}")
                if ev["status"] == "ended":
                    done.set()
                    return


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--ui-token-file", required=True)
    ap.add_argument("--wav", required=True)
    args = ap.parse_args()
    token = open(args.ui_token_file).read().strip()
    base = args.base.rstrip("/")
    ws_base = base.replace("https://", "wss://").replace("http://", "ws://")

    with wave.open(args.wav) as w:
        assert w.getframerate() == 16000 and w.getsampwidth() == 2 and w.getnchannels() == 1
        pcm = w.readframes(w.getnframes())

    call = post(f"{base}/sim/call", token, {})
    print(f"sim call {call['call_id']}, phone connected: {call['phone_connected']}")
    audio_url = ws_base + call["audio_url"][call["audio_url"].index("/audio"):]
    done = asyncio.Event()
    t0 = time.monotonic()
    ui = asyncio.create_task(watch_ui(f"{ws_base}/ui", token, call["call_id"], done, t0))
    await asyncio.sleep(1.0)
    async with websockets.connect(audio_url, max_size=None) as audio:
        start = time.monotonic()
        for i, off in enumerate(range(0, len(pcm), FRAME)):
            await audio.send(pcm[off: off + FRAME])
            delay = start + (i + 1) * 0.02 - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
    print(f"{time.monotonic() - t0:6.1f}s audio sent ({len(pcm) / 32000:.1f} s)")
    try:
        await asyncio.wait_for(done.wait(), timeout=30)
    except asyncio.TimeoutError:
        post(f"{base}/sim/end", token, {"call_id": call["call_id"]})
    ui.cancel()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
