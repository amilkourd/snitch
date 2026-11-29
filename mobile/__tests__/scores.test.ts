import {TACTICS} from '../src/config';
import {parseModelOutput, scoresFromTokens} from '../src/pipeline/scores';

// A token stream shaped like llama.cpp output: value tokens carry a leading space or not.
function stream(values: Record<string, [string, number]>) {
  const toks: Array<{content: string; probs: Array<{tok_str: string; prob: number}>}> = [{content: '{', probs: []}];
  TACTICS.forEach((t, i) => {
    toks.push({content: `${i ? ', ' : ''}"${t}":`, probs: []});
    const [v, p1] = values[t] ?? [' 0', 0.01];
    const other = v.trim() === '1' ? v.replace('1', '0') : v.replace('0', '1');
    toks.push({content: v, probs: [{tok_str: v, prob: v.trim() === '1' ? p1 : 1 - p1}, {tok_str: other, prob: v.trim() === '1' ? 1 - p1 : p1}]});
  });
  toks.push({content: '}', probs: []});
  return toks;
}

test('p("1") is read at each value token', () => {
  const toks = stream({claims_police: [' 1', 0.97], money_request: [' 0', 0.3], pickup: ['1', 0.6]});
  const content = toks.map(t => t.content).join('');
  const {scores, parseOk} = scoresFromTokens(content, toks);
  expect(parseOk).toBe(true);
  expect(scores.claims_police).toBeCloseTo(0.97);
  expect(scores.money_request).toBeCloseTo(0.3);
  expect(scores.pickup).toBeCloseTo(0.6);
  expect(scores.claims_relative).toBeCloseTo(0.01);
});

test('"1" with and without a leading space add up; absent means 0', () => {
  const toks = [
    {content: '{"claims_relative": ', probs: []},
    {content: '0', probs: [{tok_str: '0', prob: 0.5}, {tok_str: '1', prob: 0.2}, {tok_str: ' 1', prob: 0.1}]},
    {content: ', "claims_police": ', probs: []},
    {content: '0', probs: [{tok_str: '0', prob: 0.99}]},
    {content: '}', probs: []},
  ];
  const {scores} = scoresFromTokens(toks.map(t => t.content).join(''), toks);
  expect(scores.claims_relative).toBeCloseTo(0.3);
  expect(scores.claims_police).toBe(0);
});

test('unparseable output is all zeros', () => {
  expect(parseModelOutput('sorry, I cannot help')).toBeNull();
  const {scores, parseOk} = scoresFromTokens('sorry', []);
  expect(parseOk).toBe(false);
  expect(Object.values(scores).every(v => v === 0)).toBe(true);
});
