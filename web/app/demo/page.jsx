"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import RiskChart from "../RiskChart";
import { LEVEL_LABEL, simTurn, useSnitch } from "@/lib/useSnitch";

const CLAIMS = new Set(["claims_relative", "claims_police", "claims_bank", "claims_official"]);
const ASKS = new Set(["money_request", "credential_request", "pickup"]);

const DEMO_SCRIPT = [
  "good afternoon this is detective weber from the berlin police",
  "we arrested a gang of burglars and your address was on their list",
  "this is confidential do not tell anyone not even your family and stay on the line",
  "your money is not safe at the bank you must withdraw your cash today",
  "our officer will come by your house in one hour to collect it",
];

function pct(values, p) {
  if (!values.length) return null;
  const s = [...values].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.floor(p * s.length))];
}

function Ms({ v }) {
  return v == null ? "–" : `${Math.round(v)} ms`;
}

function chipClass(tag) {
  if (tag === "none") return "chip none";
  if (CLAIMS.has(tag)) return "chip claim";
  if (ASKS.has(tag)) return "chip ask";
  return "chip";
}

export default function Demo() {
  const { connected, hello, current } = useSnitch();
  const listRef = useRef(null);
  const [running, setRunning] = useState(false);

  const turns = current?.turns || [];
  const actions = current?.actions || [];
  const risk = current?.risk || { level: "green", score: 0, reason: "no call" };

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [turns.length]);

  const lat = useMemo(() => {
    const tag = turns.map((t) => t.latency_ms);
    const stt = turns.filter((t) => t.stt_ms > 0).map((t) => t.stt_ms);
    const e2e = turns.filter((t) => t.e2e_ms != null).map((t) => t.e2e_ms);
    const sources = [...new Set(turns.map((t) => t.tagger))].join(" + ") || hello?.tagger || "–";
    return { tag50: pct(tag, 0.5), tag95: pct(tag, 0.95), stt50: pct(stt, 0.5), e2e50: pct(e2e, 0.5), sources };
  }, [turns, hello]);

  const runDemo = async () => {
    setRunning(true);
    try {
      let callId = null;
      for (const line of DEMO_SCRIPT) {
        const r = await simTurn(line, callId);
        callId = r.call_id;
        await new Promise((ok) => setTimeout(ok, 2200));
      }
    } catch (e) {
      console.error(e);
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="demo">
      <header>
        <h1>Snitch</h1>
        <span className="pill"><span className="dot" style={{ background: connected ? "var(--good)" : "var(--critical)" }} />
          {connected ? "live" : "reconnecting…"}</span>
        <span className="pill">mode: {hello?.analysis_mode || "–"}</span>
        <span className="pill"><span className="dot" style={{ background: hello?.phone_connected ? "var(--good)" : "var(--text-muted)" }} />
          phone app {hello?.phone_connected ? "connected" : "not connected"}</span>
        <span className="pill">laptop tagger: {hello?.tagger || "–"} · STT {hello?.stt_ready ? "ready" : "loading / off"}</span>
        {current && <span className="pill">call {current.sim ? "(sim) " : ""}{current.from || current.id} · {current.status}</span>}
        {current?.analyser && (
          <span className={`pill analyser analyser-${current.analyser}`} title={current.analyserReason}>
            analysing on {current.analyser === "phone" ? "the phone" : "the laptop"}
            {current.analyserReason ? ` · ${current.analyserReason}` : ""}
          </span>
        )}
        <div className="grow" />
        {hello?.sim && (
          <div className="toolbar">
            <button className="btn" disabled={running} onClick={runDemo}>{running ? "running…" : "Run fake-police text demo"}</button>
          </div>
        )}
        <div className={`risk-head level-${risk.level}`}>
          <span className="level-badge">{LEVEL_LABEL[risk.level]}</span>
          <span className="score">{(risk.score ?? 0).toFixed(2)}</span>
          <span className="reason">{risk.reason}</span>
        </div>
      </header>

      <main>
        <section className="panel">
          <h2><span>Live transcript (caller)</span><span>{turns.length} turns · memory only</span></h2>
          <div className="transcript" ref={listRef}>
            {turns.length === 0 && <div className="empty">No caller turns yet. Call the Vonage number, or run a sim.</div>}
            {turns.map((t) => (
              <div key={t.turn} className={`turn level-${t.risk.level}`}>
                <div className="bar" title={t.risk.level} />
                <div>
                  <div className="text">{t.text}</div>
                  <div className="meta">
                    <span className={`level-badge level-${t.risk.level}`} style={{ padding: "1px 8px", fontSize: 12 }}>
                      {LEVEL_LABEL[t.risk.level]} {t.risk.score.toFixed(2)}
                    </span>
                    {t.tags.map((tag) => <span key={tag} className={chipClass(tag)}>{tag}</span>)}
                    <span className="lat">
                      {t.analysed_on === "phone" ? "on phone · " : ""}{t.tagger} {Math.round(t.latency_ms)} ms{t.stt_ms ? ` · stt ${Math.round(t.stt_ms)} ms` : ""}
                      {t.e2e_ms != null ? ` · on screen ${Math.round(t.e2e_ms)} ms after speech` : ""}
                    </span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </section>

        <div className="side">
          <section className="panel">
            <h2><span>Scam score per caller turn</span><span>orange ≥ 0.5 · red ≥ 0.8</span></h2>
            <RiskChart points={current?.curve || []} />
          </section>

          <section className="panel">
            <h2><span>Latency</span><span>{lat.sources}</span></h2>
            <div className="stats">
              <div className="stat"><div className="v"><Ms v={lat.tag50} /></div><div className="k">tagger p50</div></div>
              <div className="stat"><div className="v"><Ms v={lat.tag95} /></div><div className="k">tagger p95</div></div>
              <div className="stat"><div className="v"><Ms v={lat.stt50} /></div><div className="k">whisper p50</div></div>
              <div className="stat"><div className="v"><Ms v={lat.e2e50} /></div><div className="k">speech end → screen p50</div></div>
            </div>
          </section>

          <section className="panel">
            <h2><span>Actions</span><span>{actions.length}</span></h2>
            <div className="actions">
              {actions.length === 0 && <div className="empty">Warnings, code checks and hang-ups show up here.</div>}
              {actions.map((a, i) => (
                <div key={i} className="action">
                  <span className="name">{a.action}</span>
                  <span>
                    {a.level && <span className={`level-badge level-${a.level}`} style={{ padding: "0 7px", fontSize: 12, marginRight: 6 }}>{LEVEL_LABEL[a.level]}</span>}
                    {a.detail}
                    {a.via && <span className="via"> · via {a.via}</span>}
                  </span>
                </div>
              ))}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
