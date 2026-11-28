"use client";

import { useState } from "react";

const W = 560;
const H = 230;
const PAD = { l: 40, r: 16, t: 14, b: 26 };
const STATUS = { green: "var(--good)", orange: "var(--warning)", red: "var(--critical)" };
const THRESHOLDS = [
  { v: 0.8, label: "red 0.8" },
  { v: 0.5, label: "orange 0.5" },
];

// Scam score per caller turn (one series, so no legend: the panel title names it). Step line,
// because the score holds until the next turn. Points carry the level as a status color, and
// the tooltip spells the level out so color is never the only cue.
export default function RiskChart({ points }) {
  const [hover, setHover] = useState(null);
  const n = Math.max(points.length, 2);
  const x = (i) => PAD.l + (i * (W - PAD.l - PAD.r)) / (n - 1);
  const y = (v) => PAD.t + (1 - v) * (H - PAD.t - PAD.b);

  let d = "";
  points.forEach((p, i) => {
    d += i === 0 ? `M${x(i)},${y(p.score)}` : `H${x(i)}V${y(p.score)}`;
  });

  const onMove = (e) => {
    if (!points.length) return;
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * W;
    let best = 0;
    points.forEach((_, i) => {
      if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i;
    });
    setHover(best);
  };

  const hp = hover != null ? points[hover] : null;
  return (
    <div className="chart" style={{ position: "relative" }}>
      <svg viewBox={`0 0 ${W} ${H}`} onMouseMove={onMove} onMouseLeave={() => setHover(null)} role="img"
           aria-label={`Scam score over ${points.length} turns`}>
        {[0, 0.5, 0.8, 1].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)}
                  stroke={v === 0 ? "var(--axis)" : "var(--grid)"} strokeWidth="1"
                  strokeDasharray={v === 0.5 || v === 0.8 ? "4 4" : undefined} />
            <text x={PAD.l - 8} y={y(v) + 4} textAnchor="end" fontSize="11" fill="var(--text-muted)">{v.toFixed(1)}</text>
          </g>
        ))}
        {THRESHOLDS.map((t) => (
          <text key={t.v} x={W - PAD.r} y={y(t.v) - 5} textAnchor="end" fontSize="11" fill="var(--text-secondary)">{t.label}</text>
        ))}
        {points.length > 0 && (
          <path d={d} fill="none" stroke="var(--series-1)" strokeWidth="2" strokeLinejoin="round" />
        )}
        {hp && <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={H - PAD.b} stroke="var(--axis)" strokeWidth="1" />}
        {points.map((p, i) => (
          <circle key={i} cx={x(i)} cy={y(p.score)} r={hover === i ? 6 : 4.5}
                  fill={STATUS[p.level]} stroke="var(--surface-1)" strokeWidth="2" />
        ))}
        {points.length === 0 && (
          <text x={W / 2} y={H / 2} textAnchor="middle" fontSize="13" fill="var(--text-muted)">waiting for the first caller turn</text>
        )}
        <text x={PAD.l} y={H - 6} fontSize="11" fill="var(--text-muted)">caller turns →</text>
      </svg>
      {hp && (
        <div className="tip" style={{ left: `${(x(hover) / W) * 100}%`, top: `${(y(hp.score) / H) * 100}%` }}>
          <strong>{hp.score.toFixed(2)}</strong> {hp.level} · {hp.label}
          <div style={{ color: "var(--text-secondary)" }}>{hp.reason}</div>
        </div>
      )}
    </div>
  );
}
