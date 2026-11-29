// The scam-tactic tagger on the phone: llama.cpp (llama.rn) running the Distil GGUF with the
// frozen system prompt, temperature 0, and p("1") per tactic from the top-5 token probabilities.
// llama.rn is patched (patches/llama.rn+0.12.9.patch) so that at temperature 0 the probabilities
// are the softmax of the raw logits, as llama-server reports them, not the post-greedy 1/0.

import {initLlama, LlamaContext} from 'llama.rn';
import {NATIVE_THREADS, Scores, TAGGERS, TAGGER_MAX_TOKENS, TAGGER_TOP_PROBS, TaggerSlot} from '../config';
import {SYSTEM_PROMPT} from '../generated/systemPrompt';
import {resolveModel} from './models';
import {TokenProbs, scoresFromTokens} from './scores';

export type TagResult = {scores: Scores; ms: number; parseOk: boolean; raw: string};

export class Tagger {
  private ctx: LlamaContext | null = null;
  info = '';
  onStep: (step: string) => void = () => {};

  get ready(): boolean {
    return this.ctx !== null;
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
    this.info = `${TAGGERS[slot].label}, ${model.source}, load ${loadMs} ms, gpu ${gpu ? 'on' : 'off'}`;
    // Warm-up: compiles the GPU kernels and caches the system prompt for the first real turn.
    this.onStep(`loaded in ${loadMs} ms, warm-up`);
    await this.scores('hello this is a warm up');
    this.onStep('ready');
  }

  async scores(text: string): Promise<TagResult> {
    if (!this.ctx) {
      throw new Error('tagger not loaded');
    }
    const t0 = performance.now();
    const res = await this.ctx.completion({
      messages: [
        {role: 'system', content: SYSTEM_PROMPT},
        {role: 'user', content: text},
      ],
      jinja: true,
      enable_thinking: false,
      temperature: 0,
      n_predict: TAGGER_MAX_TOKENS,
      n_probs: TAGGER_TOP_PROBS,
      penalty_repeat: 1,
      penalty_last_n: 0,
      dry_multiplier: 0,
    });
    const ms = performance.now() - t0;
    const tokens = (res.completion_probabilities ?? []) as TokenProbs[];
    const {scores, parseOk} = scoresFromTokens(res.text ?? res.content ?? '', tokens);
    return {scores, ms, parseOk, raw: res.text ?? ''};
  }

  async release(): Promise<void> {
    if (this.ctx) {
      await this.ctx.release();
      this.ctx = null;
    }
  }
}
