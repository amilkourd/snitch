// The OTP code reader must read digits exactly like server/otp.py (fixtures from the Python original).
import {expect, it} from 'vitest';
import fx from './otp_fixtures.json';
import {OtpSession, extractDigits, nameKey} from '../src/actions';

it('reads codes like server/otp.py', () => {
  const s = new OtpSession('Lukas', ['+49'], '4829');
  for (const c of fx.texts) {
    expect(extractDigits(c.text)).toBe(c.digits);
    expect(s.candidate(c.text)).toBe(c.candidate);
  }
  for (const n of fx.names) {
    expect(nameKey(n.name)).toBe(n.key);
  }
});
