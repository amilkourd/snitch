"""ClickHouse event log over HTTP. Fire-and-forget with a 1 s timeout: a slow or missing
ClickHouse never blocks or breaks a call.

Hard rule: no transcript text and no audio here. Rows carry timestamps, call IDs, phone
numbers, tags, scores, risk level, latency and action names only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import httpx

from server.config import Settings

log = logging.getLogger(__name__)

TIMEOUT_S = 1.0

SCHEMA = (
    "CREATE DATABASE IF NOT EXISTS {db}",
    """CREATE TABLE IF NOT EXISTS {db}.calls (
        ts DateTime64(3, 'UTC'), call_id String, event LowCardinality(String),
        from_number String, to_number String, level LowCardinality(String),
        score Float32, sim UInt8
    ) ENGINE = MergeTree ORDER BY (call_id, ts)""",
    """CREATE TABLE IF NOT EXISTS {db}.turns (
        ts DateTime64(3, 'UTC'), call_id String, turn UInt32, tags Array(String),
        scores Map(String, Float32), level LowCardinality(String), score Float32,
        claim LowCardinality(String), tagger LowCardinality(String),
        latency_ms Float32, stt_ms Float32, sim UInt8
    ) ENGINE = MergeTree ORDER BY (call_id, ts)""",
    """CREATE TABLE IF NOT EXISTS {db}.actions (
        ts DateTime64(3, 'UTC'), call_id String, action LowCardinality(String),
        detail String, via LowCardinality(String), ok UInt8, sim UInt8
    ) ENGINE = MergeTree ORDER BY (call_id, ts)""",
)

# Columns allowed per table. Anything else (like "text") is dropped before sending.
COLUMNS: dict[str, frozenset[str]] = {
    "calls": frozenset({"ts", "call_id", "event", "from_number", "to_number", "level", "score", "sim"}),
    "turns": frozenset({"ts", "call_id", "turn", "tags", "scores", "level", "score", "claim",
                        "tagger", "latency_ms", "stt_ms", "sim"}),
    "actions": frozenset({"ts", "call_id", "action", "detail", "via", "ok", "sim"}),
}


def _ts(t: float | None = None) -> str:
    t = time.time() if t is None else t
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t)) + f".{int((t % 1) * 1000):03d}"


def clean_row(table: str, row: dict[str, Any]) -> dict[str, Any]:
    allowed = COLUMNS[table]
    out = {k: v for k, v in row.items() if k in allowed}
    out.setdefault("ts", _ts())
    return out


class Store:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._s = settings
        self._enabled = settings.clickhouse_enabled and bool(settings.clickhouse_url)
        self._client = httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport)
        self._tasks: set[asyncio.Task[None]] = set()
        self._warned = False
        self.ready = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def _post(self, query: str, body: str = "") -> bool:
        params = {"query": query}
        auth = (self._s.clickhouse_user, self._s.clickhouse_password) if self._s.clickhouse_user else None
        try:
            resp = await self._client.post(self._s.clickhouse_url, params=params, content=body, auth=auth)
            resp.raise_for_status()
            return True
        except httpx.HTTPError as exc:
            if not self._warned:
                log.warning("ClickHouse unavailable (%s); events are not logged", type(exc).__name__)
                self._warned = True
            return False

    async def init(self) -> None:
        if not self._enabled:
            return
        for stmt in SCHEMA:
            if not await self._post(stmt.format(db=self._s.clickhouse_db)):
                return
        self.ready = True
        self._warned = False
        log.info("ClickHouse ready (%s)", self._s.clickhouse_db)

    def _spawn(self, coro: Any) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def insert(self, table: str, row: dict[str, Any]) -> None:
        """Fire-and-forget insert of one row."""
        if not self._enabled or not self.ready:
            return
        data = json.dumps(clean_row(table, row))
        query = f"INSERT INTO {self._s.clickhouse_db}.{table} FORMAT JSONEachRow"
        self._spawn(self._post(query, data))

    def call_event(self, call_id: str, event: str, *, from_number: str = "", to_number: str = "",
                   level: str = "green", score: float = 0.0, sim: bool = False) -> None:
        self.insert("calls", {"call_id": call_id, "event": event, "from_number": from_number,
                              "to_number": to_number, "level": level, "score": score, "sim": int(sim)})

    def turn(self, call_id: str, turn: int, tags: list[str], scores: dict[str, float], level: str,
             score: float, claim: str, tagger: str, latency_ms: float, stt_ms: float, sim: bool) -> None:
        self.insert("turns", {"call_id": call_id, "turn": turn, "tags": tags,
                              "scores": {k: round(v, 4) for k, v in scores.items()},
                              "level": level, "score": score, "claim": claim, "tagger": tagger,
                              "latency_ms": latency_ms, "stt_ms": stt_ms, "sim": int(sim)})

    def action(self, call_id: str, action: str, detail: str, via: str = "", ok: bool = True,
               sim: bool = False) -> None:
        self.insert("actions", {"call_id": call_id, "action": action, "detail": detail,
                                "via": via, "ok": int(ok), "sim": int(sim)})

    async def aclose(self) -> None:
        if self._tasks:
            await asyncio.wait(list(self._tasks), timeout=TIMEOUT_S)
        await self._client.aclose()
