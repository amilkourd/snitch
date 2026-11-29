// Energy-based endpointing, a line-by-line port of server/stt.py Endpointer: the phone cuts the
// caller's stream into turns exactly where the laptop would. Audio stays in memory only.

import {
  END_SILENCE_MS,
  FRAME_MS,
  FRAME_SAMPLES,
  MAX_SEGMENT_S,
  MIN_RMS,
  MIN_SPEECH_MS,
  NOISE_FACTOR,
  NOISE_PERCENTILE,
  NOISE_WINDOW_S,
  PRE_ROLL_MS,
} from '../config';

const END_FRAMES = Math.floor(END_SILENCE_MS / FRAME_MS);
const MAX_FRAMES = Math.floor((MAX_SEGMENT_S * 1000) / FRAME_MS);
const PRE_FRAMES = Math.floor(PRE_ROLL_MS / FRAME_MS);
const MIN_SPEECH_FRAMES = Math.floor(MIN_SPEECH_MS / FRAME_MS);
const NOISE_FRAMES = Math.floor((NOISE_WINDOW_S * 1000) / FRAME_MS);

export type Segment = {
  pcm: Int16Array; // 16 kHz mono
  speechFrames: number;
  endedAt: number; // performance.now() when the endpointer closed the segment
};

export function frameRms(frame: Int16Array): number {
  if (frame.length === 0) {
    return 0;
  }
  let acc = 0;
  for (let i = 0; i < frame.length; i++) {
    acc += frame[i] * frame[i];
  }
  return Math.sqrt(acc / frame.length);
}

// numpy.percentile with the default linear interpolation
function percentile(values: number[], q: number): number {
  const s = [...values].sort((a, b) => a - b);
  const pos = (q / 100) * (s.length - 1);
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return s[lo] + (s[hi] - s[lo]) * (pos - lo);
}

export class Endpointer {
  private buf = new Int16Array(0);
  private pre: Int16Array[] = [];
  private seg: Int16Array[] = [];
  private speech = 0;
  private silence = 0;
  private energy: number[] = new Array(NOISE_FRAMES).fill(MIN_RMS / NOISE_FACTOR);
  private noise = MIN_RMS / NOISE_FACTOR;

  get inSpeech(): boolean {
    return this.seg.length > 0;
  }

  private isSpeech(rms: number): boolean {
    return rms > Math.max(MIN_RMS, this.noise * NOISE_FACTOR);
  }

  /** Add PCM samples (any length). Returns the segments that closed. */
  feed(samples: Int16Array): Segment[] {
    const merged = new Int16Array(this.buf.length + samples.length);
    merged.set(this.buf, 0);
    merged.set(samples, this.buf.length);
    const out: Segment[] = [];
    let off = 0;
    while (merged.length - off >= FRAME_SAMPLES) {
      const seg = this.frame(merged.slice(off, off + FRAME_SAMPLES));
      off += FRAME_SAMPLES;
      if (seg) {
        out.push(seg);
      }
    }
    this.buf = merged.slice(off);
    return out;
  }

  private frame(frame: Int16Array): Segment | null {
    const rms = frameRms(frame);
    this.energy.push(rms);
    if (this.energy.length > NOISE_FRAMES) {
      this.energy.shift();
    }
    this.noise = percentile(this.energy, NOISE_PERCENTILE);
    const speech = this.isSpeech(rms);
    if (this.seg.length === 0) {
      if (speech) {
        this.seg = [...this.pre, frame];
        this.pre = [];
        this.speech = 1;
        this.silence = 0;
      } else {
        this.pre.push(frame);
        if (this.pre.length > PRE_FRAMES) {
          this.pre.shift();
        }
      }
      return null;
    }
    this.seg.push(frame);
    if (speech) {
      this.speech += 1;
      this.silence = 0;
    } else {
      this.silence += 1;
    }
    if (this.silence >= END_FRAMES || this.seg.length >= MAX_FRAMES) {
      return this.close();
    }
    return null;
  }

  private close(): Segment | null {
    const frames = this.seg;
    const speech = this.speech;
    this.seg = [];
    this.speech = 0;
    this.silence = 0;
    if (speech < MIN_SPEECH_FRAMES) {
      return null;
    }
    const keep = frames.length - Math.max(0, this.silenceTail(frames));
    const pcm = new Int16Array(keep * FRAME_SAMPLES);
    for (let i = 0; i < keep; i++) {
      pcm.set(frames[i], i * FRAME_SAMPLES);
    }
    return {pcm, speechFrames: speech, endedAt: performance.now()};
  }

  private silenceTail(frames: Int16Array[]): number {
    let tail = 0;
    for (let i = frames.length - 1; i >= 0; i--) {
      if (this.isSpeech(frameRms(frames[i]))) {
        break;
      }
      tail += 1;
    }
    return Math.max(0, tail - 5); // keep ~100 ms of tail
  }

  /** Close the open segment at end of stream. */
  flush(): Segment | null {
    if (this.seg.length === 0) {
      return null;
    }
    return this.close();
  }
}
