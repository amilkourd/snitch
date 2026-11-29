// The TypeScript port must score exactly like server/risk.py (fixtures from make_risk_fixtures.py).
import {describe, expect, it} from 'vitest';
import fixtures from './risk_fixtures.json';
import {RiskTracker, toUi} from '../src/risk';

type Step = {scores?: Record<string, number> | string[]; verify?: boolean; state: Record<string, unknown> & {score_raw: number}};

describe('risk port parity with server/risk.py', () => {
  it('matches level, score, claim, reason and flags on every step', () => {
    let n = 0;
    for (const steps of fixtures as Step[][]) {
      const tr = new RiskTracker();
      for (const step of steps) {
        const st = step.scores !== undefined ? tr.update(step.scores) : tr.markVerified(Boolean(step.verify));
        const ui = toUi(st);
        expect(ui.level).toBe(step.state.level);
        expect(ui.claim).toBe(step.state.claim);
        expect(ui.reason).toBe(step.state.reason);
        expect(ui.flags).toEqual(step.state.flags);
        expect(ui.verified_relative).toBe(step.state.verified_relative);
        expect(Math.abs(st.score - step.state.score_raw)).toBeLessThan(1e-12);
        n++;
      }
    }
    expect(n).toBeGreaterThan(1000);
  });
});
