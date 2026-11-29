// The on-device pipeline: caller PCM -> 600 ms endpointing -> whisper -> tagger -> 10 probabilities.
// One engine per app. Turns are analysed strictly in order, one at a time (whisper and the tagger
// share the GPU). Audio and transcripts live in memory only: nothing here writes them to disk or logs.

import {Scores} from './config';
import {Endpointer, Segment} from './pipeline/endpointer';
import {Stt} from './pipeline/stt';
import {Tagger} from './pipeline/tagger';

export type PartStatus = {state: 'idle' | 'loading' | 'ready' | 'error'; detail: string};
export type EngineStatus = {stt: PartStatus; tagger: PartStatus};

export type TurnResult = {
  index: number;
  text: string; // '' when whisper heard no words
  scores: Scores | null; // null when the tagger is down or the turn had no words
  parseOk: boolean;
  sttMs: number;
  taggerMs: number;
  audioS: number;
  endedAt: number; // performance.now() when the endpointer closed the turn
  doneAt: number;
  error?: string;
};

type Listener = (s: EngineStatus) => void;

// A model that never finishes loading must not leave the app hanging: report it as an error.
const LOAD_TIMEOUT_MS = 120000;

function withTimeout<T>(p: Promise<T>, ms: number, what: string): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const t = setTimeout(() => reject(new Error(`${what} timed out after ${ms / 1000} s`)), ms);
    p.then(
      v => {
        clearTimeout(t);
        resolve(v);
      },
      err => {
        clearTimeout(t);
        reject(err);
      },
    );
  });
}

class Engine {
  readonly stt = new Stt();
  readonly tagger = new Tagger();
  state: EngineStatus = {
    stt: {state: 'idle', detail: ''},
    tagger: {state: 'idle', detail: ''},
  };
  private listeners = new Set<Listener>();
  private loading: Promise<void> | null = null;
  private chain: Promise<unknown> = Promise.resolve();

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    fn(this.state);
    return () => this.listeners.delete(fn);
  }

  private set(part: 'stt' | 'tagger', st: PartStatus) {
    this.state = {...this.state, [part]: st};
    this.listeners.forEach(fn => fn(this.state));
  }

  /** Load both models once. A failure is shown on screen; the relay keeps running without it. */
  load(): Promise<void> {
    if (!this.loading) {
      this.loading = (async () => {
        this.set('stt', {state: 'loading', detail: 'loading whisper'});
        try {
          await withTimeout(this.stt.load(), LOAD_TIMEOUT_MS, 'whisper load');
          this.set('stt', {state: 'ready', detail: this.stt.info});
        } catch (e) {
          this.set('stt', {state: 'error', detail: String((e as Error).message ?? e)});
        }
        this.set('tagger', {state: 'loading', detail: 'loading tagger'});
        this.tagger.onStep = step => this.set('tagger', {state: 'loading', detail: step});
        try {
          await withTimeout(this.tagger.load(), LOAD_TIMEOUT_MS, 'tagger load');
          this.set('tagger', {state: 'ready', detail: this.tagger.info});
        } catch (e) {
          this.set('tagger', {state: 'error', detail: String((e as Error).message ?? e)});
        }
      })();
    }
    return this.loading;
  }

  get ready(): boolean {
    return this.stt.ready && this.tagger.ready;
  }

  newEndpointer(): Endpointer {
    return new Endpointer();
  }

  /** Queue one closed segment. Resolves when this turn (and every earlier one) is done. */
  analyse(seg: Segment, index: number): Promise<TurnResult> {
    const run = async (): Promise<TurnResult> => {
      const base = {
        index,
        text: '',
        scores: null,
        parseOk: false,
        sttMs: 0,
        taggerMs: 0,
        audioS: seg.pcm.length / 16000,
        endedAt: seg.endedAt,
      };
      if (!this.stt.ready) {
        return {...base, doneAt: performance.now(), error: 'speech-to-text is not loaded'};
      }
      let text = '';
      let sttMs = 0;
      try {
        const r = await this.stt.transcribe(seg.pcm);
        text = r.text;
        sttMs = r.ms;
      } catch (e) {
        return {...base, doneAt: performance.now(), error: `speech-to-text failed: ${(e as Error).message}`};
      }
      if (!text) {
        return {...base, sttMs, doneAt: performance.now()};
      }
      if (!this.tagger.ready) {
        return {...base, text, sttMs, doneAt: performance.now(), error: 'tagger is not loaded'};
      }
      try {
        const t = await this.tagger.scores(text);
        return {...base, text, sttMs, scores: t.scores, parseOk: t.parseOk, taggerMs: t.ms, doneAt: performance.now()};
      } catch (e) {
        return {...base, text, sttMs, doneAt: performance.now(), error: `tagger failed: ${(e as Error).message}`};
      }
    };
    const p = this.chain.then(run, run);
    this.chain = p.catch(() => undefined);
    return p;
  }
}

export const engine = new Engine();
