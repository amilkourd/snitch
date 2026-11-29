"""Per-call state and the live pipeline: caller turn -> tagger -> risk -> actions -> UI.

All per-call state lives in CallManager.calls, keyed by call ID (the caller's leg UUID, or
"sim-..." in sim mode). Transcript text exists only in memory: in the UI events and the per-call
replay buffer, both dropped when the call ends. Nothing here writes text or audio to disk.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Protocol

from server import otp as otp_mod
from server.actions import WarningLedger, tts_pcm, warning_text
from server.config import Settings
from server.otp import OtpSession, find_relative_in_words, new_code, sms_text, words_of
from server.phone import PHONE_ANSWER_TIMEOUT_S, SAMPLE_RATE, BadMessage, PhoneLink, parse_turn
from server.risk import RiskState, RiskTracker
from server.stt import END_SILENCE_MS, FRAME_BYTES, Endpointer, Segment, Transcriber
from server.store import Store
from server.tagger import FallbackTagger, normalize_stt, tags_from_scores
from server.vonage_client import (
    VonageClient,
    VonageError,
    caller_ncco,
    conversation_name,
    oma_ncco,
    websocket_ncco,
)

log = logging.getLogger(__name__)

ENDED_STATUSES = {"completed", "failed", "rejected", "busy", "timeout", "cancelled", "unanswered"}
HISTORY_MAX = 400
CLAIMS_RELATIVE_MIN_P = 0.5
PHONE_EVENTS = {"action", "risk", "analyser"}  # also sent to the phone app
PHONE_PENDING_MAX = 6  # unanswered caller turns kept for the laptop to take over (memory only)
SIM_PHONE_GRACE_S = 3.0  # ANALYSIS_MODE=phone sim calls: time for the app's last turn


class AudioSink(Protocol):
    async def send_bytes(self, data: bytes) -> None: ...


@dataclass
class CallSession:
    call_id: str
    sim: bool = False
    from_number: str = ""
    to_number: str = ""
    caller_uuid: str | None = None
    oma_uuid: str | None = None
    ws_uuid: str | None = None
    conv_name: str = ""
    audio_token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    tracker: RiskTracker = field(default_factory=RiskTracker)
    ledger: WarningLedger = field(default_factory=WarningLedger)
    otp: OtpSession | None = None
    otp_started: bool = False
    words: set[str] = field(default_factory=set)  # caller words, memory only (relative names)
    turn_idx: int = 0
    status: str = "ringing"
    started_at: float = field(default_factory=time.time)
    ended: bool = False
    ws_leg_requested: bool = False
    audio: AudioSink | None = None
    audio_send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    endpointer: Endpointer = field(default_factory=Endpointer)
    segments: asyncio.Queue[Segment | None] = field(default_factory=asyncio.Queue)
    worker: asyncio.Task[None] | None = None
    tasks: set[asyncio.Task[Any]] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    history: list[dict[str, Any]] = field(default_factory=list)
    max_level: str = "green"
    max_score: float = 0.0
    # Who analyses the caller's speech: "server" (laptop STT + tagger) or "phone" (the app).
    analyser: str = "server"
    analyser_reason: str = ""
    analysis_started: bool = False
    phone_started: bool = False  # call_start went to the current phone link
    # auto mode: caller turns the laptop's endpointer closed that the app hasn't answered yet
    phone_pending: list[Segment] = field(default_factory=list)
    phone_last_answer: float = 0.0  # time.monotonic() of the app's latest turn/skip
    referee_ids: set[int] = field(default_factory=set)
    sim_feed_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def summary(self) -> dict[str, Any]:
        state = self.tracker.state()
        return {
            "call_id": self.call_id, "status": self.status, "sim": self.sim,
            "from": self.from_number, "started_at": self.started_at,
            "risk": state.to_ui(), "analyser": self.analyser, "analyser_reason": self.analyser_reason,
        }


class UiHub:
    """Fan-out of UI events to the /ui websockets (memory only)."""

    def __init__(self) -> None:
        self.clients: set[Any] = set()

    async def broadcast(self, event: dict[str, Any]) -> None:
        dead = []
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_json(event), timeout=1.0)
            except Exception:  # a broken UI client must never stall the call
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


class CallManager:
    def __init__(
        self,
        settings: Settings,
        tagger: FallbackTagger,
        vonage: VonageClient,
        store: Store,
        hub: UiHub,
        transcriber: Transcriber | None,
    ) -> None:
        self.settings = settings
        self.tagger = tagger
        self.vonage = vonage
        self.store = store
        self.hub = hub
        self.transcriber = transcriber
        self.calls: dict[str, CallSession] = {}
        self.legs: dict[str, str] = {}  # leg uuid -> call id
        self.otp_timeout_s = otp_mod.OTP_TIMEOUT_S
        self.phone: PhoneLink | None = None
        self.phone_answer_timeout_s = PHONE_ANSWER_TIMEOUT_S
        self._tag_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tagger")
        self._stt_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")
        self._stt_warned = False

    # ---- helpers ------------------------------------------------------------------------------

    def _spawn(self, call: CallSession | None, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.get_running_loop().create_task(coro)
        if call is not None:
            call.tasks.add(task)
            task.add_done_callback(call.tasks.discard)
        task.add_done_callback(_log_task_error)
        return task

    async def emit(self, call: CallSession, event: dict[str, Any]) -> None:
        event.setdefault("call_id", call.call_id)
        event.setdefault("ts", round(time.time(), 3))
        call.history.append(event)
        if len(call.history) > HISTORY_MAX:
            del call.history[: len(call.history) - HISTORY_MAX]
        if event.get("type") in PHONE_EVENTS:
            self._phone_send(call, event)
        await self.hub.broadcast(event)

    async def emit_status(self, call: CallSession, status: str, detail: str = "") -> None:
        call.status = status
        event: dict[str, Any] = {"type": "call", "status": status, "sim": call.sim,
                                 "from": call.from_number}
        if detail:
            event["detail"] = detail
        await self.emit(call, event)

    async def emit_action(self, call: CallSession, action: str, detail: str, *, via: str = "",
                          ok: bool = True, **extra: Any) -> None:
        event: dict[str, Any] = {"type": "action", "action": action, "detail": detail}
        if via:
            event["via"] = via
        event.update(extra)
        await self.emit(call, event)
        self.store.action(call.call_id, action, detail, via=via, ok=ok, sim=call.sim)

    async def emit_risk(self, call: CallSession, state: RiskState) -> None:
        self._track_max(call, state)
        await self.emit(call, {"type": "risk", "risk": state.to_ui()})

    def _track_max(self, call: CallSession, state: RiskState) -> None:
        call.max_score = max(call.max_score, state.score)
        order = {"green": 0, "orange": 1, "red": 2}
        if order[state.level] > order[call.max_level]:
            call.max_level = state.level

    def get(self, call_id: str) -> CallSession | None:
        return self.calls.get(call_id)

    # ---- call lifecycle -----------------------------------------------------------------------

    async def new_inbound(self, caller_uuid: str, from_number: str, to_number: str) -> list[dict[str, Any]]:
        """Inbound Vonage call. Returns the caller's NCCO and starts bridging Oma in the background."""
        call = self.calls.get(caller_uuid)
        if call is None:
            call = CallSession(call_id=caller_uuid, caller_uuid=caller_uuid,
                               from_number=from_number, to_number=to_number,
                               conv_name=conversation_name(caller_uuid))
            self.calls[call.call_id] = call
            self.legs[caller_uuid] = call.call_id
            log.info("inbound call %s from %s", call.call_id, from_number)
            self.store.call_event(call.call_id, "start", from_number=from_number, to_number=to_number)
            await self.emit_status(call, "ringing")
            self._spawn(call, self._bridge(call))
        return caller_ncco(call.conv_name)

    async def _bridge(self, call: CallSession) -> None:
        if not self.settings.oma_number:
            await self.emit_status(call, "error", "OMA_NUMBER is not set")
            return
        try:
            oma_uuid = await self.vonage.create_phone_leg(self.settings.oma_number, oma_ncco(call.conv_name))
        except VonageError as exc:
            log.error("could not ring Oma for %s: %s", call.call_id, exc)
            await self.emit_status(call, "error", f"could not ring Oma: {exc}")
            return
        call.oma_uuid = oma_uuid
        self.legs[oma_uuid] = call.call_id
        await self.emit_status(call, "dialing_oma")

    def audio_uri(self, call: CallSession) -> str:
        return f"{self.settings.public_ws_url}/audio?call={call.call_id}&token={call.audio_token}"

    async def _connect_audio_leg(self, call: CallSession) -> None:
        """Websocket leg that hears only the caller and speaks only to Oma."""
        if call.ws_leg_requested or not call.caller_uuid or not call.oma_uuid:
            return
        call.ws_leg_requested = True
        try:
            ws_uuid = await self.vonage.create_websocket_leg(
                self.audio_uri(call), call.call_id,
                websocket_ncco(call.conv_name, call.caller_uuid, call.oma_uuid),
            )
        except VonageError as exc:
            log.error("could not open the audio leg for %s: %s", call.call_id, exc)
            await self.emit_status(call, "error", f"no audio stream: {exc}")
            return
        call.ws_uuid = ws_uuid
        self.legs[ws_uuid] = call.call_id

    async def on_event(self, payload: dict[str, Any]) -> None:
        """Vonage /event webhook."""
        leg = str(payload.get("uuid") or "")
        status = str(payload.get("status") or "")
        call_id = self.legs.get(leg)
        log.info("event leg=%s status=%s call=%s", leg, status, call_id)
        if not call_id or call_id not in self.calls:
            return
        call = self.calls[call_id]
        if leg == call.oma_uuid and status == "answered":
            await self.emit_status(call, "connected")
            self._spawn(call, self._connect_audio_leg(call))
        elif leg == call.oma_uuid and status == "ringing":
            await self.emit_status(call, "ringing_oma")
        elif status in ENDED_STATUSES and leg in (call.caller_uuid, call.oma_uuid):
            who = "caller" if leg == call.caller_uuid else "Oma"
            await self._hangup_legs(call, exclude=leg)
            await self.end_call(call, f"{who} hung up" if status == "completed" else f"{who} leg {status}")
        elif status in ENDED_STATUSES and leg == call.ws_uuid and not call.ended:
            await self.emit_status(call, "audio_lost")

    async def _hangup_legs(self, call: CallSession, exclude: str | None = None) -> list[str]:
        errors = []
        for leg in (call.caller_uuid, call.oma_uuid, call.ws_uuid):
            if not leg or leg == exclude:
                continue
            try:
                await self.vonage.hangup(leg)
            except VonageError as exc:
                errors.append(str(exc))
        return errors

    async def hangup(self, call: CallSession) -> None:
        """Oma pressed the big button. Never called automatically."""
        errors: list[str] = []
        if not call.sim:
            errors = await self._hangup_legs(call)
        await self.emit_action(call, "hung_up", "Oma pressed hang up" + (f" ({'; '.join(errors)})" if errors else ""),
                               ok=not errors)
        await self.end_call(call, "Oma hung up")

    async def end_call(self, call: CallSession, reason: str) -> None:
        if call.ended:
            return
        call.ended = True
        call.segments.put_nowait(None)
        self._phone_send(call, {"type": "call_end", "call_id": call.call_id, "reason": reason,
                                "ts": round(time.time(), 3)})
        call.phone_pending.clear()
        call.referee_ids.clear()
        await self.emit_status(call, "ended", reason)
        self.store.call_event(call.call_id, "end", from_number=call.from_number,
                              to_number=call.to_number, level=call.max_level,
                              score=call.max_score, sim=call.sim)
        for task in list(call.tasks):
            if task is not asyncio.current_task():
                task.cancel()
        if call.worker and call.worker is not asyncio.current_task():
            call.worker.cancel()
        self.calls.pop(call.call_id, None)
        for leg in (call.caller_uuid, call.oma_uuid, call.ws_uuid):
            if leg:
                self.legs.pop(leg, None)
        call.history.clear()
        call.words.clear()
        log.info("call %s ended: %s (max %s %.2f)", call.call_id, reason, call.max_level, call.max_score)

    # ---- sim ----------------------------------------------------------------------------------

    async def new_sim_call(self, from_number: str = "sim") -> CallSession:
        call = CallSession(call_id=f"sim-{secrets.token_hex(4)}", sim=True, from_number=from_number)
        self.calls[call.call_id] = call
        self.store.call_event(call.call_id, "start", from_number=from_number, sim=True)
        await self.emit_status(call, "connected")
        await self.start_analysis(call)
        return call

    async def sim_say(self, call: CallSession, text: str, voice: str = "") -> float:
        """Sim mode: speak `text` with `say` and feed it through the audio path as if Vonage had
        sent it (to the laptop STT or the phone app, whichever analyses). Returns seconds queued."""
        pcm = await tts_pcm(text, voice or self.settings.local_tts_voice)
        if not pcm:
            return 0.0
        pcm += b"\x00" * (SAMPLE_RATE * 2)  # 1 s of silence so both endpointers close the turn
        self._ensure_worker(call)
        self._spawn(call, self._feed_sim_audio(call, pcm))
        return len(pcm) / (SAMPLE_RATE * 2)

    async def _feed_sim_audio(self, call: CallSession, pcm: bytes) -> None:
        async with call.sim_feed_lock:
            start = time.monotonic()
            for i, off in enumerate(range(0, len(pcm), FRAME_BYTES)):
                if call.ended:
                    return
                self.audio_frame(call, pcm[off: off + FRAME_BYTES])
                delay = start + (i + 1) * FRAME_BYTES / (SAMPLE_RATE * 2) - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)

    # ---- audio --------------------------------------------------------------------------------

    def check_audio_token(self, call_id: str, token: str) -> CallSession | None:
        call = self.calls.get(call_id)
        if call is None or call.ended or not token:
            return None
        if not secrets.compare_digest(token, call.audio_token):
            return None
        return call

    def _ensure_worker(self, call: CallSession) -> None:
        if call.worker is None or call.worker.done():
            call.worker = asyncio.get_running_loop().create_task(self._stt_worker(call))
            call.worker.add_done_callback(_log_task_error)

    async def audio_opened(self, call: CallSession, sink: AudioSink) -> None:
        call.audio = sink
        self._ensure_worker(call)
        await self.emit_status(call, "listening")
        await self.start_analysis(call)

    def audio_frame(self, call: CallSession, data: bytes) -> None:
        """One chunk of caller audio (Vonage, or the sim). The phone app gets it as is when it
        analyses this call; otherwise, or when it can't take it in auto mode, the laptop does."""
        if call.analyser == "phone":
            link = self.phone
            if link is not None and call.phone_started and link.send_bytes(data):
                if self.settings.analysis_mode == "auto":  # watch for turns the app misses
                    for seg in call.endpointer.feed(data):
                        self._await_phone_answer(call, seg)
                return
            if self.settings.analysis_mode != "auto":
                return  # ANALYSIS_MODE=phone: nobody analyses until the app is back
            self._switch_to_server(call, "phone app stopped taking audio" if link else "no phone app connected")
        for seg in call.endpointer.feed(data):
            call.segments.put_nowait(seg)

    async def audio_closed(self, call: CallSession) -> None:
        """The audio socket closed. Never blocks: the socket handler may be cancelled."""
        seg = call.endpointer.flush()
        if seg is not None:
            if call.analyser == "phone":
                if self.settings.analysis_mode == "auto":
                    self._await_phone_answer(call, seg)
            else:
                call.segments.put_nowait(seg)
        call.audio = None
        if call.sim and not call.ended:
            self._spawn(None, self._end_sim_after_turns(call))

    async def _end_sim_after_turns(self, call: CallSession) -> None:
        """Let the queued turns finish (the laptop's, or the phone app's), then end the sim call."""
        if call.analyser == "phone":
            if self.settings.analysis_mode == "auto":
                end = time.monotonic() + self.phone_answer_timeout_s + 1.0
                while call.phone_pending and time.monotonic() < end and not call.ended:
                    await asyncio.sleep(0.05)
            else:
                await asyncio.sleep(SIM_PHONE_GRACE_S)
        call.segments.put_nowait(None)
        if call.worker:
            try:
                await asyncio.wait_for(asyncio.shield(call.worker), timeout=30)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        await self.end_call(call, "sim audio finished")

    async def _stt_worker(self, call: CallSession) -> None:
        loop = asyncio.get_running_loop()
        while True:
            seg = await call.segments.get()
            if seg is None:
                return
            if self.transcriber is None or not self.settings.stt_enabled:
                if not self._stt_warned:
                    log.warning("STT disabled; dropping audio segments")
                    self._stt_warned = True
                continue
            start = time.perf_counter()
            try:
                text = await loop.run_in_executor(self._stt_pool, self.transcriber.transcribe, seg.pcm)
            except Exception as exc:  # fail soft
                log.error("STT failed: %s", type(exc).__name__)
                continue
            stt_ms = (time.perf_counter() - start) * 1000.0
            referee = id(seg) in call.referee_ids
            call.referee_ids.discard(id(seg))
            if not text:
                continue
            if referee and call.analyser == "phone":
                if call.phone_last_answer >= seg.ended_at:
                    continue  # the app answered after all (late): its turn counts, not this one
                self._switch_to_server(call, "phone app did not answer a caller turn within "
                                             f"{self.phone_answer_timeout_s:g} s")
            log.debug("turn text: %s", text)
            await self.process_turn(call, text, stt_ms=stt_ms, segment=seg)

    async def stream_to_oma(self, call: CallSession, pcm: bytes) -> bool:
        """Local-TTS fallback: send PCM to the audio socket (which can speak only to Oma) at
        real-time pace, 640-byte frames."""
        sink = call.audio
        if sink is None or not pcm:
            return False
        async with call.audio_send_lock:
            start = time.monotonic()
            for i, off in enumerate(range(0, len(pcm), FRAME_BYTES)):
                if call.audio is not sink or call.ended:
                    return False
                frame = pcm[off: off + FRAME_BYTES]
                if len(frame) < FRAME_BYTES:
                    frame = frame + b"\x00" * (FRAME_BYTES - len(frame))
                try:
                    await sink.send_bytes(frame)
                except Exception:
                    return False
                delay = start + (i + 1) * 0.02 - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
        return True

    # ---- phone app (docs/CONTRACT.md, Phone app; protocol in server/phone.py) ----------------

    @property
    def phone_alive(self) -> bool:
        return self.phone is not None and self.phone.alive

    def _phone_call(self) -> CallSession | None:
        return next((c for c in self.calls.values() if c.analyser == "phone" and not c.ended), None)

    def _choose_analyser(self, call: CallSession) -> tuple[str, str]:
        mode = self.settings.analysis_mode
        if mode == "server":
            return "server", "ANALYSIS_MODE=server"
        busy = self._phone_call()
        if busy is not None and busy is not call:
            return "server", "the phone app is busy with another call"
        if mode == "phone":
            if self.phone_alive:
                return "phone", "ANALYSIS_MODE=phone"
            return "phone", "ANALYSIS_MODE=phone, no app connected: unprotected until it connects"
        if self.phone_alive:
            return "phone", "phone app connected"
        return "server", "no phone app connected"

    async def start_analysis(self, call: CallSession) -> None:
        """Decide who analyses this call (once per call) and tell the UI and the app."""
        if call.analysis_started:
            return
        call.analysis_started = True
        call.analyser, call.analyser_reason = self._choose_analyser(call)
        if call.analyser == "phone" and not self.phone_alive:
            log.warning("call %s: %s", call.call_id, call.analyser_reason)
        self._phone_call_start(call)
        await self.emit(call, {"type": "analyser", "analyser": call.analyser, "reason": call.analyser_reason})

    def _phone_call_start(self, call: CallSession) -> None:
        if not self.phone_alive or self.phone is None:
            return
        call.phone_started = True
        self.phone.send_json({"type": "call_start", "call_id": call.call_id, "analyser": call.analyser,
                              "sim": call.sim, "sample_rate": SAMPLE_RATE, "ts": round(time.time(), 3)})

    def _phone_send(self, call: CallSession, event: dict[str, Any]) -> None:
        if self.phone is not None and call.phone_started:
            self.phone.send_json(event)

    def _switch_to_server(self, call: CallSession, reason: str) -> None:
        """auto mode: the laptop takes over this call for good, starting with the turns the app
        left unanswered. Synchronous, so the very next audio frame already goes to the laptop."""
        if call.analyser != "phone" or call.ended:
            return
        call.analyser, call.analyser_reason = "server", reason
        log.warning("call %s: the laptop takes over the analysis (%s)", call.call_id, reason)
        if self.transcriber is None or not self.settings.stt_enabled:
            log.error("call %s: laptop STT is off, so nobody can analyse the caller now", call.call_id)
        for seg in call.phone_pending:
            call.segments.put_nowait(seg)
        call.phone_pending.clear()
        self._ensure_worker(call)
        self._spawn(call, self.emit(call, {"type": "analyser", "analyser": "server", "reason": reason}))

    def _await_phone_answer(self, call: CallSession, seg: Segment) -> None:
        call.phone_pending.append(seg)
        if len(call.phone_pending) > PHONE_PENDING_MAX:
            del call.phone_pending[0]
        self._spawn(call, self._phone_deadline(call, seg))

    async def _phone_deadline(self, call: CallSession, seg: Segment) -> None:
        await asyncio.sleep(max(0.0, seg.ended_at + self.phone_answer_timeout_s - time.monotonic()))
        if call.ended or call.analyser != "phone" or not any(s is seg for s in call.phone_pending):
            return
        # No answer for a caller turn: the laptop transcribes the unanswered turns itself and
        # takes over only if they hold words (a cough the app rightly ignored changes nothing).
        pending, call.phone_pending = call.phone_pending, []
        for s in pending:
            call.referee_ids.add(id(s))
            call.segments.put_nowait(s)
        self._ensure_worker(call)

    def _phone_answered(self, call: CallSession) -> None:
        call.phone_last_answer = time.monotonic()
        call.phone_pending.clear()  # every turn the laptop closed so far is answered

    async def phone_connected(self, link: PhoneLink) -> None:
        old, self.phone = self.phone, link
        link.start()
        if old is not None and old is not link:
            log.info("phone app %s replaces %s", link.id, old.id)
            await old.close(code=4000)
        log.info("phone app %s connected (ANALYSIS_MODE=%s)", link.id, self.settings.analysis_mode)
        link.send_json({
            "type": "hello", "analysis_mode": self.settings.analysis_mode,
            "answer_timeout_s": self.phone_answer_timeout_s, "sample_rate": SAMPLE_RATE,
            "calls": [c.summary() for c in self.calls.values() if c.analysis_started and not c.ended],
        })
        for call in list(self.calls.values()):
            if call.analysis_started and not call.ended:
                self._phone_call_start(call)
        await self.hub.broadcast({"type": "phone", "connected": True, "ts": round(time.time(), 3)})

    async def phone_disconnected(self, link: PhoneLink) -> None:
        if self.phone is not link:
            return  # an old, replaced link
        self.phone = None
        log.info("phone app %s disconnected", link.id)
        for call in list(self.calls.values()):
            call.phone_started = False
            if call.analyser == "phone" and not call.ended:
                if self.settings.analysis_mode == "auto":
                    self._switch_to_server(call, "phone app disconnected")
                else:
                    log.warning("call %s: phone app gone, ANALYSIS_MODE=phone: unprotected", call.call_id)
                    await self.emit(call, {"type": "analyser", "analyser": "phone",
                                           "reason": "phone app disconnected: unprotected until it reconnects"})
        await self.hub.broadcast({"type": "phone", "connected": False, "ts": round(time.time(), 3)})

    async def phone_message(self, link: PhoneLink, msg: dict[str, Any]) -> None:
        """One JSON message from the app (see server/phone.py)."""
        if link is not self.phone:
            return
        kind = msg.get("type")
        if kind == "ping":
            link.send_json({"type": "pong", "ts": round(time.time(), 3)})
            return
        if kind not in ("turn", "skip", "hang_up"):
            link.send_json({"type": "error", "detail": f"unknown message type {kind!r}"})
            return
        call_id = msg.get("call_id")
        call = self.calls.get(call_id) if isinstance(call_id, str) else None
        if call is None or call.ended:
            link.send_json({"type": "error", "call_id": call_id, "detail": "no such call"})
            return
        if kind == "hang_up":
            log.info("call %s: hang-up from the phone app", call.call_id)
            await self.hangup(call)
            return
        if call.analyser != "phone":
            link.send_json({"type": "error", "call_id": call.call_id,
                            "detail": f"the {call.analyser} analyses this call; {kind} ignored"})
            return
        if kind == "skip":
            self._phone_answered(call)
            return
        try:
            _, text, scores, stt_ms, tagger_ms = parse_turn(msg)
        except BadMessage as exc:
            link.send_json({"type": "error", "call_id": call.call_id, "detail": str(exc)})
            return
        # The oldest turn the laptop saw end and the app hadn't answered: this answer's speech end.
        speech_end = call.phone_pending[0].ended_at if call.phone_pending else None
        self._phone_answered(call)
        if not text:
            return  # no words: same as a skip
        await self.process_turn(call, text, stt_ms=stt_ms, scores=scores, tagger_ms=tagger_ms,
                                speech_end=speech_end)

    # ---- the turn pipeline ----------------------------------------------------------------------

    async def process_turn(self, call: CallSession, text: str, *, stt_ms: float = 0.0,
                           segment: Segment | None = None, scores: dict[str, float] | None = None,
                           tagger_ms: float = 0.0, speech_end: float | None = None) -> dict[str, Any]:
        """One caller turn. `scores` given = the phone app already tagged it (on the phone)."""
        # The contract's tagger input, for every source (laptop whisper, /sim/turn, /phone):
        # the tagger, the OTP check and the UI all see this same text.
        text = normalize_stt(text)
        loop = asyncio.get_running_loop()
        async with call.lock:
            call.turn_idx += 1
            call.words |= words_of(text)
            if scores is None:
                result = await loop.run_in_executor(self._tag_pool, self.tagger.analyze, text)
                scores, source, latency_ms, on = dict(result.scores), result.source, result.latency_ms, "laptop"
            else:
                scores, source, latency_ms, on = dict(scores), "phone", tagger_ms, "phone"

            # Reading out our own OTP code is not a credential request.
            readout = call.otp is not None and call.otp.candidate(text) is not None
            if readout:
                scores["credential_request"] = 0.0

            state = call.tracker.update(scores)
            self._track_max(call, state)
            tags = tags_from_scores(scores)
            event: dict[str, Any] = {
                "type": "turn",
                "speaker": "caller",
                "turn": call.turn_idx,
                "text": text,
                "tags": tags,
                "scores": {k: round(v, 3) for k, v in scores.items()},
                "risk": state.to_ui(),
                "latency_ms": round(latency_ms, 1),
                "tagger": source,
                "analysed_on": on,
                "stt_ms": round(stt_ms, 1),
            }
            closed_at = segment.ended_at if segment is not None else speech_end
            if closed_at is not None and time.monotonic() - closed_at < 30.0:
                # From the end of the caller's speech (the laptop's endpointer): the endpoint
                # silence + STT + tagging (+ the round trip to the phone for phone turns).
                since_close = time.monotonic() - closed_at
                event["e2e_ms"] = round((since_close + END_SILENCE_MS / 1000.0) * 1000.0, 1)
            if segment is not None:
                event["audio_s"] = round(segment.duration_s, 2)
            await self.emit(call, event)
            self._phone_send(call, {"type": "risk", "call_id": call.call_id, "turn": call.turn_idx,
                                    "risk": state.to_ui(), "ts": event["ts"]})
            self.store.turn(call.call_id, call.turn_idx, tags, scores, state.level, state.score,
                            state.claim, source, latency_ms, stt_ms, call.sim)
            log.info("call %s turn %d tags=%s level=%s score=%.2f tagger=%s %.0fms",
                     call.call_id, call.turn_idx, ",".join(tags), state.level, state.score,
                     source, latency_ms)

            if readout and call.otp is not None and call.otp.status == "pending":
                await self._check_otp(call, text)

            if not call.otp_started and scores.get("claims_relative", 0.0) >= CLAIMS_RELATIVE_MIN_P:
                call.otp_started = True
                self._spawn(call, self._start_otp(call))

            self._maybe_warn(call, call.tracker.state())
            return event

    # ---- warnings -----------------------------------------------------------------------------

    def _relative_name(self, call: CallSession) -> str | None:
        if call.otp is not None:
            return call.otp.relative
        return find_relative_in_words(call.words, self.settings.relatives)

    def _maybe_warn(self, call: CallSession, state: RiskState) -> None:
        if state.level not in ("orange", "red") or not call.ledger.should_play(state.level):
            return
        call.ledger.mark(state.level)
        text = warning_text(state.claim, state.level, self._relative_name(call))
        self._spawn(call, self.play_warning(call, state.level, state.claim, text, state.reason))

    async def play_warning(self, call: CallSession, level: str, claim: str, text: str,
                           reason: str = "") -> str:
        """Speak `text` into Oma's leg only. Returns how it was delivered."""
        via = "ui_only"
        if not call.sim and call.oma_uuid and self.vonage.configured:
            try:
                await self.vonage.talk(call.oma_uuid, text)
                via = "vonage_talk"
            except VonageError as exc:
                log.warning("talk into Oma's leg failed (%s); trying local TTS", exc)
        pcm = b""
        if via == "ui_only" and call.audio is not None:
            pcm = await tts_pcm(text, self.settings.local_tts_voice)
            if pcm:
                via = "local_tts"
        await self.emit_action(call, "warning_played", text, via=via, level=level, claim=claim,
                               reason=reason)
        log.info("call %s warning %s/%s via %s", call.call_id, level, claim, via)
        if via == "local_tts":
            await self.stream_to_oma(call, pcm)
        return via

    # ---- OTP ----------------------------------------------------------------------------------

    async def _start_otp(self, call: CallSession) -> None:
        relatives = self.settings.relatives
        if not relatives:
            await self.emit_action(call, "otp_unavailable", "no saved relatives (RELATIVES)", ok=False)
            return
        name = find_relative_in_words(call.words, relatives)
        targets = {name: relatives[name]} if name else dict(relatives)
        local_code = call.sim or not self.vonage.configured or self.settings.otp_mode != "verify"
        session = OtpSession(relative=name, numbers=list(targets.values()),
                             code=new_code() if local_code else None)
        via = "sim"
        sent = 0
        if call.sim or not self.vonage.configured:
            sent = len(targets)  # never send real SMS for simulated calls
            if not call.sim:
                log.warning("Vonage not configured: OTP for %s was not sent", call.call_id)
                via = "not_sent"
        elif self.settings.otp_mode == "verify":
            via = "verify"
            for number in targets.values():
                try:
                    session.request_ids.append(await self.vonage.verify_start(number))
                    sent += 1
                except VonageError as exc:
                    log.error("Verify start failed: %s", exc)
        else:
            via = "sms"
            text = sms_text(session.code or "", name)
            for number in targets.values():
                try:
                    await self.vonage.send_sms(number, text)
                    sent += 1
                except VonageError as exc:
                    log.error("OTP SMS failed: %s", exc)
        if sent == 0 or via == "not_sent":
            # Relative unreachable: the caller simply stays unverified (SPEC 10).
            await self.emit_action(call, "otp_unavailable", f"could not send the code to {session.label}",
                                   via=via, ok=False)
            return

        session.started_at = time.monotonic()
        call.otp = session
        await self.emit_action(call, "otp_sent", f"code sent to {session.label}", via=via,
                               relative=session.label, recipients=sent,
                               timeout_s=int(self.otp_timeout_s))
        self._spawn(call, self._otp_timeout(call, session))
        # Tell Oma to ask for the code: this is the relative "orange" line of the SPEC table.
        if call.ledger.should_play("orange"):
            call.ledger.mark("orange")
            await self.play_warning(call, "orange", "relative",
                                    warning_text("relative", "orange", name), "code check started")

    async def _check_otp(self, call: CallSession, text: str) -> None:
        session = call.otp
        if session is None or session.status != "pending":
            return
        candidate = session.candidate(text)
        if candidate is None:
            return
        if session.code is not None:
            status = session.check_local(candidate)
        else:
            ok = False
            for rid in session.request_ids:
                try:
                    if await self.vonage.verify_check(rid, candidate):
                        ok = True
                        break
                except VonageError as exc:
                    log.error("Verify check failed: %s", exc)
            status = session.record_attempt(ok)
        if status == "verified":
            state = call.tracker.mark_verified(True)
            await self.emit_action(call, "otp_verified", f"{session.label} confirmed by code")
            await self.emit_risk(call, state)
        elif status == "failed":
            await self._otp_failed(call, "wrong code twice")
        else:
            await self.emit_action(call, "otp_wrong", f"wrong code, {session.attempts_left} attempt left",
                                   ok=False)

    async def _otp_failed(self, call: CallSession, why: str) -> None:
        session = call.otp
        if session is not None:
            session.status = "failed"
        state = call.tracker.mark_verified(False)
        await self.emit_action(call, "otp_failed", why, ok=False)
        await self.emit_risk(call, state)
        self._maybe_warn(call, state)

    async def _otp_timeout(self, call: CallSession, session: OtpSession) -> None:
        await asyncio.sleep(self.otp_timeout_s)
        async with call.lock:
            if call.otp is session and session.status == "pending" and not call.ended:
                await self._otp_failed(call, f"no code within {int(self.otp_timeout_s)} s")

    async def aclose(self) -> None:
        for call in list(self.calls.values()):
            await self.end_call(call, "server stopping")
        self._tag_pool.shutdown(wait=False, cancel_futures=True)
        self._stt_pool.shutdown(wait=False, cancel_futures=True)


def _log_task_error(task: asyncio.Task[Any]) -> None:
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        log.error("background task failed: %s: %s", type(exc).__name__, exc)
