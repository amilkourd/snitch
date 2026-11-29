import asyncio
import time

import httpx
import jwt
import pytest

from server.vonage_client import (
    AUDIO_CONTENT_TYPE,
    VonageClient,
    VonageError,
    caller_ncco,
    conversation_name,
    e164_digits,
    oma_ncco,
    verify_signed_webhook,
    websocket_endpoint,
    websocket_ncco,
)
from tests.conftest import FakeVonage


def test_conversation_name():
    assert conversation_name("abc-123") == "snitch-abc-123"


def test_caller_and_oma_ncco_join_the_same_conversation():
    name = conversation_name("abc")
    for ncco in (caller_ncco(name), oma_ncco(name)):
        assert ncco == [{"action": "conversation", "name": name, "startOnEnter": True, "endOnExit": True}]


def test_websocket_ncco_hears_only_the_caller_and_speaks_only_to_oma():
    ncco = websocket_ncco("snitch-c", "caller-uuid", "oma-uuid")
    assert ncco == [{"action": "conversation", "name": "snitch-c",
                     "canHear": ["caller-uuid"], "canSpeak": ["oma-uuid"]}]


def test_websocket_endpoint():
    ep = websocket_endpoint("wss://x/audio?call=c&token=t", "c")
    assert ep == {"type": "websocket", "uri": "wss://x/audio?call=c&token=t",
                  "content-type": "audio/l16;rate=16000", "headers": {"call_id": "c"}}
    assert AUDIO_CONTENT_TYPE == "audio/l16;rate=16000"


@pytest.mark.parametrize("raw, out", [("+49 151 000", "49151000"), ("004930123", "4930123"), ("4930", "4930")])
def test_e164_digits(raw, out):
    assert e164_digits(raw) == out


def _client(vonage_settings, fake):
    return VonageClient(vonage_settings, transport=httpx.MockTransport(fake))


def test_requests_and_jwt(vonage_settings, private_key):
    fake = FakeVonage()
    seen_auth = []

    def handler(request):
        seen_auth.append(request.headers["authorization"])
        return fake(request)

    async def go():
        c = VonageClient(vonage_settings, transport=httpx.MockTransport(handler))
        oma = await c.create_phone_leg("+49 176 00000000", oma_ncco("snitch-c"))
        ws = await c.create_websocket_leg("wss://h/audio?call=c&token=t", "c", websocket_ncco("snitch-c", "c", oma))
        await c.talk(oma, "Careful.")
        await c.hangup(oma)
        await c.send_sms("+4915100000001", "code 1234")
        await c.aclose()
        return oma, ws

    oma, ws = asyncio.run(go())
    assert (oma, ws) == ("leg-1", "leg-2")
    create = fake.find("POST", "/v1/calls")
    assert create[0][2]["to"] == [{"type": "phone", "number": "4917600000000"}]
    assert create[0][2]["from"] == {"type": "phone", "number": "4930000000"}
    assert create[0][2]["event_url"] == ["https://snitch-test.trycloudflare.com/event"]
    assert create[1][2]["to"][0]["type"] == "websocket"
    assert create[1][2]["ncco"][0]["canSpeak"] == ["leg-1"]
    talk = fake.find("PUT", "/v1/calls/leg-1/talk")[0][2]
    assert talk["text"] == "Careful." and talk["language"] == "en-GB"
    assert fake.find("PUT", "/v1/calls/leg-1")[-1][2] == {"action": "hangup"}
    sms = fake.find("POST", "/v1/messages")[0][2]
    assert sms == {"message_type": "text", "channel": "sms", "to": "4915100000001",
                   "from": "4930000000", "text": "code 1234"}

    token = seen_auth[0].split(" ", 1)[1]
    assert jwt.get_unverified_header(token)["alg"] == "RS256"
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["application_id"] == "app-123" and claims["exp"] > time.time()


def test_errors_raise_vonage_error(vonage_settings):
    async def go():
        c = VonageClient(vonage_settings, transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"title": "Unauthorized"})))
        with pytest.raises(VonageError, match="401"):
            await c.talk("x", "hi")
        c2 = VonageClient(vonage_settings, transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("t"))))
        with pytest.raises(VonageError):
            await c2.create_phone_leg("+491", [])

    asyncio.run(go())


def test_not_configured_raises(settings):
    async def go():
        with pytest.raises(VonageError, match="not configured"):
            await VonageClient(settings).talk("x", "hi")

    asyncio.run(go())


def test_verify_check_codes(vonage_settings):
    codes = iter([200, 400, 410])

    def handler(request):
        return httpx.Response(next(codes), json={"status": "x"})

    async def go():
        c = VonageClient(vonage_settings, transport=httpx.MockTransport(handler))
        return [await c.verify_check("r", "1234") for _ in range(3)]

    assert asyncio.run(go()) == [True, False, False]


def test_signed_webhook():
    secret = "s3cret-signature-secret-32-bytes-long"
    good = jwt.encode({"iat": int(time.time()), "api_key": "k"}, secret, algorithm="HS256")
    bad = jwt.encode({"iat": int(time.time())}, "another-secret-that-is-32-bytes-long", algorithm="HS256")
    assert verify_signed_webhook(f"Bearer {good}", secret)
    assert not verify_signed_webhook(f"Bearer {bad}", secret)
    assert not verify_signed_webhook(None, secret)
    assert not verify_signed_webhook("Basic abc", secret)
