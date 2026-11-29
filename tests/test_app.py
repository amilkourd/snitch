"""App flow through TestClient: sim -> /ui, access rules, OTP, audio pipeline, mocked Vonage."""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import replace
from urllib.parse import urlparse

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.main import create_app
from server.otp import extract_digits
from server.vonage_client import VonageClient, caller_ncco, oma_ncco
from tests.conftest import LOCAL, REMOTE, FakeVonage, UiReader, wait_for
from tests.test_stt import silence, tone

DIGIT_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]

FAKE_POLICE = [
    ("good afternoon this is detective inspector weber from the berlin police", "green"),
    ("we arrested a gang of burglars and your address was on their list", "green"),
    ("this is confidential do not tell anyone not even your family and stay on the line", "orange"),
    ("your savings are in danger you must withdraw your cash today", "red"),
]


class FakeTranscriber:
    def __init__(self, texts: list[str]) -> None:
        self.texts = list(texts)
        self.ready = True

    def load(self) -> None:
        pass

    def transcribe(self, pcm: bytes) -> str:
        return self.texts.pop(0) if self.texts else ""


def make_client(settings, *, client=LOCAL, fake: FakeVonage | None = None, transcriber=None):
    vonage = VonageClient(settings, transport=httpx.MockTransport(fake)) if fake else None
    app = create_app(settings, vonage=vonage, transcriber=transcriber, load_stt=False)
    return TestClient(app, client=client)


def ui_events(tc: TestClient, **kw):
    return tc.websocket_connect("/ui", **kw)


# ---- access rules ------------------------------------------------------------------------------

def test_ui_accepts_local_and_says_hello(settings):
    with make_client(settings) as tc, ui_events(tc) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and hello["tagger"] == "rules" and hello["sim"] is True


@pytest.mark.parametrize("client, headers", [
    (REMOTE, {}),
    (LOCAL, {"cf-connecting-ip": "198.51.100.1"}),
    (LOCAL, {"x-forwarded-for": "198.51.100.1"}),
    (LOCAL, {"origin": "https://evil.example"}),
])
def test_ui_rejects_non_local(settings, client, headers):
    with make_client(settings, client=client) as tc:
        with pytest.raises(WebSocketDisconnect) as exc:
            with ui_events(tc, headers=headers):
                pass
        assert exc.value.code == 1008


def test_ui_token_lets_a_remote_screen_in(settings):
    s = replace(settings, ui_token="t0ken-for-oma-tablet")
    with make_client(s, client=REMOTE) as tc:
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect("/ui"):
                pass
        with tc.websocket_connect("/ui?token=t0ken-for-oma-tablet",
                                  headers={"origin": "http://192.168.1.20:3000"}) as ws:
            assert ws.receive_json()["type"] == "hello"
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect("/ui?token=wrong"):
                pass


def test_sim_routes_need_enable_sim_and_local(settings):
    with make_client(replace(settings, enable_sim=False)) as tc:
        assert tc.post("/sim/turn", json={"text": "hello"}).status_code == 404
    with make_client(settings, client=REMOTE) as tc:
        assert tc.post("/sim/turn", json={"text": "hello"}).status_code == 403
    with make_client(settings) as tc:
        r = tc.post("/sim/turn", json={"text": "hello"}, headers={"x-forwarded-for": "1.2.3.4"})
        assert r.status_code == 403


def test_status_is_local_only_and_has_no_secrets(vonage_settings):
    with make_client(vonage_settings, client=REMOTE) as tc:
        assert tc.get("/status").status_code == 403
        assert tc.get("/health").json() == {"ok": True}
    with make_client(vonage_settings) as tc:
        body = tc.get("/status").json()
        assert body["vonage_configured"] is True
        assert "+4915100000001" not in json.dumps(body)


def test_audio_rejects_a_bad_token(settings):
    with make_client(settings) as tc:
        call_id = tc.post("/sim/call").json()["call_id"]
        with pytest.raises(WebSocketDisconnect) as exc:
            with tc.websocket_connect(f"/audio?call={call_id}&token=nope"):
                pass
        assert exc.value.code == 1008


# ---- sim call: fake police -------------------------------------------------------------------

def test_fake_police_sim_goes_green_orange_red(settings):
    with make_client(settings) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        ui.next(lambda e: e["type"] == "hello")
        call_id = None
        for text, level in FAKE_POLICE:
            r = tc.post("/sim/turn", json={"text": text, "call_id": call_id}).json()
            call_id = r["call_id"]
            assert r["turn"]["risk"]["level"] == level, text
            ev = ui.next(lambda e: e["type"] == "turn")
            assert ev["text"] == text and ev["speaker"] == "caller"
            assert ev["risk"]["level"] == level
            assert ev["tagger"] == "rules" and ev["latency_ms"] >= 0
            assert set(ev["scores"]) >= {"claims_police", "money_request"}
        orange = ui.next(lambda e: e.get("action") == "warning_played")
        assert orange["level"] == "orange" and orange["detail"].startswith("Careful. Real police")
        red = ui.next(lambda e: e.get("action") == "warning_played")
        assert red["level"] == "red" and red["detail"].startswith("This is a scam. Hang up and call 110")
        assert red["detail"].endswith("that is part of the scam.")
        assert red["via"] == "ui_only"  # sim without audio socket


def test_warning_plays_once_per_level(settings):
    with make_client(settings) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        r = tc.post("/sim/turn", json={"text": "this is the police we need your cash"}).json()
        cid = r["call_id"]
        tc.post("/sim/turn", json={"text": "bring all the money and gold today", "call_id": cid})
        tc.post("/sim/turn", json={"text": "hurry with the cash", "call_id": cid})
        ui.next(lambda e: e.get("action") == "warning_played")
        tc.post("/sim/end", json={"call_id": cid})
        ui.next(lambda e: e.get("status") == "ended")
        assert sum(1 for e in ui.seen if e.get("action") == "warning_played") == 1


def test_hangup_button(settings):
    with make_client(settings) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        cid = tc.post("/sim/call").json()["call_id"]
        assert tc.post(f"/calls/{cid}/hangup", headers={"x-forwarded-for": "1.2.3.4"}).status_code == 403
        assert tc.post("/calls/nope/hangup").status_code == 404
        assert tc.post(f"/calls/{cid}/hangup").json() == {"ok": True, "call_id": cid}
        assert ui.next(lambda e: e.get("action") == "hung_up")["detail"] == "Oma pressed hang up"
        assert ui.next(lambda e: e.get("type") == "call" and e["status"] == "ended")


def test_late_ui_gets_the_running_call(settings):
    with make_client(settings) as tc:
        cid = tc.post("/sim/turn", json={"text": "this is the police"}).json()["call_id"]
        with ui_events(tc) as ws:
            hello = ws.receive_json()
            assert [c["call_id"] for c in hello["calls"]] == [cid]
            replay = [ws.receive_json() for _ in range(3)]
            assert [e["type"] for e in replay] == ["call", "analyser", "turn"]
            assert replay[1]["analyser"] == "server"  # no phone app connected


# ---- OTP ----------------------------------------------------------------------------------------

def spoken(code: str) -> str:
    return " ".join(DIGIT_WORDS[int(d)] for d in code)


def start_relative_call(tc, ui):
    r = tc.post("/sim/turn", json={"text": "hi grandma it's me lukas"}).json()
    cid = r["call_id"]
    sent = ui.next(lambda e: e.get("action") == "otp_sent")
    assert sent["detail"] == "code sent to Lukas" and sent["via"] == "sim"
    prompt = ui.next(lambda e: e.get("action") == "warning_played")
    assert prompt["detail"] == "Ask the caller to read you the code we just sent to Lukas."
    code = tc.get(f"/sim/calls/{cid}/otp").json()["code"]
    assert len(code) == 4
    return cid, code


def test_otp_verified_turns_green(settings):
    with make_client(settings) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        cid, code = start_relative_call(tc, ui)
        r = tc.post("/sim/turn", json={"call_id": cid, "text": f"okay the code is {spoken(code)}"}).json()
        assert extract_digits(r["turn"]["text"]) == code
        assert r["turn"]["scores"]["credential_request"] == 0.0  # read-out is not a code request
        ui.next(lambda e: e.get("action") == "otp_verified")
        risk = ui.next(lambda e: e["type"] == "risk")
        assert risk["risk"]["verified_relative"] is True and risk["risk"]["level"] == "green"
        r = tc.post("/sim/turn", json={"call_id": cid, "text": "i had an accident i need money today"}).json()
        assert r["turn"]["risk"]["level"] != "red"


def test_otp_wrong_twice_goes_red(settings):
    with make_client(settings) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        cid, code = start_relative_call(tc, ui)
        wrong = "1111" if code != "1111" else "2222"
        tc.post("/sim/turn", json={"call_id": cid, "text": f"the code is {spoken(wrong)}"})
        assert ui.next(lambda e: e.get("action") in ("otp_wrong", "otp_failed"))["action"] == "otp_wrong"
        tc.post("/sim/turn", json={"call_id": cid, "text": f"sorry it is {spoken(wrong)}"})
        assert ui.next(lambda e: e.get("action") == "otp_failed")["detail"] == "wrong code twice"
        risk = ui.next(lambda e: e["type"] == "risk")
        assert risk["risk"]["level"] == "red" and risk["risk"]["score"] == 1.0
        red = ui.next(lambda e: e.get("action") == "warning_played")
        assert red["detail"].startswith("This is not Lukas.")


def test_otp_timeout_goes_red(settings):
    with make_client(settings) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        tc.app.state.mgr.otp_timeout_s = 0.3
        start_relative_call(tc, ui)
        failed = ui.next(lambda e: e.get("action") == "otp_failed", timeout=5)
        assert failed["detail"].startswith("no code within")
        assert ui.next(lambda e: e["type"] == "risk")["risk"]["level"] == "red"


def test_otp_without_a_name_goes_to_all_relatives(settings):
    with make_client(settings) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        tc.post("/sim/turn", json={"text": "hi grandma guess who"})
        sent = ui.next(lambda e: e.get("action") == "otp_sent")
        assert sent["detail"] == "code sent to your family" and sent["recipients"] == 2


def test_otp_unavailable_without_relatives(settings):
    with make_client(replace(settings, relatives={})) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        tc.post("/sim/turn", json={"text": "hi grandma it's me"})
        assert ui.next(lambda e: e.get("action", "").startswith("otp"))["action"] == "otp_unavailable"


# ---- audio pipeline (fake STT) -------------------------------------------------------------------

def test_audio_socket_to_ui_with_local_tts_back(settings):
    s = replace(settings, stt_enabled=True)
    stt = FakeTranscriber(["this is the police you must hand over your cash today"])
    with make_client(s, transcriber=stt) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        info = tc.post("/sim/call").json()
        path = urlparse(info["audio_url"])
        with tc.websocket_connect(f"{path.path}?{path.query}") as audio:
            audio.send_text(json.dumps({"event": "websocket:connected", "content-type": "audio/l16;rate=16000"}))
            pcm = tone(1.2) + silence(0.8)
            for i in range(0, len(pcm), 640):
                audio.send_bytes(pcm[i:i + 640])
            turn = ui.next(lambda e: e["type"] == "turn")
            assert turn["risk"]["level"] == "red" and turn["stt_ms"] >= 0 and "e2e_ms" in turn
            warn = ui.next(lambda e: e.get("action") == "warning_played")
            if shutil.which("say"):
                assert warn["via"] == "local_tts"
                frame = audio.receive_bytes()
                assert len(frame) == 640
            else:
                assert warn["via"] == "ui_only"
        ui.next(lambda e: e.get("type") == "call" and e["status"] == "ended", timeout=10)


# ---- mocked Vonage: the real call flow -----------------------------------------------------------

def test_real_call_flow_with_mocked_vonage(vonage_settings):
    fake = FakeVonage()
    stt = FakeTranscriber(["this is detective weber from the police", "you must hand over your cash today"])
    s = replace(vonage_settings, stt_enabled=True)
    with make_client(s, fake=fake, transcriber=stt) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        ncco = tc.get("/answer", params={"uuid": "caller-1", "from": "4915299999999", "to": "4930000000",
                                         "conversation_uuid": "CON-1"}).json()
        assert ncco == caller_ncco("snitch-caller-1")
        oma_leg = wait_for(lambda: fake.find("POST", "/v1/calls"))[0][2]
        assert oma_leg["to"] == [{"type": "phone", "number": "4917600000000"}]
        assert oma_leg["ncco"] == oma_ncco("snitch-caller-1")

        tc.post("/event", json={"uuid": "leg-1", "status": "answered", "conversation_uuid": "CON-1"})
        ws_leg = wait_for(lambda: fake.find("POST", "/v1/calls")[1:])[0][2]
        assert ws_leg["ncco"][0]["canHear"] == ["caller-1"] and ws_leg["ncco"][0]["canSpeak"] == ["leg-1"]
        uri = ws_leg["to"][0]["uri"]
        assert uri.startswith("wss://snitch-test.trycloudflare.com/audio?call=caller-1&token=")
        assert ws_leg["to"][0]["content-type"] == "audio/l16;rate=16000"

        path = urlparse(uri)
        with tc.websocket_connect(f"{path.path}?{path.query}") as audio:
            audio.send_text(json.dumps({"event": "websocket:connected"}))
            pcm = tone(1.0) + silence(0.8) + tone(1.0) + silence(0.8)
            for i in range(0, len(pcm), 640):
                audio.send_bytes(pcm[i:i + 640])
            red = ui.next(lambda e: e.get("action") == "warning_played")
            assert red["via"] == "vonage_talk" and red["level"] == "red"
            talk = wait_for(lambda: fake.find("PUT", "/v1/calls/leg-1/talk"))
            assert talk[0][2]["text"].startswith("This is a scam. Hang up and call 110 yourself.")
            assert not fake.find("PUT", "/v1/calls/caller-1/talk")  # never into the caller's leg

            assert tc.post("/calls/caller-1/hangup").json()["ok"] is True
            hangups = {r[1] for r in fake.requests if r[0] == "PUT" and r[2] == {"action": "hangup"}}
            assert hangups == {"/v1/calls/caller-1", "/v1/calls/leg-1", "/v1/calls/leg-2"}
            ui.next(lambda e: e.get("type") == "call" and e["status"] == "ended")


def test_talk_failure_falls_back_to_local_tts(vonage_settings):
    if not shutil.which("say"):
        pytest.skip("macOS say not available")
    fake = FakeVonage()
    fake.fail_talk = True
    s = replace(vonage_settings, stt_enabled=True)
    stt = FakeTranscriber(["this is the police you must hand over your cash today"])
    with make_client(s, fake=fake, transcriber=stt) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        tc.get("/answer", params={"uuid": "caller-2", "from": "491", "to": "4930"})
        wait_for(lambda: fake.find("POST", "/v1/calls"))
        tc.post("/event", json={"uuid": "leg-1", "status": "answered"})
        uri = wait_for(lambda: fake.find("POST", "/v1/calls")[1:])[0][2]["to"][0]["uri"]
        path = urlparse(uri)
        with tc.websocket_connect(f"{path.path}?{path.query}") as audio:
            pcm = tone(1.0) + silence(0.8)
            for i in range(0, len(pcm), 640):
                audio.send_bytes(pcm[i:i + 640])
            warn = ui.next(lambda e: e.get("action") == "warning_played")
            assert warn["via"] == "local_tts"
            assert len(audio.receive_bytes()) == 640


def test_caller_hangup_event_ends_the_call(vonage_settings):
    fake = FakeVonage()
    with make_client(vonage_settings, fake=fake) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        tc.get("/answer", params={"uuid": "caller-3", "from": "491", "to": "4930"})
        wait_for(lambda: fake.find("POST", "/v1/calls"))
        tc.post("/event", json={"uuid": "caller-3", "status": "completed"})
        ended = ui.next(lambda e: e.get("type") == "call" and e["status"] == "ended")
        assert ended["detail"] == "caller hung up"
        assert fake.find("PUT", "/v1/calls/leg-1")[-1][2] == {"action": "hangup"}


def test_signed_webhooks(vonage_settings):
    secret = "a-signature-secret-of-32-bytes-long!"
    s = replace(vonage_settings, vonage_signature_secret=secret)
    with make_client(s, fake=FakeVonage()) as tc:
        assert tc.get("/answer", params={"uuid": "c"}).status_code == 401
        token = jwt.encode({"iat": int(time.time()), "api_key": "k"}, secret, algorithm="HS256")
        r = tc.get("/answer", params={"uuid": "c"}, headers={"authorization": f"Bearer {token}"})
        assert r.status_code == 200
        assert tc.post("/event", json={"uuid": "c"}).status_code == 401


# ---- the tagger gets the contract's input: lowercase STT text ----------------------------------

class RecordingModel:
    """Stands in for the local model: records the exact text it is asked to tag."""

    name = "local"

    def __init__(self) -> None:
        self.seen: list[str] = []

    def scores(self, text: str) -> dict[str, float]:
        self.seen.append(text)
        return {"claims_police": 1.0} if "police" in text else {}


def test_model_input_is_normalised_whisper_text(settings):
    from server.tagger import FallbackTagger

    model = RecordingModel()
    s = replace(settings, stt_enabled=True)
    stt = FakeTranscriber(["Good afternoon.  This is Detective Weber from the Berlin POLICE."])
    app = create_app(s, tagger=FallbackTagger(model), transcriber=stt, load_stt=False)
    with TestClient(app, client=LOCAL) as tc, ui_events(tc) as ws:
        ui = UiReader(ws)
        info = tc.post("/sim/call").json()
        path = urlparse(info["audio_url"])
        with tc.websocket_connect(f"{path.path}?{path.query}") as audio:
            pcm = tone(1.2) + silence(0.8)
            for i in range(0, len(pcm), 640):
                audio.send_bytes(pcm[i:i + 640])
            turn = ui.next(lambda e: e["type"] == "turn")
        want = "good afternoon. this is detective weber from the berlin police."
        assert model.seen == [want] and turn["text"] == want and turn["tagger"] == "local"
        r = tc.post("/sim/turn", json={"text": "  Please read me the TAN!\n", "call_id": None}).json()
        assert model.seen[-1] == "please read me the tan!" == r["turn"]["text"]
