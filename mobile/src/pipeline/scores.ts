// Per-tactic probability from the generated tokens, a port of server/tagger.py
// parse_model_output + scores_from_logprobs (docs/CONTRACT.md "Probabilities"): for each tactic,
// find the token carrying its 0/1 value and take p("1") = the sum of the top-5 entries whose
// stripped text is "1"; 0.0 when "1" is not in the top 5. Tactics whose value token can't be
// located fall back to the parsed 0/1 value. Unparseable output -> all zeros, parseOk = false.

import {Scores, TACTICS, Tactic, emptyScores} from '../config';

export type TokenProbs = {
  content: string;
  probs: Array<{tok_str: string; prob: number}>;
};

const TACTIC_SET = new Set<string>(TACTICS);
const valueRe = () => new RegExp('"(' + TACTICS.join('|') + ')"\\s*:\\s*"?([01])', 'g');

export function parseModelOutput(content: string): Record<Tactic, number> | null {
  const text = (content || '').trim();
  const obj = text.match(/\{[\s\S]*\}/);
  if (obj) {
    try {
      const parsed = JSON.parse(obj[0]);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        if (Array.isArray(parsed.tactics)) {
          const on = new Set(parsed.tactics.map((x: unknown) => String(x).trim().toLowerCase()));
          return Object.fromEntries(TACTICS.map(t => [t, on.has(t) ? 1 : 0])) as Record<Tactic, number>;
        }
        if (Object.keys(parsed).some(k => TACTIC_SET.has(k))) {
          return Object.fromEntries(
            TACTICS.map(t => [t, [1, '1', true].includes(parsed[t]) ? 1 : 0]),
          ) as Record<Tactic, number>;
        }
      }
    } catch {
      // fall through to the pair scan
    }
  }
  const pairs = new Map<string, number>();
  for (const m of text.matchAll(valueRe())) {
    pairs.set(m[1], Number(m[2]));
  }
  if (pairs.size > 0) {
    return Object.fromEntries(TACTICS.map(t => [t, pairs.get(t) ?? 0])) as Record<Tactic, number>;
  }
  return null;
}

function pOne(probs: TokenProbs['probs']): number {
  let total = 0;
  for (const alt of probs || []) {
    if (String(alt.tok_str ?? '').trim() === '1') {
      total += Number(alt.prob) || 0;
    }
  }
  return Math.min(1, total);
}

export function scoresFromTokens(
  content: string,
  tokens: TokenProbs[] | undefined,
): {scores: Scores; parseOk: boolean} {
  const values = parseModelOutput(content);
  if (!values) {
    return {scores: emptyScores(), parseOk: false};
  }
  const scores = Object.fromEntries(TACTICS.map(t => [t, values[t]])) as Scores;
  if (!tokens || tokens.length === 0) {
    return {scores, parseOk: true};
  }
  const spans: Array<[number, number, TokenProbs]> = [];
  let pos = 0;
  let text = '';
  for (const entry of tokens) {
    const tok = String(entry.content ?? '');
    spans.push([pos, pos + tok.length, entry]);
    text += tok;
    pos += tok.length;
  }
  for (const m of text.matchAll(valueRe())) {
    const label = m[1] as Tactic;
    const idx = (m.index ?? 0) + m[0].length - 1; // the 0/1 character
    for (const [start, end, entry] of spans) {
      if (start <= idx && idx < end) {
        const stripped = String(entry.content ?? '').trim();
        if (stripped === '0' || stripped === '1') {
          scores[label] = pOne(entry.probs);
        }
        break;
      }
    }
  }
  return {scores, parseOk: true};
}
