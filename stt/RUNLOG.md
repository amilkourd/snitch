# STT run log

Goal: a whisper that transcribes dirty phone-call audio better than stock `base.en`, small enough
for the laptop (live path, CPU int8), proven on held-out audio. Keep it only if it wins.

All WER below: whisper's `EnglishTextNormalizer` on both sides, digit runs joined ("4 8 2 9" ->
"4829"), pooled over the set (total edits / total reference words). Decoding = the live path in
`server/stt.py` (beam 1, temperature 0, no timestamps, no previous-text conditioning, no VAD,
same no-speech filter), faster-whisper int8 on 4 CPU threads (Apple M5 Max).

## Eval sets (all held out, never trained on)

| set | what | n |
|---|---|---|
| bench_turns | the benchmark's 230 turns, exactly the benchmark's audio (`say` x 11 bench voices -> pink noise 12-28 dB -> 300-3400 Hz -> mu-law -> 16 kHz) | 230 |
| bench_calls | caller turns of the benchmark's 10 call scripts, same channel | 63 |
| bench_clean | the 230 turns, same voices, clean 16 kHz (no phone line) | 230 |
| digits | spoken 4- and 6-digit codes in eval-only carrier phrases, bench voices + channel | 120 |
| eleven_eval | hand-written held-out lines (`stt/eleven_eval_lines.txt`) read by 8 ElevenLabs voices that are never used for training (3 German-accented, 5 British/American), benchmark channel | ~94 |
| libri_clean | LibriSpeech test-clean (real speech, clean): general English must not get worse | 200 |
| vox_accented / edacc_german | real non-native speakers (VoxPopuli accented test, EdAcc German L1), clean and through the benchmark channel | 200 each |
| user_rec(_phone) | the user's own voice on the laptop mic (`stt/record.py`), clean and through the channel | 30 per speaker |

Reproduction check: `bench_channel.py` is a frozen copy of the benchmark's channel. Stock base.en
with the benchmark's own decoding (beam 5) and its own WER function gives mean WER 0.144 on
bench_turns, identical to the benchmark's `turns_stt.jsonl` (0.1439).

The benchmark lines were never sent to ElevenLabs (coordinator rule); the ElevenLabs eval uses its
own hand-written lines.

## Runs

### 2026-11-28 22:00 - stock base.en baselines (free, local)

Pre-digit-join numbers (first pass; re-run below with the final normalizer):

| model | bench_turns | bench_calls | bench_clean | digits WER | codes right | p50 latency |
|---|---|---|---|---|---|---|
| stock base.en | 0.137 | 0.101 | 0.074 | 0.339 | 70.0% | 0.24 s |
| + initial_prompt (domain words) | 0.129 | 0.112 | 0.128 | 0.431 | 72.5% | 0.26 s |
| + hotwords | 0.140 | 0.115 | 0.070 | 0.330 | 70.8% | 0.26 s |
| stock base.en, beam 5 (bench decoding) | 0.128 | | | | | 0.33 s |

The domain prompt helps the noisy turns a little but nearly doubles clean-speech WER (it pushes
whisper to write prompt words that weren't said); hotwords do nothing. Neither is worth turning on.
Typical failures: "Commerce Bank" (Commerzbank), "status branch" (Sparkasse), "thin" (PIN),
"photo 10" (photoTAN), "Boyd Bank" (Deutsche Bank), "any that" (AnyDesk), Europol dropped.

### 2026-11-28 22:10 - accent voices in macOS `say`: rejected

`say`'s German/French/Polish/Russian voices read English text with their own language's rules, so
the audio is mostly garbled, not accented: stock WER Anna (de) 0.61, Milena (ru) 0.61, Thomas (fr)
1.29, Zosia (pl) 1.19 on the accent set. Training on that would teach whisper to invent text.
`stt/voice_check.py` screened every installed voice (clean, 6 lines each); training uses only the
16 English voices with WER <= 0.15 plus Anna (0.23) for 15 % of lines. Real accents come from
ElevenLabs and real speech (VoxPopuli) instead.

### 2026-11-28 22:15 - training text

`stt/corpus.py`: 9,000 caller lines from ~280 templates in 10 categories (fake police, grandchild
trick, fake bank, fake officials, credential and pickup lines, real look-alike calls, small talk,
spoken digit codes, euro amounts), each with a spoken form for TTS and a whisper-style written
target. Guard against the held-out sets: 0 exact matches; 906 generated lines dropped for sharing a
6-word run with a held-out line (benchmark turns, test.jsonl, call scripts, digit carriers,
ElevenLabs eval lines). After reading some benchmark lines while checking whisper's number style,
29 templates that paraphrased benchmark/contract lines were deleted or rewritten before any audio
was made.

### 2026-11-28 22:20 - ElevenLabs audio

Model `eleven_multilingual_v2`, 25 lines per request joined by `<break time="1.2s" />`, two takes
per training request, cut back into lines on the 1.2 s silences (`stt/eleven_split.py`; a take
whose cut count doesn't match is dropped, never regenerated). Voice mix chosen by the user:
30 % German-accented English, 70 % British/American. 24 training voices, 8 disjoint eval voices
(`stt/eleven_voices.json`). Pilot batch tr000 (Otto, German accent): 25/25 lines aligned on both
takes, stock base.en WER 0.04 on the clean segments. Cost: 4,508 credits per training batch.

(credits per batch: see the table filled in below)
