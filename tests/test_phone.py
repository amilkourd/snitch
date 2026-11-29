"""/phone websocket (docs/CONTRACT.md, Phone app): auth, protocol, ANALYSIS_MODE and the auto fallback."""

from __future__ import annotations

import json
import queue
import shutil
import threading
import time
from dataclasses import replace
from typing import Any, Callable
from urllib.parse import urlparse

import pytest
from starlette.websockets import WebSocketDisconnect

from server.risk import context_ask
from tests.conftest import REMOTE, UiReader, wait_for
from tests.test_app import FakeTranscriber, make_client, ui_events
from tests.test_stt import silence, tone

TOKEN = "phone-test-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TACTICS = ["claims_relative", "claims_police", "claims_bank", "claims_official", "shock", "urgency",
           "secrecy", "money_request", "credential_request", "pickup"]


def scores(**on: float) -> dict[str, float]:
    return {t: on.get(t, 0.0) for t in TACTICS}


class PhoneReader:
    """Reads the app side of /phone in a thread: JSON events and binary audio frames."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.q: queue.Queue[dict[str, Any] | bytes] = queue.Queue()
        self.frames: list[bytes] = []
        self._unmatched: list[dict[str, Any]] = []
        self.closed = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            while True:
                msg = self.ws.receive()
                if msg.get("type") == "websocket.close":
                    break
                if msg.get("bytes") is not None:
                    self.frames.append(msg["bytes"])
                elif msg.get("text") is not None:
                    self.q.put(json.loads(msg["text"]))
        except Exception:
            pass
        finally:
            self.closed.set()

    def next(self, pred: Callable[[dict[str, Any]], bool], timeout: float = 5.0) -> dict[str, Any]:
        for i, ev in enumerate(self._unmatched):
            if pred(ev):
                return self._unmatched.pop(i)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                ev = self.q.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                continue
            if pred(ev):
                return ev
            self._unmatched.append(ev)
        raise AssertionError(f"no matching phone event; unmatched {[e.get('type') for e in self._unmatched]}")

    def send(self, **msg: Any) -> None:
        self.ws.send_text(json.dumps(msg))


def is_type(kind: str, **fields: Any) -> Callable[[dict[str, Any]], bool]:
    return lambda e: e.get("type") == kind and all(e.get(k) == v for k, v in fields.items())


@pytest.fixture
def phone_settings(settings):
    return replace(settings, phone_token=TOKEN, analysis_mode="auto")


def open_audio(tc, call_info):
    path = urlparse(call_info["audio_url"])
    return tc.websocket_connect(f"{path.path}?{path.query}")


# ---- auth ----------------------------------------------------------------------------------------

def test_header_token_gets_hello(phone_settings):
    with make_client(phone_settings) as tc, tc.websocket_connect("/phone", headers=AUTH) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and hello["analysis_mode"] == "auto"
        assert hello["answer_timeout_s"] == 5.0 and hello["sample_rate"] == 16000
        assert tc.get("/status").json()["phone_connected"] is True


def test_auth_message_works_when_headers_cant_be_set(phone_settings):
    with make_client(phone_settings) as tc, tc.websocket_connect("/phone") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": TOKEN}))
        assert ws.receive_json()["type"] == "hello"


def test_wrong_or_missing_token_is_refused(phone_settings):
    with make_client(phone_settings) as tc:
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect("/phone", headers={"Authorization": "Bearer nope"}) as ws:
                ws.receive_json()
        with tc.websocket_connect("/phone") as ws:  # accepted, then the auth message is wrong
            ws.send_text(json.dumps({"type": "auth", "token": "nope"}))
            assert ws.receive_json() == {"type": "error", "detail": "auth failed"}
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        assert tc.get("/status").json()["phone_connected"] is False


def test_token_in_the_url_is_refused_because_it_would_be_logged(phone_settings):
    with make_client(phone_settings) as tc:
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect(f"/phone?token={TOKEN}") as ws:
                ws.receive_json()


def test_without_phone_token_only_local_apps(settings):
    with make_client(settings) as tc, tc.websocket_connect("/phone") as ws:
        assert ws.receive_json()["type"] == "hello"
    with make_client(settings, client=REMOTE) as tc:
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect("/phone") as ws:
                ws.receive_json()


# ---- the protocol --------------------------------------------------------------------------------

def test_phone_analyses_a_sim_call_to_red(phone_settings):
    with make_client(phone_settings) as tc, ui_events(tc) as uiws, \
            tc.websocket_connect("/phone", headers=AUTH) as pws:
        ui, app = UiReader(uiws), PhoneReader(pws)
        app.next(is_type("hello"))
        ui.next(is_type("phone", connected=True))
        info = tc.post("/sim/call").json()
        cid = info["call_id"]
        start = app.next(is_type("call_start", call_id=cid))
        assert start["analyser"] == "phone" and start["sample_rate"] == 16000 and start["sim"] is True
        assert ui.next(is_type("analyser"))["analyser"] == "phone"

        # Caller audio reaches the app byte for byte (200 ms: too short to close a turn).
        with open_audio(tc, info) as audio:
            pcm = tone(0.2)
            sent = [pcm[i:i + 640] for i in range(0, len(pcm), 640)]
            for f in sent:
                audio.send_bytes(f)
            wait_for(lambda: len(app.frames) >= len(sent))
            assert app.frames[:len(sent)] == sent

            # The app's turns go through the one RiskTracker (with the ask's context prior).
            script = [
                ("this is chief inspector braun from the criminal police", scores(claims_police=0.99), "green"),
                ("your son caused a terrible accident", scores(shock=0.98), "green"),
                ("do not tell anyone about this call", scores(secrecy=0.97), "orange"),
                ("a security payment is needed from you", scores(money_request=0.61), "red"),
            ]
            for i, (text, sc, level) in enumerate(script, 1):
                app.send(type="turn", call_id=cid, text=text, scores=sc, stt_ms=180, tagger_ms=70)
                turn = ui.next(is_type("turn", turn=i))
                assert turn["tagger"] == "phone" and turn["analysed_on"] == "phone"
                assert turn["latency_ms"] == 70 and turn["stt_ms"] == 180 and turn["text"] == text
                risk = app.next(is_type("risk", call_id=cid, turn=i))
                assert risk["risk"]["level"] == level == turn["risk"]["level"]
                assert set(risk["risk"]) >= {"level", "score", "claim", "reason"}
            # authority 0.99 x the hedged ask under the setup police 0.99 x secrecy 0.97
            expected = 0.99 * context_ask(0.61, 0.99 * 0.97)
            assert expected > 0.8 and risk["risk"]["score"] == pytest.approx(expected, abs=1e-3)
            assert risk["risk"]["claim"] == "police"
            warn = app.next(is_type("action", action="warning_played", level="red"))
            assert warn["call_id"] == cid and warn["detail"]
            assert "text" not in risk  # the transcript never goes back to the phone


def test_hang_up_from_the_app_runs_the_hang_up(phone_settings):
    with make_client(phone_settings) as tc, ui_events(tc) as uiws, \
            tc.websocket_connect("/phone", headers=AUTH) as pws:
        ui, app = UiReader(uiws), PhoneReader(pws)
        cid = tc.post("/sim/call").json()["call_id"]
        app.next(is_type("call_start", call_id=cid))
        app.send(type="hang_up", call_id=cid)
        assert ui.next(is_type("action", action="hung_up"))["detail"].startswith("Oma pressed hang up")
        assert app.next(is_type("call_end", call_id=cid))["reason"] == "Oma hung up"
        ui.next(lambda e: e.get("type") == "call" and e["status"] == "ended")


def test_bad_messages_get_an_error_and_keep_the_link(phone_settings):
    with make_client(phone_settings) as tc, tc.websocket_connect("/phone", headers=AUTH) as pws:
        app = PhoneReader(pws)
        cid = tc.post("/sim/call").json()["call_id"]
        app.next(is_type("call_start"))
        pws.send_text("not json")
        assert app.next(is_type("error"))["detail"] == "not JSON"
        app.send(type="dance")
        assert "unknown message type" in app.next(is_type("error"))["detail"]
        app.send(type="turn", call_id="sim-nope", text="hi", scores=scores())
        assert app.next(is_type("error"))["detail"] == "no such call"
        app.send(type="turn", call_id=cid, text="hi", scores=[1, 2])
        assert "scores must be an object" in app.next(is_type("error"))["detail"]
        app.send(type="turn", call_id=cid, text="hi", scores={"secrecy": "high"})
        assert "scores.secrecy" in app.next(is_type("error"))["detail"]
        # Out-of-range values are clipped, unknown keys ignored, missing tactics are 0.
        app.send(type="turn", call_id=cid, text="this stays between us", scores={"secrecy": 1.7, "bogus": 1})
        risk = app.next(is_type("risk", call_id=cid))
        mgr = tc.app.state.mgr
        assert mgr.calls[cid].tracker.m["secrecy"] == 1.0 and risk["risk"]["level"] == "green"
        app.send(type="ping")
        assert app.next(is_type("pong"))


def test_second_app_replaces_the_first(phone_settings):
    with make_client(phone_settings) as tc:
        with tc.websocket_connect("/phone", headers=AUTH) as first:
            one = PhoneReader(first)
            one.next(is_type("hello"))
            with tc.websocket_connect("/phone", headers=AUTH) as second:
                two = PhoneReader(second)
                two.next(is_type("hello"))
                assert one.closed.wait(3)
                cid = tc.post("/sim/call").json()["call_id"]
                assert two.next(is_type("call_start", call_id=cid))["analyser"] == "phone"


def test_late_app_gets_running_calls(phone_settings):
    with make_client(phone_settings) as tc:
        cid = tc.post("/sim/call").json()["call_id"]  # no app yet: the laptop analyses it
        with tc.websocket_connect("/phone", headers=AUTH) as pws:
            app = PhoneReader(pws)
            hello = app.next(is_type("hello"))
            assert [c["call_id"] for c in hello["calls"]] == [cid]
            start = app.next(is_type("call_start", call_id=cid))
            assert start["analyser"] == "server"  # no switching mid-call


# ---- ANALYSIS_MODE -------------------------------------------------------------------------------

def test_server_mode_never_uses_the_phone(phone_settings):
    s = replace(phone_settings, analysis_mode="server")
    with make_client(s) as tc, tc.websocket_connect("/phone", headers=AUTH) as pws:
        app = PhoneReader(pws)
        assert app.next(is_type("hello"))["analysis_mode"] == "server"
        info = tc.post("/sim/call").json()
        assert app.next(is_type("call_start"))["analyser"] == "server"
        with open_audio(tc, info) as audio:
            for _ in range(5):
                audio.send_bytes(silence(0.02))
            app.send(type="turn", call_id=info["call_id"], text="hi", scores=scores())
            assert "the server analyses this call" in app.next(is_type("error"))["detail"]
        assert app.frames == []


def test_auto_without_an_app_uses_the_laptop(phone_settings):
    with make_client(phone_settings) as tc, ui_events(tc) as uiws:
        ui = UiReader(uiws)
        tc.post("/sim/call")
        ev = ui.next(is_type("analyser"))
        assert ev["analyser"] == "server" and ev["reason"] == "no phone app connected"


def test_auto_falls_back_when_the_app_disconnects(phone_settings):
    s = replace(phone_settings, stt_enabled=True)
    stt = FakeTranscriber(["this is the police you must hand over your cash today"])
    with make_client(s, transcriber=stt) as tc, ui_events(tc) as uiws:
        ui = UiReader(uiws)
        with tc.websocket_connect("/phone", headers=AUTH) as pws:
            app = PhoneReader(pws)
            info = tc.post("/sim/call").json()
            assert app.next(is_type("call_start"))["analyser"] == "phone"
        ev = ui.next(lambda e: e.get("type") == "analyser" and e["analyser"] == "server")
        assert ev["reason"] == "phone app disconnected"
        ui.next(is_type("phone", connected=False))
        with open_audio(tc, info) as audio:
            pcm = tone(1.2) + silence(0.8)
            for i in range(0, len(pcm), 640):
                audio.send_bytes(pcm[i:i + 640])
            turn = ui.next(is_type("turn"))
            assert turn["analysed_on"] == "laptop" and turn["risk"]["level"] == "red"


def _speak_one_turn(tc, info):
    with open_audio(tc, info) as audio:
        pcm = tone(1.0) + silence(0.8)
        for i in range(0, len(pcm), 640):
            audio.send_bytes(pcm[i:i + 640])
        time.sleep(0.6)  # keep the socket open past the answer deadline


def test_auto_falls_back_when_the_app_misses_a_caller_turn(phone_settings):
    s = replace(phone_settings, stt_enabled=True)
    stt = FakeTranscriber(["this is the police you must hand over your cash today"])
    with make_client(s, transcriber=stt) as tc, ui_events(tc) as uiws, \
            tc.websocket_connect("/phone", headers=AUTH) as pws:
        tc.app.state.mgr.phone_answer_timeout_s = 0.3
        ui, app = UiReader(uiws), PhoneReader(pws)
        info = tc.post("/sim/call").json()
        app.next(is_type("call_start"))
        _speak_one_turn(tc, info)  # the app never answers
        ev = ui.next(lambda e: e.get("type") == "analyser" and e["analyser"] == "server")
        assert "did not answer a caller turn within 0.3 s" in ev["reason"]
        assert app.next(lambda e: e.get("type") == "analyser" and e["analyser"] == "server")
        turn = ui.next(is_type("turn"))  # the missed turn itself is analysed, not lost
        assert turn["analysed_on"] == "laptop" and turn["risk"]["level"] == "red"
        assert app.next(is_type("risk"))["risk"]["level"] == "red"  # the app still gets the risk


def test_missed_noise_keeps_the_phone(phone_settings):
    s = replace(phone_settings, stt_enabled=True)
    stt = FakeTranscriber([""])  # the laptop hears no words either: a cough, not a turn
    with make_client(s, transcriber=stt) as tc, tc.websocket_connect("/phone", headers=AUTH) as pws:
        mgr = tc.app.state.mgr
        mgr.phone_answer_timeout_s = 0.3
        app = PhoneReader(pws)
        info = tc.post("/sim/call").json()
        call = mgr.calls[info["call_id"]]
        app.next(is_type("call_start"))
        _speak_one_turn(tc, info)
        wait_for(lambda: not stt.texts)  # the laptop checked the segment
        time.sleep(0.2)
        assert call.analyser == "phone" and call.turn_idx == 0


def test_an_answering_app_keeps_the_call(phone_settings):
    s = replace(phone_settings, stt_enabled=True)
    stt = FakeTranscriber(["should never be used"])
    with make_client(s, transcriber=stt) as tc, tc.websocket_connect("/phone", headers=AUTH) as pws:
        mgr = tc.app.state.mgr
        mgr.phone_answer_timeout_s = 0.5
        app = PhoneReader(pws)
        info = tc.post("/sim/call").json()
        cid = info["call_id"]
        app.next(is_type("call_start"))
        with open_audio(tc, info) as audio:
            pcm = tone(1.0) + silence(0.8)
            for i in range(0, len(pcm), 640):
                audio.send_bytes(pcm[i:i + 640])
            wait_for(lambda: mgr.calls[cid].phone_pending)  # the laptop closed the turn
            app.send(type="turn", call_id=cid, text="hello oma", scores=scores())
            app.next(is_type("risk", call_id=cid))
            time.sleep(0.8)
            assert mgr.calls[cid].analyser == "phone" and stt.texts == ["should never be used"]
            # A skip (no words in the app's segment) also counts as an answer.
            pcm = tone(1.0) + silence(0.8)
            for i in range(0, len(pcm), 640):
                audio.send_bytes(pcm[i:i + 640])
            wait_for(lambda: mgr.calls[cid].phone_pending)
            app.send(type="skip", call_id=cid)
            time.sleep(0.8)
            assert mgr.calls[cid].analyser == "phone" and stt.texts == ["should never be used"]


def test_phone_mode_never_falls_back(phone_settings):
    s = replace(phone_settings, analysis_mode="phone", stt_enabled=True)
    with make_client(s) as tc, ui_events(tc) as uiws:
        ui = UiReader(uiws)
        mgr = tc.app.state.mgr
        assert mgr.transcriber is None  # whisper isn't loaded on the laptop in phone mode
        cid = tc.post("/sim/call").json()["call_id"]
        assert "unprotected" in ui.next(is_type("analyser"))["reason"]
        with tc.websocket_connect("/phone", headers=AUTH) as pws:
            app = PhoneReader(pws)
            assert app.next(is_type("call_start", call_id=cid))["analyser"] == "phone"
        ev = ui.next(lambda e: e.get("type") == "analyser" and "disconnected" in e["reason"])
        assert ev["analyser"] == "phone" and mgr.calls[cid].analyser == "phone"


@pytest.mark.skipif(not shutil.which("say"), reason="needs macOS say")
def test_sim_say_feeds_the_phone(phone_settings):
    with make_client(phone_settings) as tc, tc.websocket_connect("/phone", headers=AUTH) as pws:
        app = PhoneReader(pws)
        r = tc.post("/sim/say", json={"text": "hello grandma"}).json()
        assert r["analyser"] == "phone" and r["audio_s"] > 1.0
        app.next(is_type("call_start", call_id=r["call_id"]))
        wait_for(lambda: len(app.frames) > 20)
        assert all(len(f) == 640 for f in app.frames)


def test_raw_text_from_the_app_is_normalised(phone_settings):
    with make_client(phone_settings) as tc, ui_events(tc) as uiws, \
            tc.websocket_connect("/phone", headers=AUTH) as pws:
        ui, app = UiReader(uiws), PhoneReader(pws)
        cid = tc.post("/sim/call").json()["call_id"]
        app.next(is_type("call_start"))
        app.send(type="turn", call_id=cid, text="Hello  Grandma,\nIt's ME.", scores=scores())
        assert ui.next(is_type("turn"))["text"] == "hello grandma, it's me."
