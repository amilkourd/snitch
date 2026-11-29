// Port of server/actions.py (warning table and ledger) and server/otp.py (code check, digit
// extraction, relative names). Same wording and rules as the laptop server.

import {LEVEL_ORDER} from './risk';

export const RED_SUFFIX = 'If the caller says this warning is wrong, that is part of the scam.';

const WARNINGS: Record<string, Record<'orange' | 'red', string>> = {
  police: {
    orange: 'Careful. Real police never ask for money or valuables.',
    red: 'This is a scam. Hang up and call 110 yourself.',
  },
  bank: {
    orange: 'Careful. Your bank never asks for codes on the phone.',
    red: 'This is a scam. Hang up and call the number on your bank card.',
  },
  relative: {
    orange: 'Ask the caller to read you the code we just sent to {name}.',
    red: 'This is not {name}. Hang up and call {name} with the green button.',
  },
  official: {
    orange: "Careful. Don't promise any payment on the phone.",
    red: 'Hang up and call the family directly.',
  },
  none: {
    orange: "Careful. Don't promise any payment on the phone.",
    red: 'This is a scam. Hang up and call the family directly.',
  },
};
const FAMILY_ORANGE = 'Ask the caller to read you the code we just sent to your family.';
const FAMILY_RED = 'This is not your family member. Hang up and call your family with the green button.';

export function warningText(claim: string, level: 'orange' | 'red', relative: string | null): string {
  let text = (WARNINGS[claim] ?? WARNINGS.none)[level];
  if (text.includes('{name}')) {
    text = relative ? text.replaceAll('{name}', relative) : level === 'red' ? FAMILY_RED : FAMILY_ORANGE;
  }
  return level === 'red' ? `${text} ${RED_SUFFIX}` : text;
}

/** At most once per level per call, never a lower level after a higher one. */
export class WarningLedger {
  played = new Set<string>();
  shouldPlay(level: string): boolean {
    if ((level !== 'orange' && level !== 'red') || this.played.has(level)) {
      return false;
    }
    const top = Math.max(-1, ...[...this.played].map(p => LEVEL_ORDER[p]));
    return LEVEL_ORDER[level] > top;
  }
  mark(level: string) {
    this.played.add(level);
  }
}

// ---- OTP (server/otp.py) ------------------------------------------------------------------------

export const CODE_LENGTH = 4;
export const OTP_TIMEOUT_MS = 60_000;
export const OTP_MAX_ATTEMPTS = 2;

const SMS_TEMPLATE =
  "Snitch: Oma is on a call with someone claiming to be you. If it's you, read her this code: {code}. If not, call her now.";
const SMS_TEMPLATE_FAMILY =
  "Snitch: Oma is on a call with someone claiming to be family. If it's you, read her this code: {code}. If not, call her now.";

export function smsText(code: string, relative: string | null): string {
  return (relative ? SMS_TEMPLATE : SMS_TEMPLATE_FAMILY).replace('{code}', code);
}

const UNITS: Record<string, number> = {
  zero: 0, oh: 0, o: 0, nil: 0, nought: 0, one: 1, won: 1, two: 2, to: 2, too: 2, three: 3, tree: 3,
  four: 4, for: 4, fore: 4, five: 5, six: 6, sex: 6, seven: 7, eight: 8, ate: 8, nine: 9, nein: 9,
};
const TEENS: Record<string, number> = {
  ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16,
  seventeen: 17, eighteen: 18, nineteen: 19,
};
const TENS: Record<string, number> = {
  twenty: 2, thirty: 3, forty: 4, fourty: 4, fifty: 5, sixty: 6, seventy: 7, eighty: 8, ninety: 9,
};
const HOMOPHONES = new Set(['oh', 'o', 'won', 'to', 'too', 'tree', 'for', 'fore', 'sex', 'ate', 'nein']);
const MULTIPLIERS: Record<string, number> = {double: 2, triple: 3};
const MONEY_WORDS = new Set(['euro', 'euros', 'eur', 'dollar', 'dollars', 'pound', 'pounds', 'thousand', 'hundred', 'cash', 'money']);
const has = (o: Record<string, number>, k: string) => Object.prototype.hasOwnProperty.call(o, k);

export function tokens(text: string): string[] {
  return text.toLowerCase().replaceAll('-', ' ').match(/[a-z]+|\d+/g) ?? [];
}

export function wordsOf(text: string): Set<string> {
  return new Set(tokens(text));
}

export function extractDigits(text: string): string {
  const toks = tokens(text);
  const out: string[] = [];
  const isDigitish = (t: string) => /^\d+$/.test(t) || has(UNITS, t) || has(TEENS, t) || has(TENS, t) || has(MULTIPLIERS, t);
  let i = 0;
  while (i < toks.length) {
    const tok = toks[i];
    if (/^\d+$/.test(tok)) {
      out.push(tok);
    } else if (has(MULTIPLIERS, tok) && i + 1 < toks.length && has(UNITS, toks[i + 1])) {
      out.push(String(UNITS[toks[i + 1]]).repeat(MULTIPLIERS[tok]));
      i += 1;
    } else if (has(TENS, tok)) {
      const nxt = i + 1 < toks.length ? toks[i + 1] : '';
      if (has(UNITS, nxt) && UNITS[nxt] > 0 && !HOMOPHONES.has(nxt)) {
        out.push(`${TENS[tok]}${UNITS[nxt]}`);
        i += 1;
      } else {
        out.push(`${TENS[tok]}0`);
      }
    } else if (has(TEENS, tok)) {
      out.push(String(TEENS[tok]));
    } else if (has(UNITS, tok)) {
      if (HOMOPHONES.has(tok)) {
        const prevD = i > 0 && isDigitish(toks[i - 1]) && !HOMOPHONES.has(toks[i - 1]);
        const nextD = i + 1 < toks.length && isDigitish(toks[i + 1]) && !HOMOPHONES.has(toks[i + 1]);
        if (!(prevD || nextD)) {
          i += 1;
          continue;
        }
      }
      out.push(String(UNITS[tok]));
    }
    i += 1;
  }
  return out.join('');
}

export function newCode(): string {
  const a = new Uint32Array(CODE_LENGTH);
  crypto.getRandomValues(a);
  return [...a].map(x => String(x % 10)).join('');
}

export class OtpSession {
  attempts = 0;
  status: 'pending' | 'verified' | 'failed' = 'pending';
  startedAt = Date.now();
  constructor(public relative: string | null, public numbers: string[], public code: string) {}

  get label(): string {
    return this.relative ?? 'your family';
  }

  /** The code the caller read out in this turn, or null if the turn is not an attempt. */
  candidate(text: string): string | null {
    const digits = extractDigits(text);
    if (digits.length < CODE_LENGTH) {
      return null;
    }
    if (this.code && digits.includes(this.code)) {
      return this.code;
    }
    const toks = new Set(tokens(text));
    if (text.includes('€') || ([...toks].some(t => MONEY_WORDS.has(t)) && !toks.has('code'))) {
      return null;
    }
    return digits.slice(-CODE_LENGTH);
  }

  checkLocal(candidate: string): 'pending' | 'verified' | 'failed' {
    this.attempts += 1;
    if (candidate === this.code) {
      this.status = 'verified';
    } else if (this.attempts >= OTP_MAX_ATTEMPTS) {
      this.status = 'failed';
    }
    return this.status;
  }

  get attemptsLeft(): number {
    return Math.max(0, OTP_MAX_ATTEMPTS - this.attempts);
  }
}

const SOUND_RULES: Array<[string, string]> = [
  ['ph', 'f'], ['ck', 'k'], ['c', 'k'], ['q', 'k'], ['z', 's'], ['y', 'i'], ['j', 'i'], ['w', 'v'], ['th', 't'],
];

export function nameKey(name: string): string {
  let key = name.toLowerCase().replace(/[^a-z]/g, '');
  for (const [a, b] of SOUND_RULES) {
    key = key.replaceAll(a, b);
  }
  return key.replace(/(.)\1+/g, '$1');
}

export function findRelativeInWords(words: Set<string>, relatives: Record<string, string>): string | null {
  for (const name of Object.keys(relatives)) {
    if (words.has(name.toLowerCase())) {
      return name;
    }
  }
  const keys = new Set([...words].filter(w => w.length >= 3).map(nameKey));
  for (const name of Object.keys(relatives)) {
    if (name.length >= 3 && keys.has(nameKey(name))) {
      return name;
    }
  }
  return null;
}

/** The contract's tagger input: lowercase, whitespace collapsed (server.tagger.normalize_stt). */
export function normalizeStt(raw: string): string {
  return raw.toLowerCase().split(/\s+/).filter(Boolean).join(' ');
}
