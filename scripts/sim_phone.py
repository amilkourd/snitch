"""Play the phone app against the laptop server, with canned scores, so /phone can be tested
without a phone (docs/CONTRACT.md, "Phone app").

The fake app connects to /phone with PHONE_TOKEN (Authorization: Bearer, read from the env or
.env), runs the same 600 ms endpointing as the server on the caller audio it receives, and
answers each caller turn with canned tactic scores after a simulated on-device delay. It prints
the risk and action events the server sends back.

    ENABLE_SIM=1 uvicorn server.main:app --port 8000          # ANALYSIS_MODE=auto or phone
    python scripts/sim_phone.py                               # fake_police: makes its own sim call
    python scripts/sim_phone.py --scenario bank
    python scripts/sim_phone.py --silent-after 2              # app goes quiet: the laptop takes over
    python scripts/sim_phone.py --listen                      # app only, for sim_audio.py or a real call

Without --listen the script is also the caller: it starts a sim call and speaks each line with
/sim/say (macOS `say` on the server), so the audio reaches the app exactly like Vonage audio.
Canned scores: scripts/sim_scenarios.py PHONE_SCORES, else the rules tagger on the line's text.
Audio stays in memory; nothing is written to disk. The token is never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT))
from sim_scenarios import PHONE_SCORES, SCENARIOS, load_lines  # noqa: E402

from server.stt import Endpointer  # noqa: E402
from server.tagger import TACTICS, RulesTagger  # noqa: E402

LEVEL_ICON = {"green": "GREEN ", "orange": "ORANGE", "red": "RED   "}


def phone_token() -> str:
    return os.getenv("PHONE_TOKEN") or (dotenv_values(ROOT / ".env").get("PHONE_TOKEN") or "")


def canned_scores(lines: list[str], scenario: str | None) -> list[dict[str, float]]:
    canned = PHONE_SCORES.get(scenario or "", [])
    rules = RulesTagger()
    out = []
    for i, line in enumerate(lines):
        raw = canned[i] if i < len(canned) else rules.scores(line)
        out.append({t: float(raw.get(t, 0.0)) for t in TACTICS})
    return out


class FakeApp:
    def __init__(self, ws, lines: list[str], scores: list[dict[str, float]], args: argparse.Namespace) -> None:
        self.ws = ws
        self.lines, self.scores, self.args = lines, scores, args
        self.endpointer = Endpointer()
        self.active: str | None = None  # the call this app analyses (gets its audio)
        self.own_call: str | None = None
        self.speaking: int | None = None  # caller mode: index of the line being spoken
        self.answered_lines: set[int] = set()
        self.next_line = 0  # listen mode: lines are answered in order
        self.answers = 0
        self.frames = 0
        self.levels: list[str] = []
        self.red_turn: int | None = None
        self.analysers: list[tuple[str, str]] = []
        self.sent: dict[str, float] = {}  # call -> monotonic time the last turn was sent
        self.closed_at: dict[str, float] = {}
        self.round_trips: list[float] = []
        self.ended = asyncio.Event()

    async def run(self) -> None:
        async for msg in self.ws:
            if isinstance(msg, bytes):
                self.on_audio(msg)
            else:
                await self.on_event(json.loads(msg))

    async def on_event(self, ev: dict) -> None:
        kind, cid = ev.get("type"), ev.get("call_id")
        if kind == "call_start":
            print(f"  CALL  {cid} started, analysed on the {ev['analyser']}")
            self.analysers.append((ev["analyser"], "call start"))
            if ev["analyser"] == "phone":
                self.active, self.endpointer = cid, Endpointer()
        elif kind == "risk":
            r = ev["risk"]
            self.levels.append(r["level"])
            if r["level"] == "red" and self.red_turn is None:
                self.red_turn = ev.get("turn")
            back = ""
            if cid in self.sent:
                rt = (time.monotonic() - self.sent.pop(cid)) * 1000
                self.round_trips.append(rt)
                since = (time.monotonic() - self.closed_at.pop(cid, time.monotonic())) * 1000 + 600
                back = f"   (risk back {rt:.0f} ms after the turn, {since:.0f} ms after speech end)"
            print(f"  RISK  turn {ev.get('turn')}: {LEVEL_ICON[r['level']]} {r['score']:.2f}  {r['reason']}{back}")
        elif kind == "action":
            print(f"  ACTION {ev['action']}" + (f" ({ev['level']})" if ev.get("level") else "") + f": {ev.get('detail', '')}")
        elif kind == "analyser":
            print(f"  ANALYSER now the {ev['analyser']}: {ev.get('reason', '')}")
            self.analysers.append((ev["analyser"], ev.get("reason", "")))
            if ev["analyser"] != "phone" and cid == self.active:
                self.active = None
        elif kind == "call_end":
            print(f"  CALL  {cid} ended: {ev.get('reason', '')}")
            if cid == self.active:
                self.active = None
            if self.args.listen or cid == self.own_call:
                self.ended.set()
        elif kind == "error":
            print(f"  ERROR from the server: {ev.get('detail')}")

    def on_audio(self, frame: bytes) -> None:
        if self.active is None:
            return
        self.frames += 1
        for seg in self.endpointer.feed(frame):
            asyncio.get_running_loop().create_task(self.answer(self.active, seg.ended_at))

    def _line_for_segment(self) -> int | None:
        if self.args.listen:
            if self.next_line >= len(self.lines):
                return None
            self.next_line += 1
            return self.next_line - 1
        i = self.speaking
        if i is None or i in self.answered_lines:
            return None  # a second segment of the same line (a pause mid-sentence)
        return i

    async def answer(self, cid: str, closed_at: float) -> None:
        if self.args.silent_after is not None and self.answers >= self.args.silent_after:
            print("  APP   (stays silent on purpose)")
            return
        i = self._line_for_segment()
        await asyncio.sleep(self.args.delay_ms / 1000)  # simulated on-device whisper + tagger
        if i is None:
            await self.ws.send(json.dumps({"type": "skip", "call_id": cid}))
            return
        self.answered_lines.add(i)
        self.answers += 1
        self.sent[cid], self.closed_at[cid] = time.monotonic(), closed_at
        on = [f"{t}={p:.2f}" for t, p in self.scores[i].items() if p >= 0.05]
        print(f"  APP   turn for line {i + 1}: {', '.join(on) or 'no tactic'}")
        await self.ws.send(json.dumps({
            "type": "turn", "call_id": cid, "text": self.lines[i], "scores": self.scores[i],
            "stt_ms": round(self.args.delay_ms * 0.7), "tagger_ms": round(self.args.delay_ms * 0.3),
        }))


async def be_the_caller(app: FakeApp, args: argparse.Namespace) -> None:
    async with httpx.AsyncClient(base_url=args.base_url, timeout=15) as http:
        r = await http.post("/sim/call")
        if r.status_code == 404:
            raise SystemExit("the server has no /sim routes: start it with ENABLE_SIM=1")
        r.raise_for_status()
        app.own_call = r.json()["call_id"]
        await asyncio.sleep(0.3)  # call_start reaches the app first
        for i, line in enumerate(app.lines):
            app.speaking = i
            r = await http.post("/sim/say", json={"text": line, "call_id": app.own_call, "voice": args.voice})
            if r.status_code == 501:
                raise SystemExit("the server has no macOS `say`; use --listen with sim_audio.py instead")
            r.raise_for_status()
            audio_s = r.json()["audio_s"]
            print(f"> caller says ({audio_s:.1f}s): {line}")
            await asyncio.sleep(audio_s + args.pause)
        await asyncio.sleep(args.tail)
        await http.post("/sim/end", json={"call_id": app.own_call})


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", default="fake_police", choices=sorted(SCENARIOS))
    ap.add_argument("--file", help="JSON call script instead of a built-in scenario (rules-tagger scores)")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--listen", action="store_true", help="app only: answer the next call, then exit")
    ap.add_argument("--silent-after", type=int, default=None, help="stop answering after N turns")
    ap.add_argument("--delay-ms", type=float, default=400.0, help="simulated on-device STT + tagger time")
    ap.add_argument("--voice", default="", help="say voice for the caller, e.g. Daniel")
    ap.add_argument("--pause", type=float, default=0.6, help="extra seconds between caller lines")
    ap.add_argument("--tail", type=float, default=2.0, help="seconds to wait after the last line")
    args = ap.parse_args()

    lines = load_lines(None if args.file else args.scenario, args.file)
    scores = canned_scores(lines, None if args.file else args.scenario)
    token = phone_token()
    url = args.base_url.replace("http", "ws", 1).rstrip("/") + "/phone"
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with connect(url, additional_headers=headers, max_size=None, open_timeout=10) as ws:
            hello = json.loads(await ws.recv())
            if hello.get("type") != "hello":
                print(f"unexpected first message: {hello}")
                return 1
            print(f"connected to {url} as the phone app: ANALYSIS_MODE={hello['analysis_mode']}, "
                  f"answer timeout {hello['answer_timeout_s']} s, token {'sent' if token else 'none'}")
            app = FakeApp(ws, lines, scores, args)
            reader = asyncio.create_task(app.run())
            if not args.listen:
                caller = asyncio.create_task(be_the_caller(app, args))
                done, _ = await asyncio.wait({caller, reader}, return_when=asyncio.FIRST_COMPLETED)
                if caller in done:
                    caller.result()  # re-raise caller errors
            else:
                print("waiting for a call (sim_audio.py or a real call)…")
            await asyncio.wait({asyncio.ensure_future(app.ended.wait()), reader}, timeout=None if args.listen else 15,
                               return_when=asyncio.FIRST_COMPLETED)
            reader.cancel()
    except ConnectionClosed as exc:
        print(f"the server closed /phone ({exc.rcvd.code if exc.rcvd else '?'}): wrong or missing PHONE_TOKEN?")
        return 1
    except OSError as exc:
        print(f"cannot reach {url}: {exc}")
        return 1

    print("\nsummary")
    print(f"  audio frames received: {app.frames}  turns answered: {app.answers}")
    print(f"  levels: {' -> '.join(app.levels) or '-'}")
    print(f"  analyser: {' -> '.join(f'{a} ({why})' for a, why in app.analysers) or '-'}")
    if app.round_trips:
        rts = sorted(app.round_trips)
        print(f"  turn -> risk back: median {rts[len(rts) // 2]:.0f} ms, max {rts[-1]:.0f} ms")
    if app.red_turn is not None:
        print(f"  REACHED RED at turn {app.red_turn}")
    else:
        print("  never red")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
