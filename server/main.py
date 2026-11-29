"""FastAPI app: Vonage webhooks, the audio websocket, the UI websocket and Oma's hang-up button.

Run:  uvicorn server.main:app --host 127.0.0.1 --port 8000

Routes
  GET|POST /answer              Vonage answer webhook -> NCCO (caller joins snitch-<uuid>)
  POST     /event               Vonage call events
  WS       /audio?call=&token=  caller audio (16 kHz L16) in, local-TTS warnings out (to Oma only)
  WS       /ui                  live events for /demo and /oma        (local or UI_TOKEN)
  WS       /phone               the phone app: caller PCM out, turn scores in (PHONE_TOKEN)
  POST     /calls/{id}/hangup   Oma's button                          (local or UI_TOKEN)
  GET      /status              config summary, no secrets            (local or UI_TOKEN)
  /sim/*                        sim mode, only with ENABLE_SIM=1      (local or UI_TOKEN)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.requests import HTTPConnection

from server.calls import CallManager, UiHub
from server.phone import AUTH_TIMEOUT_S, PhoneLink, token_ok
from server.config import Settings, get_settings
from server.stt import Transcriber
from server.store import Store
from server.tagger import FallbackTagger, build_tagger
from server.vonage_client import VonageClient, verify_signed_webhook

log = logging.getLogger("snitch")

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
# A request that came through a tunnel or proxy is not local, even if the socket peer is.
PROXY_HEADERS = ("cf-connecting-ip", "x-forwarded-for", "x-real-ip", "forwarded",
                 "true-client-ip", "cf-ray", "x-forwarded-host", "cf-ipcountry")


def is_local(conn: HTTPConnection) -> bool:
    host = conn.client.host if conn.client else ""
    if host not in LOCAL_HOSTS:
        return False
    return not any(h in conn.headers for h in PROXY_HEADERS)


def _provided_token(conn: HTTPConnection) -> str:
    token = conn.query_params.get("token") or conn.headers.get("x-ui-token") or ""
    auth = conn.headers.get("authorization", "")
    if not token and auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip()
    return token


def ui_allowed(conn: HTTPConnection, settings: Settings) -> bool:
    """/ui, /sim and the hang-up button: a matching UI_TOKEN, or a local client from an allowed
    browser origin (so a random web page can't read the live transcript)."""
    token = _provided_token(conn)
    if settings.ui_token and token and secrets.compare_digest(token, settings.ui_token):
        return True
    if not is_local(conn):
        return False
    origin = conn.headers.get("origin")
    return origin is None or origin.rstrip("/") in settings.web_origins


class SimTurn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    call_id: str | None = None


class SimCall(BaseModel):
    from_number: str = "sim"


class SimEnd(BaseModel):
    call_id: str


class SimSay(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    call_id: str | None = None
    voice: str = Field(default="", max_length=40, pattern=r"^([A-Za-z][A-Za-z ()]*)?$")


def create_app(
    settings: Settings | None = None,
    *,
    tagger: FallbackTagger | None = None,
    vonage: VonageClient | None = None,
    transcriber: Transcriber | None = None,
    store: Store | None = None,
    load_stt: bool = True,
) -> FastAPI:
    settings = settings or get_settings()
    tagger = tagger or build_tagger(settings.tagger, settings.model_endpoint, settings.model_name,
                                    settings.model_timeout_s, settings.model_system_prompt_file)
    vonage = vonage or VonageClient(settings)
    store = store or Store(settings)
    # ANALYSIS_MODE=phone: the app transcribes, so whisper isn't loaded on the laptop at all.
    if transcriber is None and settings.stt_enabled and settings.analysis_mode != "phone":
        transcriber = Transcriber(settings.whisper_model, settings.whisper_compute_type,
                                  settings.whisper_device)
    hub = UiHub()
    mgr = CallManager(settings, tagger, vonage, store, hub, transcriber)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info("snitch starting: analysis=%s tagger=%s stt=%s sim=%s otp=%s phone_token=%s",
                 settings.analysis_mode, tagger.kind,
                 settings.whisper_model if transcriber is not None else "off",
                 settings.enable_sim, settings.otp_mode, "set" if settings.phone_token else "not set")
        missing = settings.missing_for_live_calls()
        if missing:
            log.warning("real calls need: %s (sim mode still works)", ", ".join(missing))
        loop = asyncio.get_running_loop()
        tasks = [loop.create_task(store.init())]
        if transcriber is not None and load_stt:
            tasks.append(loop.create_task(_load_stt_and_announce(transcriber, hub)))
        try:
            yield
        finally:
            for t in tasks:
                t.cancel()
            await mgr.aclose()
            await vonage.aclose()
            await store.aclose()

    app = FastAPI(title="Snitch", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.mgr = mgr
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.web_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "X-UI-Token"],
    )

    def require_ui(conn: HTTPConnection) -> None:
        if not ui_allowed(conn, settings):
            raise HTTPException(status_code=403, detail="forbidden")

    def require_signed(request: Request) -> None:
        if settings.vonage_signature_secret and not verify_signed_webhook(
            request.headers.get("authorization"), settings.vonage_signature_secret
        ):
            log.warning("rejected unsigned webhook on %s", request.url.path)
            raise HTTPException(status_code=401, detail="bad signature")

    # ---- health ---------------------------------------------------------------------------------

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/status")
    async def status(request: Request) -> dict[str, Any]:
        require_ui(request)
        return {
            "tagger": tagger.kind,
            "stt": settings.whisper_model if settings.stt_enabled else "off",
            "stt_ready": bool(transcriber and transcriber.ready),
            "stt_device": " ".join(str(getattr(transcriber, a, "")) for a in ("device", "compute_type")).strip()
            if transcriber else "off",
            "stt_fell_back": getattr(transcriber, "fell_back", ""),
            "vonage_configured": vonage.configured,
            "missing_for_live_calls": settings.missing_for_live_calls(),
            "otp_mode": settings.otp_mode,
            "relatives": sorted(settings.relatives),
            "clickhouse_ready": store.ready,
            "sim": settings.enable_sim,
            "analysis_mode": settings.analysis_mode,
            "phone_connected": mgr.phone_alive,
            "active_calls": [c.summary() for c in mgr.calls.values()],
        }

    # ---- Vonage webhooks --------------------------------------------------------------------------

    @app.api_route("/answer", methods=["GET", "POST"])
    async def answer(request: Request) -> JSONResponse:
        require_signed(request)
        params: dict[str, Any] = dict(request.query_params)
        if request.method == "POST":
            try:
                params.update(await request.json())
            except (json.JSONDecodeError, ValueError):
                pass
        caller_uuid = str(params.get("uuid") or "")
        if not caller_uuid:
            raise HTTPException(status_code=400, detail="missing uuid")
        ncco = await mgr.new_inbound(caller_uuid, str(params.get("from") or ""), str(params.get("to") or ""))
        return JSONResponse(ncco)

    @app.post("/event")
    async def event(request: Request) -> dict[str, bool]:
        require_signed(request)
        try:
            payload = await request.json()
        except (json.JSONDecodeError, ValueError):
            payload = {}
        if isinstance(payload, dict):
            try:
                await mgr.on_event(payload)
            except Exception as exc:  # always 200, or Vonage retries
                log.error("event handling failed: %s", type(exc).__name__)
        return {"ok": True}

    # ---- audio ----------------------------------------------------------------------------------

    @app.websocket("/audio")
    async def audio(ws: WebSocket) -> None:
        call = mgr.check_audio_token(ws.query_params.get("call", ""), ws.query_params.get("token", ""))
        if call is None:
            await ws.close(code=1008)
            return
        await ws.accept()
        await mgr.audio_opened(call, ws)
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                data = msg.get("bytes")
                if data:
                    mgr.audio_frame(call, data)
                elif msg.get("text"):
                    _audio_text_event(call.call_id, msg["text"])
        except WebSocketDisconnect:
            pass
        finally:
            await mgr.audio_closed(call)

    # ---- UI -------------------------------------------------------------------------------------

    @app.websocket("/ui")
    async def ui(ws: WebSocket) -> None:
        if not ui_allowed(ws, settings):
            await ws.close(code=1008)
            return
        await ws.accept()
        await ws.send_json({
            "type": "hello",
            "tagger": tagger.kind,
            "stt_ready": bool(transcriber and transcriber.ready),
            "stt_device": " ".join(str(getattr(transcriber, a, "")) for a in ("device", "compute_type")).strip()
            if transcriber else "off",
            "stt_fell_back": getattr(transcriber, "fell_back", ""),
            "vonage_configured": vonage.configured,
            "sim": settings.enable_sim,
            "analysis_mode": settings.analysis_mode,
            "phone_connected": mgr.phone_alive,
            "calls": [c.summary() for c in mgr.calls.values()],
        })
        for call in list(mgr.calls.values()):
            for ev in list(call.history):
                await ws.send_json(ev)
        mgr.hub.clients.add(ws)
        try:
            while True:
                msg = await ws.receive()  # the UI only listens; keep the socket open
                if msg["type"] == "websocket.disconnect":
                    break
        except WebSocketDisconnect:
            pass
        finally:
            mgr.hub.clients.discard(ws)

    # ---- phone app --------------------------------------------------------------------------------

    @app.websocket("/phone")
    async def phone(ws: WebSocket) -> None:
        if "token" in ws.query_params:
            # uvicorn logs websocket URLs with their query string: a token there would be logged.
            log.warning("refused /phone: token in the URL; send it as Authorization: Bearer")
            await ws.close(code=1008)
            return
        header = _phone_header_token(ws)
        if settings.phone_token:
            if header and not token_ok(header, settings.phone_token):
                log.warning("refused /phone: wrong token")
                await ws.close(code=1008)
                return
        elif not is_local(ws):
            log.warning("refused /phone from a non-local client: PHONE_TOKEN is not set")
            await ws.close(code=1008)
            return
        await ws.accept()
        if settings.phone_token and not header and not await _phone_auth_message(ws, settings.phone_token):
            log.warning("refused /phone: no valid auth message")
            try:
                await ws.send_json({"type": "error", "detail": "auth failed"})
                await ws.close(code=1008)
            except Exception:
                pass
            return
        link = PhoneLink(ws)
        await mgr.phone_connected(link)
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if not msg.get("text"):
                    continue  # the app sends JSON only
                try:
                    data = json.loads(msg["text"])
                except json.JSONDecodeError:
                    link.send_json({"type": "error", "detail": "not JSON"})
                    continue
                if isinstance(data, dict):
                    try:
                        await mgr.phone_message(link, data)
                    except Exception as exc:  # one bad message must not drop the app
                        log.error("phone message failed: %s", type(exc).__name__)
                        link.send_json({"type": "error", "detail": "server error"})
        except WebSocketDisconnect:
            pass
        finally:
            await mgr.phone_disconnected(link)
            await link.close()

    @app.post("/calls/{call_id}/hangup")
    async def hangup(call_id: str, request: Request) -> dict[str, Any]:
        require_ui(request)
        call = mgr.get(call_id)
        if call is None:
            raise HTTPException(status_code=404, detail="no such call")
        await mgr.hangup(call)
        return {"ok": True, "call_id": call_id}

    # ---- sim mode -------------------------------------------------------------------------------

    if settings.enable_sim:

        @app.post("/sim/call")
        async def sim_call(request: Request, body: SimCall | None = None) -> dict[str, Any]:
            require_ui(request)
            call = await mgr.new_sim_call((body.from_number if body else "sim")[:32])
            host = request.url.netloc
            return {"call_id": call.call_id,
                    "audio_url": f"ws://{host}/audio?call={call.call_id}&token={call.audio_token}"}

        @app.post("/sim/turn")
        async def sim_turn(body: SimTurn, request: Request) -> dict[str, Any]:
            require_ui(request)
            call = mgr.get(body.call_id) if body.call_id else None
            if body.call_id and call is None:
                raise HTTPException(status_code=404, detail="no such call")
            if call is None:
                call = await mgr.new_sim_call()
            if not call.sim:
                raise HTTPException(status_code=400, detail="not a sim call")
            event = await mgr.process_turn(call, body.text)
            return {"call_id": call.call_id, "turn": event}

        @app.post("/sim/say")
        async def sim_say(body: SimSay, request: Request) -> dict[str, Any]:
            """Speak a caller line into a sim call's audio path (laptop STT or the phone app)."""
            require_ui(request)
            call = mgr.get(body.call_id) if body.call_id else None
            if body.call_id and call is None:
                raise HTTPException(status_code=404, detail="no such call")
            if call is None:
                call = await mgr.new_sim_call()
            if not call.sim:
                raise HTTPException(status_code=400, detail="not a sim call")
            audio_s = await mgr.sim_say(call, body.text.lstrip("- "), body.voice)
            if not audio_s:
                raise HTTPException(status_code=501, detail="no local TTS (macOS say) on this machine")
            return {"call_id": call.call_id, "audio_s": round(audio_s, 2), "analyser": call.analyser}

        @app.post("/sim/end")
        async def sim_end(body: SimEnd, request: Request) -> dict[str, bool]:
            require_ui(request)
            call = mgr.get(body.call_id)
            if call is None or not call.sim:
                raise HTTPException(status_code=404, detail="no such sim call")
            await mgr.end_call(call, "sim ended")
            return {"ok": True}

        @app.get("/sim/calls/{call_id}/otp")
        async def sim_otp(call_id: str, request: Request) -> dict[str, Any]:
            require_ui(request)
            call = mgr.get(call_id)
            if call is None or not call.sim:
                raise HTTPException(status_code=404, detail="no such sim call")
            if call.otp is None:
                return {"code": None, "status": "not_started"}
            return {"code": call.otp.code, "status": call.otp.status, "relative": call.otp.label}

    return app


def _phone_header_token(conn: HTTPConnection) -> str:
    auth = conn.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip()
    return conn.headers.get("x-phone-token", "").strip()


async def _phone_auth_message(ws: WebSocket, expected: str) -> bool:
    """For clients that can't set headers: the first message is {"type":"auth","token":...}."""
    try:
        msg = await asyncio.wait_for(ws.receive_json(), timeout=AUTH_TIMEOUT_S)
    except Exception:
        return False
    return (isinstance(msg, dict) and msg.get("type") == "auth"
            and token_ok(str(msg.get("token") or ""), expected))


def _audio_text_event(call_id: str, text: str) -> None:
    try:
        info = json.loads(text)
    except json.JSONDecodeError:
        return
    if isinstance(info, dict):
        log.info("audio socket %s: %s", call_id, info.get("event", "message"))


async def _load_stt_and_announce(transcriber: Transcriber, hub: UiHub) -> None:
    await asyncio.to_thread(_load_stt, transcriber)
    await hub.broadcast({"type": "status", "stt_ready": transcriber.ready})


def _load_stt(transcriber: Transcriber) -> None:
    try:
        transcriber.load()
    except Exception as exc:  # the app keeps running; sim text turns still work
        log.error("whisper failed to load: %s: %s", type(exc).__name__, exc)


def _setup_logging() -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    if not logging.getLogger().handlers:
        logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs full request URLs at INFO; keep them and per-segment STT noise out of the console.
    for name in ("httpx", "httpx2", "faster_whisper"):
        logging.getLogger(name).setLevel(logging.WARNING)


_setup_logging()
app = create_app()
