"""Shared fixtures: settings without real services, a recording fake Vonage, a UI reader."""

from __future__ import annotations

import json
import queue
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from server.config import Settings

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.7", 50000)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        enable_sim=True,
        stt_enabled=False,
        clickhouse_enabled=False,
        tagger="rules",
        relatives={"Lukas": "+4915100000001", "Lena": "+4915100000002"},
        vonage_application_id="",
        vonage_private_key_path="/nonexistent/private.key",
        vonage_api_base="https://vonage.invalid",  # never the real API, even with a real .env
    )


@pytest.fixture
def private_key(tmp_path: Path) -> Path:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path / "private.key"
    path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    return path


@pytest.fixture
def vonage_settings(settings: Settings, private_key: Path) -> Settings:
    return replace(
        settings,
        enable_sim=False,
        vonage_application_id="app-123",
        vonage_private_key_path=str(private_key),
        vonage_number="+4930000000",
        oma_number="+4917600000000",
        public_url="https://snitch-test.trycloudflare.com",
    )


class FakeVonage:
    """httpx MockTransport handler that records every request."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, Any]] = []
        self._leg = 0
        self.fail_talk = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, request.url.path, body))
        if request.method == "POST" and request.url.path == "/v1/calls":
            self._leg += 1
            return httpx.Response(201, json={"uuid": f"leg-{self._leg}", "status": "started"})
        if request.url.path.endswith("/talk"):
            if self.fail_talk:
                return httpx.Response(500, json={"title": "boom"})
            return httpx.Response(200, json={"message": "Talk started"})
        if request.method == "PUT" and request.url.path.startswith("/v1/calls/"):
            return httpx.Response(204)
        if request.url.path == "/v1/messages":
            return httpx.Response(202, json={"message_uuid": "m-1"})
        return httpx.Response(404, json={"title": "not mocked"})

    def find(self, method: str, path_part: str) -> list[tuple[str, str, Any]]:
        return [r for r in self.requests if r[0] == method and path_part in r[1]]


def wait_for(cond: Callable[[], Any], timeout: float = 5.0) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = cond()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("condition not met in time")


class UiReader:
    """Reads a TestClient websocket in a thread so tests can wait with a timeout."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.q: queue.Queue[dict[str, Any]] = queue.Queue()
        self.seen: list[dict[str, Any]] = []
        self._unmatched: list[dict[str, Any]] = []
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self) -> None:
        try:
            while True:
                self.q.put(self.ws.receive_json())
        except Exception:
            return

    def next(self, pred: Callable[[dict[str, Any]], bool], timeout: float = 5.0) -> dict[str, Any]:
        """The next event (in arrival order) matching pred, including ones skipped earlier."""
        for i, ev in enumerate(self._unmatched):
            if pred(ev):
                return self._unmatched.pop(i)
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise AssertionError(f"no matching UI event; saw {[e.get('type') for e in self.seen]}")
            try:
                ev = self.q.get(timeout=left)
            except queue.Empty:
                continue
            self.seen.append(ev)
            if pred(ev):
                return ev
            self._unmatched.append(ev)
