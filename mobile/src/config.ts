// Shared constants. Labels and endpointing mirror docs/CONTRACT.md and server/stt.py exactly.

export const TACTICS = [
  'claims_relative',
  'claims_police',
  'claims_bank',
  'claims_official',
  'shock',
  'urgency',
  'secrecy',
  'money_request',
  'credential_request',
  'pickup',
] as const;

export type Tactic = (typeof TACTICS)[number];
export type Scores = Record<Tactic, number>;

export const ON_THRESHOLD = 0.5; // a tactic is on when p >= 0.5

export const SHORT_LABEL: Record<Tactic, string> = {
  claims_relative: 'relative',
  claims_police: 'police',
  claims_bank: 'bank',
  claims_official: 'official',
  shock: 'shock',
  urgency: 'urgency',
  secrecy: 'secrecy',
  money_request: 'money',
  credential_request: 'credentials',
  pickup: 'pickup',
};

export function emptyScores(): Scores {
  return Object.fromEntries(TACTICS.map(t => [t, 0])) as Scores;
}

export function tagsFromScores(scores: Scores): Tactic[] {
  return TACTICS.filter(t => scores[t] >= ON_THRESHOLD);
}

// Endpointing (server/stt.py): 16 kHz 16-bit mono, 20 ms frames, 600 ms of silence ends a turn.
export const SAMPLE_RATE = 16000;
export const FRAME_MS = 20;
export const FRAME_SAMPLES = (SAMPLE_RATE * FRAME_MS) / 1000; // 320
export const END_SILENCE_MS = 600;
export const MAX_SEGMENT_S = 8.0;
export const PRE_ROLL_MS = 200;
export const MIN_SPEECH_MS = 250;
export const MIN_RMS = 250.0;
export const NOISE_FACTOR = 3.0;
export const NOISE_WINDOW_S = 2.0;
export const NOISE_PERCENTILE = 10;

// Tagger request (server/tagger.py LocalModelTagger): temperature 0, max_tokens 160, top-5 probs.
export const TAGGER_MAX_TOKENS = 160;
export const TAGGER_TOP_PROBS = 5;

// Whisper's classic outputs on noise or silence (server/stt.py _HALLUCINATIONS).
export const HALLUCINATIONS = new Set([
  '',
  'you',
  'thank you',
  'thank you.',
  'thanks for watching!',
  'thanks for watching.',
  'bye.',
  'bye',
  '.',
  '...',
  'okay.',
  'so',
]);

// Models inside the app bundle (copied by scripts/prepare_models.sh). A file with the same name
// in the app's Documents/models/ folder wins, so a new tagger is a file copy, not a rebuild.
export type TaggerSlot = 'qwen' | 'lfm';
export const TAGGERS: Record<TaggerSlot, {file: string; label: string}> = {
  qwen: {file: 'tagger-qwen.gguf', label: 'Qwen3-0.6B v3'}, // provisional phone model (coordinator)
  lfm: {file: 'tagger-lfm.gguf', label: 'LFM2.5-350M E4'}, // smallest-phone option
};
export const DEFAULT_TAGGER: TaggerSlot = 'qwen';
// Core ML encoder: <name>-encoder.mlmodelc next to each .bin (whisper.cpp derives the name).
export type WhisperSlot = 'ft' | 'stock';
export const WHISPERS: Record<WhisperSlot, {file: string; label: string}> = {
  ft: {file: 'whisper-ft.bin', label: 'fine-tuned'}, // STT agent's phone export (small v4; base v5 on Android)
  stock: {file: 'whisper-stock.bin', label: 'small.en stock'},
};
export const DEFAULT_WHISPER: WhisperSlot = 'ft';

export const NATIVE_THREADS = 4;
