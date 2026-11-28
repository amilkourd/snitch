"use client";

import { useEffect, useRef, useState } from "react";
import { hangUp, useSnitch } from "@/lib/useSnitch";

const TEXT = {
  idle: { icon: "☎", status: "No call" },
  green: { icon: "✓", status: "All clear" },
  orange: { icon: "!", status: "Careful" },
  red: { icon: "✕", status: "Scam! Hang up" },
};

// Oma's screen: one colour, one sentence, one button. Snitch never hangs up by itself.
export default function Oma() {
  const { connected, current } = useSnitch();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lastLevel = useRef("green");

  const live = current && !current.ended ? current : null;
  const level = live ? live.risk.level : "idle";
  const t = TEXT[level];

  useEffect(() => {
    if (!live) return;
    const prev = lastLevel.current;
    lastLevel.current = level;
    if (level !== prev && (level === "orange" || level === "red") && navigator.vibrate) {
      navigator.vibrate(level === "red" ? [500, 200, 500, 200, 500] : [400]);
    }
  }, [level, live]);

  const onHangUp = async () => {
    if (!live) return;
    setBusy(true);
    setError("");
    try {
      await hangUp(live.id);
    } catch (e) {
      setError(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  let sub = "";
  if (live?.otp?.state === "pending") sub = `Waiting for the code: ${live.otp.detail}`;
  if (live?.otp?.state === "verified") sub = "Family member confirmed by code.";
  if (live?.otp?.state === "failed") sub = "The code check failed.";
  const warning = live?.lastWarning?.detail;

  return (
    <div className={`oma ${level}`}>
      <div>
        <div className="icon" aria-hidden>{t.icon}</div>
        <h1 className="status">{t.status}</h1>
        {warning && <p className="warning">{warning}</p>}
        {sub && <p className="sub">{sub}</p>}
        {!live && current?.ended && <p className="sub">Call ended.</p>}
      </div>
      <div>
        {live && (
          <button className="hangup" onClick={onHangUp} disabled={busy}>
            {busy ? "Hanging up…" : "Hang up"}
          </button>
        )}
        {error && <p className="sub">{error}</p>}
        <p className="foot">{connected ? "Snitch is listening on this line." : "Snitch is reconnecting…"}</p>
      </div>
    </div>
  );
}
