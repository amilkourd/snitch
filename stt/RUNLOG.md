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
