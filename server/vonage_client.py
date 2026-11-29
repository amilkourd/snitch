"""Vonage REST client: plain httpx with an RS256 application JWT (PyJWT), no SDK.

Every call has a timeout and raises VonageError on failure; callers catch it, show it in the UI
and keep the call alive. NCCO builders are pure functions so they can be unit-tested.

Endpoints (checked against the Vonage docs MCP):
  POST /v1/calls                 create a leg (phone or websocket) with an inline NCCO
  PUT  /v1/calls/{uuid}          {"action": "hangup"}
  PUT  /v1/calls/{uuid}/talk     TTS into that leg only
  POST /v1/messages              SMS via the Messages API (OTP option B)
  POST /v2/verify, /v2/verify/{request_id}   Verify v2 (OTP option A)
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import httpx
import jwt

from server.config import Settings

log = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(5.0, connect=3.0)
JWT_TTL_S = 900
AUDIO_CONTENT_TYPE = "audio/l16;rate=16000"


class VonageError(RuntimeError):
    pass


# ---- NCCO builders ----------------------------------------------------------------------------

def conversation_name(caller_uuid: str) -> str:
    return f"snitch-{caller_uuid}"


def caller_ncco(name: str) -> list[dict[str, Any]]:
    """Inbound caller: joins the named conversation and ends it when they hang up."""
    return [{"action": "conversation", "name": name, "startOnEnter": True, "endOnExit": True}]


def oma_ncco(name: str) -> list[dict[str, Any]]:
    """Oma's leg: joins the same conversation; the call ends when she hangs up."""
    return [{"action": "conversation", "name": name, "startOnEnter": True, "endOnExit": True}]


def websocket_ncco(name: str, caller_uuid: str, oma_uuid: str) -> list[dict[str, Any]]:
    """The audio socket hears only the caller and can speak only to Oma."""
    return [{
        "action": "conversation",
        "name": name,
        "canHear": [caller_uuid],
        "canSpeak": [oma_uuid],
    }]


def websocket_endpoint(uri: str, call_id: str) -> dict[str, Any]:
    return {
        "type": "websocket",
        "uri": uri,
        "content-type": AUDIO_CONTENT_TYPE,
        "headers": {"call_id": call_id},
    }


def e164_digits(number: str) -> str:
    """Vonage wants E.164 without "+" or "00"."""
    digits = "".join(ch for ch in number if ch.isdigit())
    return digits[2:] if digits.startswith("00") else digits


# ---- client -----------------------------------------------------------------------------------

class VonageClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._s = settings
        self._base = settings.vonage_api_base
        self._client = httpx.AsyncClient(timeout=TIMEOUT, transport=transport)
        self._key: str | None = None
        self._jwt: str | None = None
        self._jwt_exp = 0.0

    @property
    def configured(self) -> bool:
        return self._s.vonage_configured

    async def aclose(self) -> None:
        await self._client.aclose()

    def _token(self) -> str:
        now = time.time()
        if self._jwt and now < self._jwt_exp - 60:
            return self._jwt
        if self._key is None:
            try:
                self._key = self._s.private_key_file.read_text()
            except OSError as exc:
                raise VonageError("private key not readable") from exc
        iat = int(now)
        claims = {
            "application_id": self._s.vonage_application_id,
            "iat": iat,
            "exp": iat + JWT_TTL_S,
            "jti": str(uuid.uuid4()),
        }
        self._jwt = jwt.encode(claims, self._key, algorithm="RS256")
        self._jwt_exp = iat + JWT_TTL_S
        return self._jwt

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        if not self.configured:
            raise VonageError("Vonage is not configured")
        try:
            resp = await self._client.request(
                method, self._base + path, json=body,
                headers={"Authorization": f"Bearer {self._token()}"},
            )
        except httpx.HTTPError as exc:
            raise VonageError(f"{method} {path}: {type(exc).__name__}") from exc
        return resp

    @staticmethod
    def _check(resp: httpx.Response, what: str) -> None:
        if resp.status_code >= 400:
            # Vonage error bodies carry a title/detail; never include request data.
            try:
                info = resp.json()
                detail = info.get("title") or info.get("detail") or ""
            except ValueError:
                detail = ""
            raise VonageError(f"{what}: HTTP {resp.status_code} {detail}".strip())

    # -- voice --

    async def create_phone_leg(self, to: str, ncco: list[dict[str, Any]]) -> str:
        body = {
            "to": [{"type": "phone", "number": e164_digits(to)}],
            "from": {"type": "phone", "number": e164_digits(self._s.vonage_number)},
            "ncco": ncco,
            "event_url": [self._s.public_url.rstrip("/") + "/event"],
        }
        resp = await self._request("POST", "/v1/calls", body)
        self._check(resp, "create call")
        return str(resp.json()["uuid"])

    async def create_websocket_leg(self, uri: str, call_id: str, ncco: list[dict[str, Any]]) -> str:
        body = {
            "to": [websocket_endpoint(uri, call_id)],
            "from": {"type": "phone", "number": e164_digits(self._s.vonage_number)},
            "ncco": ncco,
            "event_url": [self._s.public_url.rstrip("/") + "/event"],
        }
        resp = await self._request("POST", "/v1/calls", body)
        self._check(resp, "create websocket leg")
        return str(resp.json()["uuid"])

    async def talk(self, leg_uuid: str, text: str) -> None:
        body = {
            "text": text,
            "language": self._s.warning_language,
            "style": self._s.warning_style,
            "loop": 1,
            "level": "1",
        }
        resp = await self._request("PUT", f"/v1/calls/{leg_uuid}/talk", body)
        self._check(resp, "talk")

    async def hangup(self, leg_uuid: str) -> None:
        resp = await self._request("PUT", f"/v1/calls/{leg_uuid}", {"action": "hangup"})
        if resp.status_code in (400, 404):
            # Already gone; hanging up twice is fine.
            log.info("hangup %s: leg already ended (HTTP %s)", leg_uuid, resp.status_code)
            return
        self._check(resp, "hangup")

    # -- OTP option B: Messages API SMS --

    async def send_sms(self, to: str, text: str) -> str:
        body = {
            "message_type": "text",
            "channel": "sms",
            "to": e164_digits(to),
            "from": self._s.sms_from or e164_digits(self._s.vonage_number),
            "text": text,
        }
        resp = await self._request("POST", "/v1/messages", body)
        self._check(resp, "send sms")
        return str(resp.json().get("message_uuid", ""))

    # -- OTP option A: Verify v2 --

    async def verify_start(self, to: str, code_length: int = 4) -> str:
        body = {
            "brand": self._s.otp_brand[:18],
            "code_length": code_length,
            "channel_timeout": 60,
            "workflow": [{"channel": "sms", "to": e164_digits(to)}],
        }
        resp = await self._request("POST", "/v2/verify", body)
        self._check(resp, "verify start")
        return str(resp.json()["request_id"])

    async def verify_check(self, request_id: str, code: str) -> bool:
        """True on the right code, False on a wrong one. Raises VonageError otherwise."""
        resp = await self._request("POST", f"/v2/verify/{request_id}", {"code": code})
        if resp.status_code == 200:
            return True
        if resp.status_code in (400, 410):  # wrong code / too many wrong codes
            return False
        self._check(resp, "verify check")
        return False


# ---- signed webhooks (optional) ---------------------------------------------------------------

def verify_signed_webhook(auth_header: str | None, secret: str) -> bool:
    """Vonage signs webhooks with an HS256 JWT in `Authorization: Bearer ...`."""
    if not auth_header or not auth_header.lower().startswith("bearer "):
        return False
    token = auth_header.split(" ", 1)[1].strip()
    try:
        jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["iat"]}, leeway=300)
    except jwt.PyJWTError:
        return False
    return True
