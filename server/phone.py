"""The phone app's link (docs/CONTRACT.md, "Phone app"): /phone websocket protocol pieces.

The app runs speech-to-text and the tagger on Oma's phone. The server forwards the caller's PCM to
it, takes its per-turn scores into the RiskTracker, and sends back risk and action events.

server -> app   {"type":"hello", ...}                      once, after auth
                {"type":"call_start","call_id","analyser","sim","sample_rate"}
                binary frames: caller audio exactly as Vonage sends it (16 kHz 16-bit LE mono)
                {"type":"risk","call_id","turn","risk":{level,score,claim,reason,...}}
                {"type":"action", ...}                     the same events /ui gets
                {"type":"analyser","call_id","analyser","reason"}   who analyses changed
                {"type":"call_end","call_id","reason"}
                {"type":"error","detail"}                  a message from the app was refused
app -> server   {"type":"auth","token"}                    only if no Authorization header was sent
                {"type":"turn","call_id","text","scores":{10 tactics},"stt_ms","tagger_ms"}
                {"type":"skip","call_id"}                  optional: the app's VAD closed a segment
                                                           but it had no words (no fallback then)
                {"type":"hang_up","call_id"}               Oma pressed the button
                {"type":"ping"}                            -> {"type":"pong"}

Binary frames go only for the call the phone analyses (one call at a time). Text from the app is
kept in memory only, like the /ui turn event. The token is never logged.
"""

from __future__ import annotations

import asyncio
import logging
import math
import secrets
import time
from typing import Any, Protocol

from server.tagger import TACTICS

log = logging.getLogger(__name__)

PHONE_ANSWER_TIMEOUT_S = 5.0  # auto mode: a caller turn the app hasn't answered by then -> laptop
PHONE_QUEUE_MAX = 500  # outgoing messages (~10 s of audio frames); full = the app is stuck
PHONE_SEND_TIMEOUT_S = 2.0
AUTH_TIMEOUT_S = 5.0
MAX_TEXT = 2000
SAMPLE_RATE = 16000


class PhoneSocket(Protocol):
    async def send_json(self, data: Any) -> None: ...
    async def send_bytes(self, data: bytes) -> None: ...
    async def close(self, code: int = 1000) -> None: ...


class PhoneLink:
    """One connected phone app. Sends go through a bounded queue, so a slow or frozen app never
    blocks the call; when the queue overflows the link is marked stalled."""

    def __init__(self, ws: PhoneSocket, max_queue: int = PHONE_QUEUE_MAX) -> None:
        self.ws = ws
        self.queue: asyncio.Queue[bytes | dict[str, Any] | None] = asyncio.Queue(maxsize=max_queue)
        self.stalled = False
        self.closed = False
        self.connected_at = time.time()
        self.id = secrets.token_hex(3)
        self._sender: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._sender = asyncio.get_running_loop().create_task(self._run())

    @property
    def alive(self) -> bool:
        return not (self.closed or self.stalled)

    def _put(self, item: bytes | dict[str, Any]) -> bool:
        if not self.alive:
            return False
        try:
            self.queue.put_nowait(item)
            return True
        except asyncio.QueueFull:
            self.stalled = True
            log.warning("phone app %s is not keeping up (send queue full)", self.id)
            return False

    def send_json(self, event: dict[str, Any]) -> bool:
        return self._put(event)

    def send_bytes(self, data: bytes) -> bool:
        return self._put(data)

    async def _run(self) -> None:
        try:
            while True:
                item = await self.queue.get()
                if item is None:
                    return
                if isinstance(item, bytes):
                    await asyncio.wait_for(self.ws.send_bytes(item), PHONE_SEND_TIMEOUT_S)
                else:
                    await asyncio.wait_for(self.ws.send_json(item), PHONE_SEND_TIMEOUT_S)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a broken phone socket must never break the call
            log.warning("phone app %s send failed: %s", self.id, type(exc).__name__)
        finally:
            self.closed = True

    async def close(self, code: int = 1000) -> None:
        self.closed = True
        if self._sender is not None:
            self._sender.cancel()
        try:
            await self.ws.close(code=code)
        except Exception:
            pass


def token_ok(provided: str, expected: str) -> bool:
    return bool(provided) and bool(expected) and secrets.compare_digest(provided, expected)


class BadMessage(ValueError):
    pass


def parse_scores(raw: Any) -> dict[str, float]:
    """The app's 10 tactic probabilities. Missing tactics count as 0, unknown keys are ignored,
    values are clipped to [0, 1]."""
    if not isinstance(raw, dict):
        raise BadMessage("scores must be an object of tactic -> probability")
    out: dict[str, float] = {}
    for t in TACTICS:
        v = raw.get(t, 0.0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise BadMessage(f"scores.{t} must be a number")
        out[t] = min(1.0, max(0.0, float(v)))
    return out


def parse_turn(msg: dict[str, Any]) -> tuple[str, str, dict[str, float], float, float]:
    """(call_id, text, scores, stt_ms, tagger_ms) from an app "turn" message."""
    call_id = msg.get("call_id")
    if not isinstance(call_id, str) or not call_id:
        raise BadMessage("turn needs call_id")
    text = msg.get("text", "")
    if not isinstance(text, str):
        raise BadMessage("text must be a string")
    scores = parse_scores(msg.get("scores"))
    return call_id, text[:MAX_TEXT].strip(), scores, _ms(msg.get("stt_ms")), _ms(msg.get("tagger_ms"))


def _ms(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        return 0.0
    return float(v)
