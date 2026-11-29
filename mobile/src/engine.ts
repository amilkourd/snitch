// The on-device pipeline: caller PCM -> 600 ms endpointing -> whisper -> tagger -> 10 probabilities.
// One engine per app. Turns are analysed strictly in order, one at a time (whisper and the tagger
// share the GPU). Audio and transcripts live in memory only: nothing here writes them to disk or logs.

import * as FS from '@dr.pogodin/react-native-fs';
import {DEFAULT_TAGGER, DEFAULT_WHISPER, Scores, TAGGERS, TaggerSlot, WHISPERS, WhisperSlot} from './config';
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
  tagMode?: string; // "skeleton" or "full" (see pipeline/tagger.ts)
  sttMs: number;
  taggerMs: number;
  audioS: number;
  endedAt: number; // performance.now() when the endpointer closed the turn
  doneAt: number;
  error?: string;
};

type Listener = (s: EngineStatus) => void;

// The chosen tagger slot is a setting (not call data), kept in Documents/settings.json.
const SETTINGS_FILE = `${FS.DocumentDirectoryPath}/settings.json`;

type Choices = {tagger: TaggerSlot; whisper: WhisperSlot};

async function loadChoices(): Promise<Choices> {
  const out: Choices = {tagger: DEFAULT_TAGGER, whisper: DEFAULT_WHISPER};
  try {
    const raw = JSON.parse(await FS.readFile(SETTINGS_FILE, 'utf8'));
    if (raw.tagger in TAGGERS) {
      out.tagger = raw.tagger;
    }
    if (raw.whisper in WHISPERS) {
      out.whisper = raw.whisper;
    }
  } catch {
    // no settings yet
  }
  return out;
}

async function saveChoices(c: Choices): Promise<void> {
  try {
    await FS.writeFile(SETTINGS_FILE, JSON.stringify(c), 'utf8');
  } catch {
    // not fatal: the choice just won't survive a restart
  }
}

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
  taggerSlot: TaggerSlot = DEFAULT_TAGGER;
  whisperSlot: WhisperSlot = DEFAULT_WHISPER;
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
        const choice = await loadChoices();
        this.taggerSlot = choice.tagger;
        this.whisperSlot = choice.whisper;
        this.set('stt', {state: 'loading', detail: `loading ${WHISPERS[this.whisperSlot].label}`});
        try {
          await withTimeout(this.stt.load(this.whisperSlot), LOAD_TIMEOUT_MS, 'whisper load');
          this.set('stt', {state: 'ready', detail: this.stt.info});
        } catch (e) {
          this.set('stt', {state: 'error', detail: String((e as Error).message ?? e)});
        }
        this.set('tagger', {state: 'loading', detail: 'loading tagger'});
        this.tagger.onStep = step => this.set('tagger', {state: 'loading', detail: step});
        try {
          await withTimeout(this.tagger.load(this.taggerSlot), LOAD_TIMEOUT_MS, 'tagger load');
          this.set('tagger', {state: 'ready', detail: this.tagger.info});
        } catch (e) {
          this.set('tagger', {state: 'error', detail: String((e as Error).message ?? e)});
        }
      })();
    }
    return this.loading;
  }

  /** Switch the tagger model (kept for the next launch). Runs after any turn in flight. */
  switchTagger(slot: TaggerSlot): Promise<void> {
    const run = async () => {
      this.taggerSlot = slot;
      await saveChoices({tagger: this.taggerSlot, whisper: this.whisperSlot});
      this.set('tagger', {state: 'loading', detail: `loading ${TAGGERS[slot].label}`});
      try {
        await withTimeout(this.tagger.load(slot), LOAD_TIMEOUT_MS, 'tagger load');
        this.set('tagger', {state: 'ready', detail: this.tagger.info});
      } catch (err) {
        this.set('tagger', {state: 'error', detail: String((err as Error).message ?? err)});
      }
    };
    const p = this.chain.then(run, run);
    this.chain = p.catch(() => undefined);
    return p;
  }

  /** Switch the whisper model (kept for the next launch). Runs after any turn in flight. */
  switchWhisper(slot: WhisperSlot): Promise<void> {
    const run = async () => {
      this.whisperSlot = slot;
      await saveChoices({tagger: this.taggerSlot, whisper: this.whisperSlot});
      this.set('stt', {state: 'loading', detail: `loading ${WHISPERS[slot].label}`});
      try {
        await withTimeout(this.stt.load(slot), LOAD_TIMEOUT_MS, 'whisper load');
        this.set('stt', {state: 'ready', detail: this.stt.info});
      } catch (err) {
        this.set('stt', {state: 'error', detail: String((err as Error).message ?? err)});
      }
    };
    const p = this.chain.then(run, run);
    this.chain = p.catch(() => undefined);
    return p;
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
        return {...base, text, sttMs, scores: t.scores, parseOk: t.parseOk, tagMode: t.mode, taggerMs: t.ms, doneAt: performance.now()};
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
