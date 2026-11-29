"use client";

// Live state from the backend's /ui websocket. Everything stays in browser memory; nothing is
// stored. Event shapes: GEMINI.md ("turn", "action") plus "call", "risk", "hello", "analyser"
// (who analyses a call: the phone app or the laptop) and "phone" (app connected or not).

import { useEffect, useReducer, useRef, useState } from "react";

export function backendConfig() {
  if (typeof window === "undefined") return { http: "", ws: "", token: "" };
  const params = new URLSearchParams(window.location.search);
  const token = params.get("token") || "";
  const http =
    process.env.NEXT_PUBLIC_BACKEND_URL ||
    `${window.location.protocol}//${window.location.hostname}:8000`;
  const ws = http.replace(/^http/, "ws") + "/ui" + (token ? `?token=${encodeURIComponent(token)}` : "");
  return { http, ws, token };
}

const initial = { hello: null, calls: {}, order: [] };

function blankCall(id, extra = {}) {
  return {
    id,
    status: "ringing",
    from: "",
    sim: false,
    startedAt: Date.now() / 1000,
    turns: [],
    actions: [],
    curve: [], // {t, score, level, label}
    risk: { level: "green", score: 0, claim: "none", reason: "no tactic yet" },
    lastWarning: null,
    otp: null, // {state, detail}
    analyser: null, // "phone" | "server"
    analyserReason: "",
    ended: false,
    ...extra,
  };
}

function withCall(state, id, fn) {
  const existing = state.calls[id] || blankCall(id);
  const updated = fn(existing);
  const order = state.order.includes(id) ? state.order : [...state.order, id];
  return { ...state, calls: { ...state.calls, [id]: updated }, order };
}

function reducer(state, ev) {
  if (ev.type === "reset") return initial;
  if (ev.type === "hello") {
    let next = { ...state, hello: ev };
    for (const c of ev.calls || []) {
      next = withCall(next, c.call_id, (call) => ({
        ...call,
        status: c.status,
        from: c.from,
        sim: c.sim,
        startedAt: c.started_at,
        risk: c.risk,
        analyser: c.analyser ?? call.analyser,
        analyserReason: c.analyser_reason ?? call.analyserReason,
      }));
    }
    return next;
  }
  if (ev.type === "status") return { ...state, hello: { ...(state.hello || {}), ...ev, type: "hello" } };
  if (ev.type === "phone") return { ...state, hello: { ...(state.hello || {}), phone_connected: ev.connected } };
  const id = ev.call_id;
  if (!id) return state;
  switch (ev.type) {
    case "call":
      return withCall(state, id, (c) => ({
        ...c,
        status: ev.status,
        from: ev.from ?? c.from,
        sim: ev.sim ?? c.sim,
        ended: c.ended || ev.status === "ended",
        endReason: ev.status === "ended" ? ev.detail : c.endReason,
        error: ev.status === "error" ? ev.detail : c.error,
      }));
    case "turn":
      return withCall(state, id, (c) => {
        if (c.turns.some((t) => t.turn === ev.turn)) return c; // replayed
        return {
          ...c,
          turns: [...c.turns, ev],
          risk: ev.risk,
          curve: [...c.curve, { t: ev.ts, score: ev.risk.score, level: ev.risk.level, label: `turn ${ev.turn}`, reason: ev.risk.reason }],
        };
      });
    case "analyser":
      return withCall(state, id, (c) => ({ ...c, analyser: ev.analyser, analyserReason: ev.reason || "" }));
    case "risk":
      return withCall(state, id, (c) => ({
        ...c,
        risk: ev.risk,
        curve: [...c.curve, { t: ev.ts, score: ev.risk.score, level: ev.risk.level, label: "code check", reason: ev.risk.reason }],
      }));
    case "action":
      return withCall(state, id, (c) => {
        if (c.actions.some((a) => a.ts === ev.ts && a.action === ev.action)) return c;
        const next = { ...c, actions: [...c.actions, ev] };
        if (ev.action === "warning_played") next.lastWarning = ev;
        if (ev.action === "otp_sent") next.otp = { state: "pending", detail: ev.detail, relative: ev.relative };
        if (ev.action === "otp_verified") next.otp = { state: "verified", detail: ev.detail };
        if (ev.action === "otp_failed") next.otp = { state: "failed", detail: ev.detail };
        if (ev.action === "otp_wrong") next.otp = { ...(c.otp || {}), state: "pending", detail: ev.detail };
        return next;
      });
    default:
      return state;
  }
}

export function useSnitch() {
  const [state, dispatch] = useReducer(reducer, initial);
  const [connected, setConnected] = useState(false);
  const retry = useRef(0);

  useEffect(() => {
    let ws = null;
    let timer = null;
    let stopped = false;

    const open = () => {
      const { ws: url } = backendConfig();
      ws = new WebSocket(url);
      ws.onopen = () => {
        retry.current = 0;
        setConnected(true);
        dispatch({ type: "reset" });
      };
      ws.onmessage = (msg) => {
        try {
          dispatch(JSON.parse(msg.data));
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = () => {
        setConnected(false);
        if (stopped) return;
        const delay = Math.min(5000, 500 * 2 ** retry.current++);
        timer = setTimeout(open, delay);
      };
      ws.onerror = () => ws && ws.close();
    };
    open();
    return () => {
      stopped = true;
      clearTimeout(timer);
      if (ws) ws.close();
    };
  }, []);

  // The call on screen: the newest live call, else the newest one that ended.
  const ids = [...state.order].reverse();
  const liveId = ids.find((id) => !state.calls[id]?.ended);
  const current = state.calls[liveId || ids[0]] || null;

  return { connected, hello: state.hello, calls: state.calls, current };
}

export async function hangUp(callId) {
  const { http, token } = backendConfig();
  const res = await fetch(`${http}/calls/${encodeURIComponent(callId)}/hangup`, {
    method: "POST",
    headers: token ? { "X-UI-Token": token } : {},
  });
  if (!res.ok) throw new Error(`hang-up failed (${res.status})`);
  return res.json();
}

export async function simTurn(text, callId) {
  const { http, token } = backendConfig();
  const res = await fetch(`${http}/sim/turn`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(token ? { "X-UI-Token": token } : {}) },
    body: JSON.stringify({ text, call_id: callId || null }),
  });
  if (!res.ok) throw new Error(`sim failed (${res.status})`);
  return res.json();
}

export const LEVEL_LABEL = { green: "Green", orange: "Orange", red: "Red" };
