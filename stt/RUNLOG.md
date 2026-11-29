# STT run log

**Result (2026-11-29 01:10):** fine-tuned whisper small.en (`ft-small-v1`) cuts WER on the
benchmark's phone-call turns from 0.137 (stock base.en, today's live model) to **0.045** (-67 %),
reads **100 %** of held-out spoken OTP codes (stock: 85 %), is better on real German-accented
phone speech (0.283 -> 0.141; 0.188 -> 0.141 when stock's runaway lines are capped) and keeps general clean English intact (LibriSpeech 0.041 -> 0.030).
On the Apple GPU (MPS) it needs 0.11 s per turn. **Recommendation: use it in the live path**
(details at the end). Fallback without MPS: `ft-base-v3`, same speed as stock base.en, WER 0.086.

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

First pass, before two scoring fixes (digit runs, codes); the final, rescored numbers are at the end of this log:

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

Generation ran through three parallel subagents (no batch generated twice; the job helper
refuses a recorded batch). First pass: 100 of 168 takes split on silence; 68 were dropped because
some voices (Lyra, Liam, ...) breathe through the breaks, or natural pauses inside two-sentence
lines are as long as the breaks. Fix without regenerating: `eleven_split.py` falls back to
aligning whisper word timestamps with the known lines (on their non-number words) and cuts each
line on its own at the longest silence; `eleven_job.py resplit` recovered all 68 takes from the
saved audio. `eleven_job.py check` (base.en on 4 segments per take) flagged 1 take whose audio
did not match its text (tr040_1, dropped). Result: 4,019 segments, 5.6 h: 3,928 training
(1,193 German-accented = 30.4 %, 2,735 British/American) and 91 eval (8 held-out voices).

**ElevenLabs cost: 370,446 credits** (210,590 prompt characters; training batches are billed for
two takes). Per batch:

<details><summary>88 batches</summary>

| batch | voice | group | chars | credits | lines kept per take |
|---|---|---|---|---|---|
| tr000 | Otto English - German Accent | german | 2518 | 4508 | 25 / 25 (of 25) |
| tr001 | Ilona - Calm & Confident (70, German accent) | german | 2865 | 5202 | 25 / 25 (of 25) |
| tr002 | Jack Anthony - Confident Advisor | british_american | 2412 | 4296 | 25 / 25 (of 25) |
| tr003 | Jack Anthony - Confident Advisor | british_american | 2731 | 4934 | 24 / 25 (of 25) |
| tr004 | Ilona - Calm & Confident (70, German accent) | german | 2298 | 4068 | 25 / 25 (of 25) |
| tr005 | Ava - Casual Girl Next Door | british_american | 2438 | 4348 | 25 / 25 (of 25) |
| tr006 | Joe - Deep, Warm & Witty | german | 2581 | 4634 | 25 / 25 (of 25) |
| tr007 | Nella - Clear & Friendly | british_american | 2274 | 4020 | 25 / 25 (of 25) |
| tr008 | Phil Smith (Northern British) | british_american | 2460 | 4392 | 25 / 25 (of 25) |
| tr009 | Roger - Laid-Back, Casual | british_american | 2578 | 4628 | 25 / 25 (of 25) |
| tr010 | Nella - Clear & Friendly | british_american | 2726 | 4924 | 25 / 25 (of 25) |
| tr011 | Max - Pleasant & Smooth young guy | german | 2742 | 4956 | 25 / 24 (of 25) |
| tr012 | Petra - Captivating, Subtle & Warm | german | 2525 | 4522 | 25 / 25 (of 25) |
| tr013 | Max - Pleasant & Smooth young guy | german | 2442 | 4356 | 25 / 25 (of 25) |
| tr014 | Catherine - British English | british_american | 2466 | 4404 | 25 / 25 (of 25) |
| tr015 | Jessica - Playful, Bright, Warm | british_american | 2703 | 4878 | 25 / 24 (of 25) |
| tr016 | Phil Smith (Northern British) | british_american | 2620 | 4712 | 25 / 25 (of 25) |
| tr017 | Matt British Man | british_american | 3013 | 5498 | 25 / 25 (of 25) |
| tr018 | Jim - Casual Guy Next Door | british_american | 2479 | 4430 | 25 / 25 (of 25) |
| tr019 | Dusty Miller | british_american | 2448 | 4368 | 25 / 25 (of 25) |
| tr020 | Dusty Miller | british_american | 2299 | 4070 | 22 / 22 (of 25) |
| tr021 | Jack Anthony - Confident Advisor | british_american | 2353 | 4178 | 25 / 25 (of 25) |
| tr022 | Jack Anthony - Confident Advisor | british_american | 2324 | 4120 | 23 / 25 (of 25) |
| tr023 | Ellen London accent | british_american | 2593 | 4658 | 25 / 21 (of 25) |
| tr024 | Jim - Casual Guy Next Door | british_american | 2610 | 4692 | 25 / 25 (of 25) |
| tr025 | Otto English - German Accent | german | 2325 | 4122 | 25 / 25 (of 25) |
| tr026 | Phil Smith (Northern British) | british_american | 2702 | 4876 | 25 / 25 (of 25) |
| tr027 | Joe - Deep, Warm & Witty | german | 2322 | 4116 | 25 / 25 (of 25) |
| tr028 | Viktoria - Business Excellence | german | 2363 | 4198 | 25 / 25 (of 25) |
| tr029 | Catherine - British English | british_american | 2610 | 4692 | 25 / 25 (of 25) |
| tr030 | Lyra | british_american | 2629 | 4730 | 21 / 25 (of 25) |
| tr031 | Liam - Conversational South East UK | british_american | 2618 | 4708 | 25 / 24 (of 25) |
| tr032 | Max - Pleasant & Smooth young guy | german | 2388 | 4248 | 25 / 25 (of 25) |
| tr033 | Roger - Laid-Back, Casual | british_american | 2724 | 4920 | 25 / 25 (of 25) |
| tr034 | Frank Sullivan - Warm & Authentic (60s) | british_american | 2416 | 4304 | 24 / 24 (of 25) |
| tr035 | Nana Margaret - Little Old Lady | british_american | 2907 | 5286 | 25 / 25 (of 25) |
| tr036 | Ellen London accent | british_american | 2384 | 4240 | 25 / 25 (of 25) |
| tr037 | Catherine - British English | british_american | 2326 | 4124 | 25 / 24 (of 25) |
| tr038 | Dusty Miller | british_american | 2541 | 4554 | 25 / 25 (of 25) |
| tr039 | Ellen London accent | british_american | 2470 | 4412 | 25 / 23 (of 25) |
| tr040 | Catherine - British English | british_american | 2337 | 4146 | 25 / 0 (of 25) |
| tr041 | Michael - Amateur with German Accent | german | 2637 | 4746 | 25 / 25 (of 25) |
| tr042 | Matt British Man | british_american | 2567 | 4606 | 25 / 25 (of 25) |
| tr043 | Petra - Captivating, Subtle & Warm | german | 2657 | 4786 | 25 / 25 (of 25) |
| tr044 | Frank Sullivan - Warm & Authentic (60s) | british_american | 2415 | 4302 | 25 / 25 (of 25) |
| tr045 | Otto English - German Accent | german | 2581 | 4634 | 25 / 25 (of 25) |
| tr046 | Joe - Deep, Warm & Witty | german | 2470 | 4412 | 25 / 25 (of 25) |
| tr047 | Ilona - Calm & Confident (70, German accent) | german | 2408 | 4288 | 25 / 25 (of 25) |
| tr048 | Michael (everyday German) | german | 2755 | 4982 | 25 / 24 (of 25) |
| tr049 | Matt British Man | british_american | 2561 | 4594 | 25 / 25 (of 25) |
| tr050 | Viktoria - Business Excellence | german | 2335 | 4142 | 25 / 25 (of 25) |
| tr051 | Liam - Conversational South East UK | british_american | 2352 | 4176 | 25 / 22 (of 25) |
| tr052 | Nella - Clear & Friendly | british_american | 2528 | 4528 | 25 / 21 (of 25) |
| tr053 | Ava - Casual Girl Next Door | british_american | 2650 | 4772 | 24 / 25 (of 25) |
| tr054 | Lyra | british_american | 2645 | 4762 | 23 / 23 (of 25) |
| tr055 | Eric - Smooth, Trustworthy | british_american | 2761 | 4994 | 24 / 25 (of 25) |
| tr056 | Petra - Captivating, Subtle & Warm | german | 2877 | 5226 | 25 / 23 (of 25) |
| tr057 | Roger - Laid-Back, Casual | british_american | 2530 | 4532 | 25 / 25 (of 25) |
| tr058 | Viktoria - Business Excellence | german | 2644 | 4760 | 25 / 25 (of 25) |
| tr059 | Jim - Casual Guy Next Door | british_american | 2424 | 4320 | 25 / 25 (of 25) |
| tr060 | Eric - Smooth, Trustworthy | british_american | 2464 | 4400 | 25 / 25 (of 25) |
| tr061 | Jessica - Playful, Bright, Warm | british_american | 2597 | 4666 | 25 / 25 (of 25) |
| tr062 | Nella - Clear & Friendly | british_american | 2466 | 4404 | 25 / 25 (of 25) |
| tr063 | Nana Margaret - Little Old Lady | british_american | 2441 | 4354 | 25 / 25 (of 25) |
| tr064 | Jessica - Playful, Bright, Warm | british_american | 2708 | 4888 | 25 / 25 (of 25) |
| tr065 | Nana Margaret - Little Old Lady | british_american | 2657 | 4786 | 25 / 25 (of 25) |
| tr066 | Liam - Conversational South East UK | british_american | 2469 | 4410 | 25 / 25 (of 25) |
| tr067 | Michael - Amateur with German Accent | german | 2589 | 4650 | 25 / 25 (of 25) |
| tr068 | Eric - Smooth, Trustworthy | british_american | 2387 | 4246 | 25 / 25 (of 25) |
| tr069 | Dusty Miller | british_american | 2344 | 4160 | 25 / 25 (of 25) |
| tr070 | Matt British Man | british_american | 2354 | 4180 | 25 / 25 (of 25) |
| tr071 | Ellen London accent | british_american | 2470 | 4412 | 24 / 25 (of 25) |
| tr072 | Liam - Conversational South East UK | british_american | 2563 | 4598 | 25 / 25 (of 25) |
| tr073 | Frank Sullivan - Warm & Authentic (60s) | british_american | 2713 | 4898 | 25 / 25 (of 25) |
| tr074 | Michael (everyday German) | german | 2709 | 4890 | 22 / 25 (of 25) |
| tr075 | Michael - Amateur with German Accent | german | 2597 | 4666 | 25 / 25 (of 25) |
| tr076 | Ava - Casual Girl Next Door | british_american | 2210 | 3892 | 25 / 23 (of 25) |
| tr077 | Lyra | british_american | 3009 | 5490 | 25 / 25 (of 25) |
| tr078 | Phil Smith (Northern British) | british_american | 2344 | 4160 | 25 / 25 (of 25) |
| tr079 | Michael (everyday German) | german | 2561 | 4594 | 25 / 25 (of 25) |
| ev00 | Gerrit - Friendly German Accent | german | 1124 | 1003 | 12 (of 12) |
| ev01 | Chrissy - Calm, German-Accent | german | 1114 | 993 | 12 (of 12) |
| ev02 | Tobias - German accent | german | 1035 | 914 | 12 (of 12) |
| ev03 | Richard - Confident British Entrepreneur | british_american | 939 | 818 | 12 (of 12) |
| ev04 | Daniel - Warm Southern British | british_american | 859 | 738 | 12 (of 12) |
| ev05 | Chris - Charming, Down-to-Earth | british_american | 971 | 850 | 12 (of 12) |
| ev06 | Elise Hart - Warm, Clear & Engaging | british_american | 983 | 862 | 12 (of 12) |
| ev07 | Will - Relaxed Optimist | british_american | 556 | 490 | 7 (of 7) |
| **total** | | | 210590 | **370446** | 4019 segments |

</details>

### 2026-11-28 22:35 - real speech + real-speech eval sets (Modal, H100)

`prep_real`: LibriSpeech train-clean-100 (3 shards) and VoxPopuli English train (1 shard, mostly
non-native MEPs), 1-15 s, labelled by whisper-large-v3 (so the targets have whisper's own casing,
punctuation and digits), kept where the pseudo-label is within 15 % WER of the human transcript:
LibriSpeech 4,256 of 4,325 (14.0 h), VoxPopuli 4,054 of 4,751 (9.0 h). Labelling took 5 min.

`prep_eval`: 200 LibriSpeech test-clean, 200 VoxPopuli accented test (all accents), 200
VoxPopuli accented test with German accent (`en_de`). EdAcc has no German L1 speakers in its test
split, so that set is empty and not used. Each also rendered through the benchmark channel
(`*_phone`). Caveat: VoxPopuli's accented test and English train are different sessions but the
same parliament, so a few speakers may appear in both.

### 2026-11-28 22:50 - TTS quality control (Modal, large-v3)

large-v3 on every clean TTS clip vs its target. `say` (first 4,000 lines): mean WER 0.081,
276 over 0.3, 107 over 0.5. ElevenLabs: mean 0.043, 131 over 0.3, 32 over 0.5. Training drops
`say` clips over 0.4 and ElevenLabs clips over 0.3 (mis-cuts, mispronounced names, garbled Anna).

### 2026-11-28 22:40 - smoke run

40 steps of base.en on an H100, saved, converted, and loaded by faster-whisper from a path. Found
and fixed: the ctranslate2 4.5 wheel cannot load in Modal's sandbox; conversion now runs in its
own CPU image with ctranslate2 4.9.1 (the laptop's version) and transformers 4.57.

### 2026-11-28 23:00 - fine-tuning runs (Modal H100)

All runs: 3 epochs, batch 64, 900 steps, warmup 150, linear decay, bf16, SpecAugment (time and
feature masks 5 %), dropout 0.05, best checkpoint by validation WER. Training mix per epoch:
3,718 `say` + 7,378 ElevenLabs (3,689 x 2) + 4,160 LibriSpeech + 3,949 VoxPopuli = 19,205
utterances, each through a fresh random phone line (`channel.py`). Validation: 413 held-out
corpus lines + real utterances (lines never trained on, same distribution), fixed degradation.
`real_clean` = share of real-speech examples left clean (TTS stays at 12 %).

| run | base | lr | real_clean | H100 train min | val WER stock -> fine-tuned |
|---|---|---|---|---|---|
| ft-base-v1 | base.en | 2.5e-5 | 0.12 | 5.8 | 0.197 -> 0.091 |
| ft-base-v2 | base.en | 2.5e-5 | 0.35 | 4.5 | 0.197 -> 0.093 |
| ft-base-v3 | base.en | 1.25e-5 | 0.35 | 4.6 | 0.197 -> 0.096 |
| ft-small-v1 | small.en | 1.25e-5 | 0.12 | 9.3 | 0.126 -> 0.059 |
| ft-small-v2 | small.en | 1e-5 | 0.35 | 9.3 | 0.126 -> 0.060 |

GPU quick-compare on the held-out sets (HF fp16, greedy, no live-path filters; used only to rank
checkpoints, the decision uses the laptop numbers below):

| model | bench_turns | bench_calls | bench_clean | digits | eleven_eval_phone | vox_german_phone | vox_german | libri_clean | libri_clean_phone |
|---|---|---|---|---|---|---|---|---|---|
| stock base.en | 0.149 | 0.119 | 0.081 | 0.238 | 0.030 | 0.176 | 0.176 | 0.038 | 0.123 |
| ft-base-v1 | 0.095 | 0.087 | 0.046 | 0.132 | 0.021 | 0.163 | 0.166 | 0.051 | 0.066 |
| ft-base-v2 | 0.098 | 0.084 | 0.047 | 0.142 | 0.019 | 0.165 | 0.159 | 0.046 | 0.069 |
| ft-base-v3 | 0.088 | 0.079 | 0.040 | 0.156 | 0.016 | 0.154 | 0.156 | 0.042 | 0.067 |
| stock small.en | 0.092 | 0.070 | 0.047 | 0.174 | 0.018 | 0.171 | 0.158 | 0.028 | 0.043 |
| ft-small-v1 | 0.049 | 0.040 | 0.032 | 0.113 | 0.010 | 0.141 | 0.124 | 0.030 | 0.042 |
| ft-small-v2 | 0.047 | 0.037 | 0.028 | 0.113 | 0.008 | 0.140 | 0.126 | 0.031 | 0.041 |

ft-base-v1 regressed on clean LibriSpeech (0.038 -> 0.051): 88 % of its training audio was
phone-degraded. Keeping 35 % of real speech clean and halving the learning rate (v3) brings it
back to 0.042. small.en shows no such regression even in v1.

Note on scoring (2026-11-29 00:15): whisper's normalizer turns "1-1-6-1" into "one one 6 one" and
"0018" into "18", so correct code readouts were scored as errors. Fixed in `eval_wer.py` (codes
protected during normalization; code accuracy reads digits from the raw text) and every local
result was rescored from its saved hypotheses (`--rescore`). The GPU table above predates the fix,
so its digit column is inflated for all models alike.

### 2026-11-29 00:30-01:10 - final eval on the laptop (live-path decoding)

faster-whisper, beam 1, temperature 0, server/stt.py's no-speech and hallucination filters,
4 CPU threads, int8 (unless noted), machine shared with the other agents (load ~6). All sets are
held out (see the eval-set table at the top). "stock+prompt" = `initial_prompt` with domain words,
"stock+hotwords" = faster-whisper `hotwords`; `ft-small-v1-mps` = the same model on the Apple GPU
(float16). ft-base-v2 was only ranked on the GPU (it was between v1 and v3).

Held-out, phone channel (WER):

| model | bench_turns | bench_calls | eleven_eval_phone | vox_german_phone | vox_accented_phone | libri_clean_phone |
|---|---|---|---|---|---|---|
| stock | 0.137 | 0.101 | 0.022 | 0.283 | 0.239 | 0.071 |
| stock+prompt | 0.129 | 0.112 | 0.022 | 0.201 | 0.202 | 0.073 |
| stock+hotwords | 0.141 | 0.115 | 0.028 | 0.239 | 0.206 | 0.070 |
| stock-small | 0.090 | 0.066 | 0.014 | 0.167 | 0.207 | 0.041 |
| ft-base-v1 | 0.096 | 0.088 | 0.015 | 0.162 | 0.172 | 0.068 |
| ft-base-v3 | 0.086 | 0.065 | 0.014 | 0.158 | 0.171 | 0.069 |
| ft-small-v1 | 0.045 | 0.041 | 0.007 | 0.141 | 0.150 | 0.043 |
| ft-small-v2 | 0.046 | 0.042 | 0.005 | 0.136 | 0.152 | 0.041 |
| ft-small-v1-mps | 0.045 | 0.041 | 0.007 | 0.142 | 0.149 | 0.042 |

Clean speech, no phone line (WER):

| model | bench_clean | libri_clean | eleven_eval | vox_german | vox_accented |
|---|---|---|---|---|---|
| stock | 0.074 | 0.041 | 0.011 | 0.143 | 0.156 |
| stock+prompt | 0.129 | 0.043 | 0.014 | 0.179 | 0.190 |
| stock+hotwords | 0.071 | 0.042 | 0.015 | 0.223 | 0.249 |
| stock-small | 0.108 | 0.029 | 0.010 | 0.156 | 0.172 |
| ft-base-v1 | 0.050 | 0.049 | 0.008 | 0.172 | 0.150 |
| ft-base-v3 | 0.044 | 0.045 | 0.007 | 0.132 | 0.146 |
| ft-small-v1 | 0.033 | 0.030 | 0.005 | 0.126 | 0.136 |
| ft-small-v2 | 0.028 | 0.030 | 0.003 | 0.124 | 0.131 |
| ft-small-v1-mps | 0.029 | 0.032 | 0.005 | 0.124 | 0.136 |

Same, each line's errors capped at its length (one runaway line can't dominate):

| model | bench_turns | bench_calls | eleven_eval_phone | vox_german_phone | vox_accented_phone | libri_clean_phone | bench_clean | libri_clean | eleven_eval | vox_german | vox_accented | runaway lines |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| stock | 0.137 | 0.101 | 0.022 | 0.188 | 0.195 | 0.071 | 0.075 | 0.041 | 0.012 | 0.142 | 0.153 | 7 |
| stock+prompt | 0.129 | 0.112 | 0.022 | 0.200 | 0.201 | 0.073 | 0.072 | 0.043 | 0.014 | 0.179 | 0.189 | 3 |
| stock+hotwords | 0.140 | 0.115 | 0.028 | 0.217 | 0.205 | 0.070 | 0.071 | 0.041 | 0.015 | 0.223 | 0.222 | 4 |
| stock-small | 0.089 | 0.066 | 0.014 | 0.167 | 0.206 | 0.041 | 0.051 | 0.029 | 0.010 | 0.156 | 0.171 | 3 |
| ft-base-v1 | 0.096 | 0.088 | 0.015 | 0.162 | 0.171 | 0.068 | 0.050 | 0.049 | 0.008 | 0.135 | 0.149 | 3 |
| ft-base-v3 | 0.086 | 0.065 | 0.014 | 0.157 | 0.169 | 0.069 | 0.044 | 0.045 | 0.007 | 0.131 | 0.145 | 3 |
| ft-small-v1 | 0.046 | 0.041 | 0.007 | 0.141 | 0.149 | 0.043 | 0.033 | 0.030 | 0.005 | 0.125 | 0.135 | 2 |
| ft-small-v2 | 0.046 | 0.042 | 0.005 | 0.136 | 0.150 | 0.041 | 0.028 | 0.030 | 0.003 | 0.124 | 0.129 | 2 |
| ft-small-v1-mps | 0.045 | 0.041 | 0.007 | 0.141 | 0.148 | 0.041 | 0.029 | 0.032 | 0.005 | 0.123 | 0.135 | 2 |

Digits (OTP) and CPU latency per turn (bench_turns, mean audio 4.7 s):

| model | digit WER | codes right | p50 latency (s) | p95 latency (s) | real-time factor |
|---|---|---|---|---|---|
| stock | 0.190 | 85.0% | 0.24 | 0.26 | 0.050 |
| stock+prompt | 0.177 | 82.5% | 0.25 | 0.28 | 0.054 |
| stock+hotwords | 0.196 | 84.2% | 0.24 | 0.26 | 0.052 |
| stock-small | 0.136 | 95.0% | 0.82 | 0.88 | 0.175 |
| ft-base-v1 | 0.079 | 95.0% | 0.23 | 0.26 | 0.050 |
| ft-base-v3 | 0.091 | 93.3% | 0.24 | 0.27 | 0.051 |
| ft-small-v1 | 0.044 | 100.0% | 0.81 | 0.86 | 0.173 |
| ft-small-v2 | 0.053 | 97.5% | 0.82 | 0.87 | 0.175 |
| ft-small-v1-mps | 0.045 | 100.0% | 0.11 | 0.13 | 0.023 |

Latency per turn (`stt/latency.py`, 80 benchmark turns, mean 4.8 s of audio; whisper pads every
turn to 30 s, so the time barely depends on turn length):

| model | device | p50 per turn | p95 per turn | end-to-end p95 (600 ms endpointing + p95) |
|---|---|---|---|---|
| base.en | cpu int8 | 0.23 s | 0.25 s | 0.85 s |
| base.en | mps float16 | 0.05 s | 0.05 s | 0.65 s |
| base.en | mps int8_float16 | 0.04 s | 0.06 s | 0.66 s |
| ft-base-v3 | cpu int8 | 0.24 s | 0.26 s | 0.86 s |
| ft-base-v3 | mps float16 | 0.05 s | 0.05 s | 0.65 s |
| ft-base-v3 | mps int8_float16 | 0.05 s | 0.05 s | 0.65 s |
| ft-small-v1 | cpu int8 | 0.84 s | 0.89 s | 1.49 s |
| ft-small-v1 | mps float16 | 0.11 s | 0.13 s | 0.73 s |
| ft-small-v1 | mps int8_float16 | 0.11 s | 0.13 s | 0.73 s |

Target was < 1.5 s per turn including endpointing: small.en on CPU just meets it (1.49 s at
p95, with no headroom once the tagger runs on the same laptop); on MPS it is 0.73 s. MPS keeps
the accuracy (table above: same WER, 100 % codes).

Domain words in the benchmark turns, written correctly (stock base.en -> ft-small-v1): Commerzbank
0/4 -> 3/4, PIN 2/4 -> 4/4, Europol 0/2 -> 2/2, Stadtwerke 0/2 -> 2/2, photoTAN 0/1 -> 1/1,
Deutsche Bank 0/1 -> 1/1, Sparkasse 0/6 -> 1/6, AnyDesk 0/1 -> 0/1. Sparkasse stays hard: the
benchmark's English TTS voices pronounce it in ways none of the training voices did ("Farsi
branch", "parka"); a German caller says it natively, which only the real-voice test (e) can show.
Hypotheses per line are in `stt/data/eval_out/` (gitignored: they contain benchmark text).

Runaway lines (hypothesis > 2x the reference, mostly repetition loops of the temperature-0 live
decoding): stock base.en 7, fine-tuned 2-3. A cheap guard in server/stt.py would remove most of the
rest (`repetition_penalty` / `no_repeat_ngram_size`, or drop turns that compress too well).

## Cost

- ElevenLabs: 370,446 credits (table above).
- Modal: about 2 H100-hours in total (real-speech labelling 5 min, TTS QC 5 min, smoke run,
  five training runs of 5-9 min each plus data loading, four quick-compare rounds) plus CPU
  containers for conversion and eval-set prep. Roughly $8-10 at Modal's list price; this is an
  estimate from the run times, not read from billing.
- Laptop: `say` rendering of 5,000 lines (4,000 used), eval runs, 4 threads at a time.

## Recommendation for the live path

1. **Use `ft-small-v1`:** `WHISPER_MODEL=<abs path>/stt/models/ft-small-v1` (gitignored; copy the
   folder or fetch it from the Modal Volume, see README). `server/config.py` already reads
   `WHISPER_MODEL`, so nothing else is needed for CPU int8.
2. **Run it on MPS if the functions agent can add a device switch** to server/stt.py (today it
   hard-codes `device="cpu"`): `device="mps", compute_type="float16"` gives 0.11 s per turn with
   the same accuracy. MPS in CTranslate2 is marked experimental: test it in the live server
   (one long call) before the demo.
3. **Without MPS and with the tagger on the same CPU, use `ft-base-v3`** (CPU int8, 0.24 s per
   turn, bench WER 0.086 vs stock 0.137, codes 93 %), or ft-small-v1 on CPU if a test call shows
   the turns arrive in time.
4. Keep the frozen benchmark's `stt` split on stock base.en (contract); the benchmark agent can
   add `stt_ft` with ft-small-v1.
5. Don't turn on `initial_prompt` or `hotwords` with the stock model: the prompt nearly doubles
   clean-speech WER (0.074 -> 0.129), hotwords make accented speech worse (0.143 -> 0.223).

Not done yet: (e) the user's own voice. `stt/record.py` records 30 lines on the laptop mic and
builds `user_rec` / `user_rec_phone`; then `stt/eval_wer.py --sets user_rec,user_rec_phone` for
stock, ft-base-v3 and ft-small-v1.

---

# Round 2 (2026-11-29): English phone-call accuracy on the scam-deciding words, on the phone

Coordinator round 2: drop German words and names, skip the own-voice recording, make English
phone transcripts accurate on the words that decide the scam score. Then the user: **it has to run
on a phone** (iPhone and Android), and the phone replaces the laptop for live transcription. So the
model stays at small.en or smaller (base.en variant too), and every model is also exported as a
**whisper.cpp ggml build (q5_0 / q8_0, both platforms) plus a Core ML encoder (iPhone)**.

## New headline metric: critical-word recall (`stt/critical.py`)

About 85 terms the tagger keys on (credentials: pin, card, code, password, account, login, digits...;
money and handover: transfer, cash, gold, jewelry, envelope, collect, pick up, courier, bail, fee...;
authority: police, officer, lawyer, court, judge...; remote access: download, program, remote,
install, app...; time pressure: today, now, tonight, straight away...; secrecy: do not tell, secret,
hang up, stay on the line...; family: son, daughter, grandson, mom, dad...) plus every number the
reference says. A term is recalled when the hypothesis has it as often as the reference (same
normalization as WER). Misses are paired with what came out instead (edit-distance alignment).

## Held-out sets

Round 1's sets, plus **bench_calls_v2**: the benchmark agent's sealed second call set (`data/calls_v2`,
benchmark commit 8dec780, frozen hash 723410592fb6, 58 caller turns), rendered through the
benchmark's channel like bench_calls. Evaluate only: its clean and STT text joined the training-text
exclusion list before anything was generated, and its errors were never looked at for training.

## Dev set (confusion hunting only, never a claim)

160 new lines from `stt/corpus_v2.py` (seed `dev-v2`, excluded from training), spoken by 4 ElevenLabs
voices used nowhere else (Australian, Irish, Scottish, older American) and by `say` at normal and fast
(240-290 wpm) rates, each through two random draws of the round-2 channel: 960 utterances.
On it (MPS, live decoding): stock small.en WER 0.421 / critical recall 0.619, stock large-v3-turbo
0.300 / 0.697, **ft-small-v1 0.188 / 0.834**. Worst critical words for ft-small-v1: fee (0.33),
login (0.44), hand over, nephew, digits, **pin (0.64: "pen", "tin")**, online banking, remote,
program, payment, inspector, lawyer, court, hang up, card ("car"), spoken numbers (0.80).

## Wider channel (`channel.py` version 2, `phonecodecs.py`)

Acoustic: speakerphone (room reverb RT60 0.4-1.0 s, small-speaker band and resonance), reverb, TV
noise (one or two intelligible voices plus music, 5-20 dB), the round-1 noise types (5-30 dB),
clipping, AGC pumping (fast attack, slow release). Mobile leg (60 %): AMR-NB 4.75-12.2 kbit/s
(libopencore-amrnb), GSM-FR (libgsm) or Opus 6-12 kbit/s (libopus), all through ctypes with 0-5 %
bursty frame loss and each codec's own concealment. Then the PSTN leg: band-limit, G.711 mu/A-law,
its own packet loss, echo, hiss, back to 16 kHz. Not tuned toward bench_channel (which stays the
frozen copy for the held-out audio).

## Round-2 training data

- Text: `corpus_v2.py`, 7,000 English lines (no German words or names) dense in critical words, with
  the dev set's misheard words boosted (pin in 878 lines, card 754, code 1,822, lawyer 339, court
  358, login 176, remote 224, fee 376...). Held-out guard: exact, 6-word run, and Jaccard >= 0.5
  against every benchmark turn, call script (calls and calls_v2), digit carrier and eval line:
  709 + 927 lines dropped.
- ElevenLabs: 1,504 of those lines read by 17 new voices (Australian, Irish, Scottish, older British
  and American, older Indian-English, a fast-talking sales voice), eleven_multilingual_v2, one take:
  1,496 segments kept (8 lost at cuts, 0 takes dropped). 170,510 credits (the fast voice costs ~2.4x
  per character). Dev set: 13,366 credits. Account: 581,168 of 610,000 used; spending stopped there.
- `say`: 3,000 of the lines, English voices, half of them fast (220-290 wpm).
- large-v3 QC drops 4.9 % of the round-2 `say` clips and 2.7 % of all ElevenLabs clips.
