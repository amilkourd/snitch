import Link from "next/link";

export default function Home() {
  return (
    <main style={{ padding: 40, fontSize: 20, lineHeight: 1.8 }}>
      <h1 style={{ margin: 0 }}>Snitch</h1>
      <p style={{ color: "var(--text-secondary)" }}>Local scam-call guard. Pick a screen:</p>
      <ul>
        <li><Link href="/demo">/demo</Link> — big screen: live transcript, tactic tags, risk curve, actions, latency</li>
        <li><Link href="/oma">/oma</Link> — Oma&apos;s screen: red or green, the warning, one hang-up button</li>
      </ul>
    </main>
  );
}
