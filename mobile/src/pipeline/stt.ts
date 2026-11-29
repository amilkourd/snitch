// Speech-to-text on the phone: whisper.cpp (whisper.rn), Core ML encoder on iOS when the
// <model>-encoder.mlmodelc folder sits next to the .bin. Decoding mirrors server/stt.py:
// English, greedy, temperature 0 without fallback, no context from the previous turn.

import {initWhisper, WhisperContext} from 'whisper.rn';
import {HALLUCINATIONS, NATIVE_THREADS, WHISPERS, WhisperSlot} from '../config';
import {resolveModel} from './models';

export type SttResult = {text: string; ms: number};

/** What the tagger sees: lowercased, whitespace collapsed (eval/stt_pipeline.py normalize_stt). */
export function normalizeStt(raw: string): string {
  return raw.toLowerCase().split(/\s+/).filter(Boolean).join(' ');
}

export class Stt {
  private ctx: WhisperContext | null = null;
  info = '';

  get ready(): boolean {
    return this.ctx !== null;
  }

  slot: WhisperSlot | null = null;

  async load(slot: WhisperSlot): Promise<void> {
    await this.release();
    const file = WHISPERS[slot].file;
    const model = await resolveModel(file);
    if (model.source === 'missing') {
      throw new Error(`whisper model not found (${file})`);
    }
    this.slot = slot;
    const t0 = performance.now();
    this.ctx = await initWhisper({filePath: model.path, useGpu: true, useCoreMLIos: true});
    const loadMs = Math.round(performance.now() - t0);
    const gpu = (this.ctx as unknown as {gpu?: boolean}).gpu;
    this.info = `${WHISPERS[slot].label}, ${model.source}, load ${loadMs} ms, gpu ${gpu ? 'on' : 'off'}`;
    // Warm-up on 1 s of silence: the first Core ML / Metal run compiles kernels.
    await this.transcribe(new Int16Array(16000));
  }

  async transcribe(pcm: Int16Array): Promise<SttResult> {
    if (!this.ctx) {
      throw new Error('whisper not loaded');
    }
    const t0 = performance.now();
    const buf = pcm.buffer.slice(pcm.byteOffset, pcm.byteOffset + pcm.byteLength) as ArrayBuffer;
    // noTimestamps is added by patches/whisper.rn+0.7.4.patch (the JS types don't know it).
    const options = {
      language: 'en',
      maxThreads: NATIVE_THREADS,
      temperature: 0,
      temperatureInc: 0,
      bestOf: 1, // greedy; passing beamSize would switch whisper.rn to beam search
      noTimestamps: true,
    };
    const {promise} = this.ctx.transcribeData(buf, options as Parameters<WhisperContext['transcribeData']>[1]);
    const res = await promise;
    const ms = performance.now() - t0;
    const raw = (res.segments?.length ? res.segments.map((s: {text: string}) => s.text.trim()).join(' ') : res.result).trim();
    const text = HALLUCINATIONS.has(raw.toLowerCase().trim()) ? '' : normalizeStt(raw);
    return {text, ms};
  }

  async release(): Promise<void> {
    if (this.ctx) {
      await this.ctx.release();
      this.ctx = null;
    }
  }
}
