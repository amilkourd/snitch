// The scam-tactic tagger on the phone: llama.cpp (llama.rn) running the Distil GGUF with the
// frozen system prompt, temperature 0, and p("1") per tactic from the top-5 token probabilities.
// llama.rn is patched (patches/llama.rn+0.12.9.patch) so that at temperature 0 the probabilities
// are the softmax of the raw logits, as llama-server reports them, not the post-greedy 1/0.
//
// Two ways to score a turn, same numbers:
// - "full": one greedy completion of the whole JSON object (~60 tokens, one decode each), then
//   p("1") at each value token. This is exactly what the laptop does.
// - "skeleton" (default once learned): the object's keys and punctuation are fixed by the contract,
//   so only the 10 value tokens are predicted. The skeleton text between values is learned once
//   from the model's own greedy output at warm-up; each turn then runs 10 one-token completions,
//   each appending the next skeleton chunk to the prompt (batched prefill, KV cache reused). The
//   value is the argmax token, as in greedy decoding, so the result equals "full" whenever the model
//   would have written the skeleton itself (the parity check verifies it). If the model ever wants
//   something other than 0/1 in a value slot, that turn falls back to "full".

import {initLlama, LlamaContext} from 'llama.rn';
import {
  NATIVE_THREADS,
  Scores,
  TACTICS,
  TAGGERS,
  TAGGER_MAX_TOKENS,
  TAGGER_TOP_PROBS,
  TaggerSlot,
  emptyScores,
} from '../config';
import {SYSTEM_PROMPT} from '../generated/systemPrompt';
import {resolveModel} from './models';
import {TokenProbs, scoresFromTokens} from './scores';

export type TagMode = 'full' | 'skeleton';
export type TagResult = {scores: Scores; ms: number; parseOk: boolean; raw: string; mode: TagMode};

const SAMPLING = {
  temperature: 0,
  n_probs: TAGGER_TOP_PROBS,
  penalty_repeat: 1,
  penalty_last_n: 0,
  dry_multiplier: 0,
};

const valueRe = () => new RegExp('"(' + TACTICS.join('|') + ')"\\s*:\\s*"?([01])', 'g');

function pOne(probs: TokenProbs['probs']): number {
  let total = 0;
  for (const alt of probs || []) {
    if (String(alt.tok_str ?? '').trim() === '1') {
      total += Number(alt.prob) || 0;
    }
  }
  return Math.min(1, total);
}

/** The text before each of the 10 value tokens, from a greedy output's token stream. */
function learnSkeleton(tokens: TokenProbs[]): string[] | null {
  const spans: Array<[number, number, number]> = [];
  let text = '';
  tokens.forEach((t, i) => {
    const s = String(t.content ?? '');
    spans.push([text.length, text.length + s.length, i]);
    text += s;
  });
  const valueTok: number[] = [];
  for (const m of text.matchAll(valueRe())) {
    const idx = (m.index ?? 0) + m[0].length - 1;
    const span = spans.find(([a, b]) => a <= idx && idx < b);
    if (!span || !['0', '1'].includes(String(tokens[span[2]].content).trim())) {
      return null;
    }
    valueTok.push(span[2]);
  }
  if (valueTok.length !== TACTICS.length) {
    return null;
  }
  const chunks: string[] = [];
  let from = 0;
  for (const vi of valueTok) {
    chunks.push(tokens.slice(from, vi).map(t => String(t.content ?? '')).join(''));
    from = vi + 1;
  }
  // The order of keys must be the contract's.
  const order = [...text.matchAll(valueRe())].map(m => m[1]);
  return order.join() === TACTICS.join() ? chunks : null;
}

export class Tagger {
  private ctx: LlamaContext | null = null;
  private skeleton: string[] | null = null;
  info = '';
  lastFallback = '';
  mode: TagMode = 'skeleton';
  onStep: (step: string) => void = () => {};

  get ready(): boolean {
    return this.ctx !== null;
  }

  get skeletonReady(): boolean {
    return this.skeleton !== null;
  }

  slot: TaggerSlot | null = null;

  async load(slot: TaggerSlot): Promise<void> {
    await this.release();
    const file = TAGGERS[slot].file;
    const model = await resolveModel(file);
    if (model.source === 'missing') {
      throw new Error(`tagger model not found (${file})`);
    }
    this.slot = slot;
    const t0 = performance.now();
    this.onStep('initLlama');
    this.ctx = await initLlama({
      model: model.path,
      n_ctx: 2048,
      n_batch: 512,
      n_gpu_layers: 99,
      n_threads: NATIVE_THREADS,
      use_mlock: false,
      use_mmap: true,
    });
    const loadMs = Math.round(performance.now() - t0);
    const gpu = (this.ctx as unknown as {gpu?: boolean}).gpu;
    // Warm-up: compiles the GPU kernels, caches the system prompt and learns the JSON skeleton.
    this.onStep(`loaded in ${loadMs} ms, warm-up`);
    const warm = await this.completeFull('hello this is a warm up');
    this.skeleton = learnSkeleton(warm.tokens);
    console.log(`[snitch-tagger] skeleton ${JSON.stringify(this.skeleton)}`);
    this.info =
      `${TAGGERS[slot].label}, ${model.source}, load ${loadMs} ms, gpu ${gpu ? 'on' : 'off'}, ` +
      `scoring ${this.skeleton ? 'skeleton' : 'full (no skeleton)'}`;
    this.onStep('ready');
  }

  async scores(text: string, mode: TagMode = this.mode): Promise<TagResult> {
    if (mode === 'skeleton' && this.skeleton) {
      const r = await this.scoresSkeleton(text, this.skeleton);
      if (r) {
        return r;
      }
    }
    return this.scoresFull(text);
  }

  private async completeFull(text: string) {
    if (!this.ctx) {
      throw new Error('tagger not loaded');
    }
    const res = await this.ctx.completion({
      messages: [
        {role: 'system', content: SYSTEM_PROMPT},
        {role: 'user', content: text},
      ],
      jinja: true,
      enable_thinking: false,
      n_predict: TAGGER_MAX_TOKENS,
      ...SAMPLING,
    });
    return {text: res.text ?? res.content ?? '', tokens: (res.completion_probabilities ?? []) as TokenProbs[]};
  }

  async scoresFull(text: string): Promise<TagResult> {
    const t0 = performance.now();
    const out = await this.completeFull(text);
    const {scores, parseOk} = scoresFromTokens(out.text, out.tokens);
    return {scores, ms: performance.now() - t0, parseOk, raw: out.text, mode: 'full'};
  }

  /** 10 one-token completions along the learned skeleton; null = fall back to full generation. */
  private async scoresSkeleton(text: string, chunks: string[]): Promise<TagResult | null> {
    if (!this.ctx) {
      throw new Error('tagger not loaded');
    }
    const t0 = performance.now();
    const formatted = await this.ctx.getFormattedChat(
      [
        {role: 'system', content: SYSTEM_PROMPT},
        {role: 'user', content: text},
      ],
      null,
      {jinja: true, enable_thinking: false, add_generation_prompt: true},
    );
    let prompt = typeof formatted === 'string' ? formatted : formatted.prompt;
    const scores = emptyScores();
    let raw = '';
    for (let i = 0; i < TACTICS.length; i++) {
      prompt += chunks[i];
      raw += chunks[i];
      const res = await this.ctx.completion({prompt, n_predict: 1, ...SAMPLING});
      // The one generated token is the last entry (older llama.rn builds kept earlier calls' tokens).
      const allSteps = (res.completion_probabilities ?? []) as TokenProbs[];
      const step = allSteps[allSteps.length - 1] as TokenProbs | undefined;
      const top = step?.probs?.[0]?.tok_str;
      if (!step || top === undefined || !['0', '1'].includes(String(top).trim())) {
        this.lastFallback =
          `slot ${i}: ` +
          (!step ? `no probabilities (n=${(res.completion_probabilities ?? []).length}, text=${JSON.stringify(res.text)})`
            : `top token ${JSON.stringify(top)}, content ${JSON.stringify(step.content)}, chunk ${JSON.stringify(chunks[i])}`);
        console.log(`[snitch-tagger] skeleton fallback ${this.lastFallback}`);
        return null;
      }
      scores[TACTICS[i]] = pOne(step.probs);
      prompt += top;
      raw += top;
    }
    return {scores, ms: performance.now() - t0, parseOk: true, raw: raw + '}', mode: 'skeleton'};
  }

  async release(): Promise<void> {
    this.skeleton = null;
    if (this.ctx) {
      await this.ctx.release();
      this.ctx = null;
    }
  }
}
