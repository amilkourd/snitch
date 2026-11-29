// Port of server/risk.py (functions agent, branch app at 4e4717b): the
// docs/CONTRACT.md scam score with the context prior on the ask. Keep in lockstep with risk.py:
// test/risk.test.ts checks this file against fixtures produced by the Python original.

export const TACTICS = [
  'claims_relative',
  'claims_police',
  'claims_bank',
  'claims_official',
  'shock',
  'urgency',
  'secrecy',
  'money_request',
  'credential_request',
  'pickup',
] as const;
export type Tactic = (typeof TACTICS)[number];
export type Scores = Record<Tactic, number>;
export type Level = 'green' | 'orange' | 'red';
export type Claim = 'relative' | 'police' | 'bank' | 'official' | 'none';

export const ON_THRESHOLD = 0.5;
export const ORANGE_THRESHOLD = 0.5;
export const RED_THRESHOLD = 0.8;
export const ORANGE_WEIGHT = 0.79;
export const CLAIM_MIN_P = 0.5;
export const FLAG_MIN_P = 0.5;
export const OTP_FAILED_SCORE = 1.0;

const odds = (p: number) => p / (1 - p);
export const ASK_CONTEXT_ODDS = Math.round((odds(RED_THRESHOLD) / odds(ON_THRESHOLD)) * 1e9) / 1e9; // 4.0

// claims_* tactic -> claim; on ties the earlier entry wins (Python dict order).
const CLAIM_TAGS: Array<[Tactic, Claim]> = [
  ['claims_police', 'police'],
  ['claims_bank', 'bank'],
  ['claims_official', 'official'],
  ['claims_relative', 'relative'],
];
const CLAIM_KEYS = CLAIM_TAGS.map(([t]) => t);
const AUTHORITY: Tactic[] = ['claims_police', 'claims_bank', 'claims_official'];
const AUTHORITY_ASKS: Tactic[] = ['money_request', 'credential_request', 'pickup'];
const RELATIVE_ASKS: Tactic[] = ['money_request', 'pickup'];
const PRESSURE: Tactic[] = ['secrecy', 'urgency', 'shock'];
const SECRECY_ASKS: Tactic[] = ['money_request', 'credential_request'];
const SECRECY_CLAIMS: Tactic[] = ['claims_police', 'claims_bank'];
const ASKS: Tactic[] = ['money_request', 'credential_request', 'pickup'];

export const LEVEL_ORDER: Record<string, number> = {green: 0, orange: 1, red: 2};

const PRETTY: Record<string, string> = {
  claims_police: 'claims police',
  claims_bank: 'claims bank',
  claims_official: 'claims official',
  claims_relative: 'claims relative',
  money_request: 'asks for money',
  credential_request: 'asks for codes',
  pickup: 'wants to collect',
  secrecy: 'demands secrecy',
  urgency: 'pushes for speed',
  shock: 'shock story',
};

export type RiskState = {
  level: Level;
  score: number;
  claim: Claim;
  verified_relative: boolean;
  flags: string[];
  reason: string;
};

export function toUi(s: RiskState) {
  return {
    level: s.level,
    score: Math.round(s.score * 1000) / 1000,
    claim: s.claim,
    reason: s.reason,
    verified_relative: s.verified_relative,
    flags: [...s.flags].sort(),
  };
}

export function levelFor(score: number): Level {
  if (score >= RED_THRESHOLD) {
    return 'red';
  }
  if (score >= ORANGE_THRESHOLD) {
    return 'orange';
  }
  return 'green';
}

export function contextAsk(p: number, setup: number): number {
  const k = ASK_CONTEXT_ODDS ** Math.max(0, Math.min(1, setup));
  return (p * k) / (1 - p + p * k);
}

function setupStrength(m: Scores): number {
  return Math.max(m.shock * m.urgency, Math.max(...SECRECY_CLAIMS.map(c => m[c])) * m.secrecy);
}

/** max() that keeps the first key on ties, like Python's max(keys, key=...). */
function argmax(m: Record<string, number>, keys: string[]): [string, number] {
  let best = keys[0];
  for (const k of keys.slice(1)) {
    if (m[k] > m[best]) {
      best = k;
    }
  }
  return [best, m[best]];
}

function maxTerm<T>(terms: Array<[number, T]>): [number, T] {
  let best = terms[0];
  for (const t of terms.slice(1)) {
    if (t[0] > best[0]) {
      best = t;
    }
  }
  return best;
}

export function asScores(update: Record<string, unknown> | string[]): Scores {
  const out = {} as Scores;
  if (Array.isArray(update)) {
    const on = new Set(update);
    for (const t of TACTICS) {
      out[t] = on.has(t) ? 1 : 0;
    }
    return out;
  }
  for (const t of TACTICS) {
    const v = Number(update[t] ?? 0);
    out[t] = Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0;
  }
  return out;
}

export class RiskTracker {
  claim: Claim = 'none';
  verifiedRelative = false;
  verificationFailed = false;
  m: Scores = asScores({});

  update(scores: Record<string, unknown> | string[]): RiskState {
    const turn = asScores(scores);
    for (const t of TACTICS) {
      if (turn[t] > this.m[t]) {
        this.m[t] = turn[t];
      }
    }
    const [bestTag, bestP] = argmax(turn, CLAIM_KEYS);
    if (bestP >= CLAIM_MIN_P) {
      this.claim = CLAIM_TAGS.find(([t]) => t === bestTag)![1];
    }
    return this.state();
  }

  markVerified(ok: boolean): RiskState {
    this.verifiedRelative = ok;
    this.verificationFailed = !ok;
    return this.state();
  }

  get flags(): string[] {
    return TACTICS.filter(t => !CLAIM_KEYS.includes(t) && this.m[t] >= FLAG_MIN_P);
  }

  state(): RiskState {
    const [score, reason] = this.evaluate();
    return {
      level: levelFor(score),
      score,
      claim: this.claim,
      verified_relative: this.verifiedRelative,
      flags: this.flags,
      reason,
    };
  }

  private evaluate(): [number, string] {
    const m = this.m;
    if (this.verificationFailed) {
      return [OTP_FAILED_SCORE, 'claims relative + code check failed'];
    }
    const [authTag, authority] = argmax(m, AUTHORITY);
    const [presTag, pressure] = argmax(m, PRESSURE);
    const setup = setupStrength(m);
    const a: Record<string, number> = {...m};
    for (const t of ASKS) {
      a[t] = contextAsk(m[t], setup);
    }
    const [askTag, ask] = argmax(a, AUTHORITY_ASKS);
    const [relAskTag, relAsk] = argmax(a, RELATIVE_ASKS);
    const [secAskTag, secAsk] = argmax(a, SECRECY_ASKS);
    const relative = this.verifiedRelative ? 0 : 1;

    const red = maxTerm<string[]>([
      [authority * ask, [authTag, askTag]],
      [m.claims_relative * relAsk * pressure * relative, ['claims_relative', relAskTag, presTag]],
      [m.secrecy * secAsk, ['secrecy', secAskTag]],
    ]);
    const [scTag, sc] = argmax(m, SECRECY_CLAIMS);
    const orange = maxTerm<string[]>([
      [m.shock * m.urgency, ['shock', 'urgency']],
      [sc * m.secrecy, [scTag, 'secrecy']],
      [m.credential_request, ['credential_request']],
    ]);
    const score = Math.max(red[0], ORANGE_WEIGHT * orange[0]);
    if (score >= ORANGE_THRESHOLD) {
      const parts = red[0] >= ORANGE_WEIGHT * orange[0] ? red[1] : orange[1];
      let reason = parts.map(p => PRETTY[p]).join(' + ');
      if (parts[0] === 'claims_relative') {
        reason = reason.replace('claims relative', 'claims relative (unverified)');
      }
      return [score, reason];
    }
    if (this.verifiedRelative) {
      return [score, 'relative verified by code'];
    }
    if (this.claim !== 'none') {
      return [score, `claims ${this.claim}`];
    }
    return [score, 'no tactic yet'];
  }
}
