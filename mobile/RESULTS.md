# Phone app results

On-device speech-to-text and tagging for one caller turn at a time, as docs/CONTRACT.md "Phone app"
specifies: 600 ms endpointing (the same code as `server/stt.py`), whisper.cpp, then the Distil
tagger in llama.cpp at temperature 0 with the frozen prompt, p("1") per tactic from the top-5 token
probabilities. Target: end of caller turn to risk on screen at most 1.5 s on the iPhone 16 Pro.

**Inputs.** Two synthetic calls from `data/calls/` on the benchmark branch (never `calls_v2`),
rendered by `scripts/make_fixtures.py` through the benchmark's own phone channel (macOS `say` at
8 kHz, pink noise at each turn's SNR, 300-3400 Hz band, mu-law, 16 kHz):
`scam_police_bail` (8 caller turns, 66 s) and `real_doctor_reminder` (6 caller turns, 38 s).

**Models.** Tagger `snitch-lfm350m-v2-3.gguf` (LFM2.5-350M, E2 train set, Q8_0, 379 MB, sha1
a315166c). Whisper: stock `small.en` q5_0 (175 MB) with the Core ML encoder from the STT agent's
export. System prompt sha1 d63e147d73fd.

**How it's measured.** Test screen, "Benchmark": each call twice (pass 1 cold, pass 2 warm), turns
analysed one after another. "Turn end to scores" runs from the moment the endpointer closes the turn
to the moment the 10 probabilities are ready (STT + tagger + overhead). On a live call the server's
risk round trip comes on top: one websocket message each way plus `server/risk.py`.

## iPhone 16 Pro

iPhone17,1, iOS 26.6.1, 8 GB RAM, Release build (Hermes). Whisper encoder on Core ML, whisper decoder
and tagger on Metal. Each run is "Benchmark all models", started from the Mac
(`snitchphone://bench-all`); the results file is pulled with `devicectl` and printed with
`scripts/device_results.py`.

### Shipping configuration: tagger in skeleton mode (run 2026-11-29 04:21-04:24)

**Warm runs** (pass 2, both calls, 14 turns each, turns analysed back to back):

| whisper | tagger | STT p50 / p95 ms | tagger p50 / p95 ms | turn end to scores p50 / p95 / max ms | peak memory MB | exact tags vs script (all passes) |
|---|---|---|---|---|---|---|
| **fine-tuned v1** | **Qwen3-0.6B v3** | **602 / 643** | **446 / 456** | **1043 / 1094 / 1106** | 1337 | **28/28** |
| fine-tuned v1 | LFM2.5-350M E2 | 877 / 966 | 366 / 379 | 1238 / 1341 / 1344 | 878 | 26/28 |
| stock | Qwen3-0.6B v3 | 856 / 935 | 629 / 660 | 1479 / 1578 / 1586 | 1317 | 26/28 |
| stock | LFM2.5-350M E2 | 880 / 948 | 357 / 381 | 1243 / 1315 / 1322 | 1090 | 26/28 |

- **Target met:** end of caller turn to scores is 1.04 s p50 / 1.11 s max with fine-tuned whisper +
  Qwen3 v3. That leaves about 0.4 s for the `/phone` round trip and `server/risk.py` within the 1.5 s
  budget.
- Cold (pass 1) runs are within 5 % of the warm ones: the models are warmed up at load.
- All 112 turns were scored in skeleton mode (no fallback to full generation).
- **Skeleton vs full generation on the phone**, same text: max |dp| 0.0003 (Qwen) and 0.0010 (LFM),
  identical tags on 14/14 turns each.
- **Phone (skeleton) vs llama-server on the laptop**, same text, same GGUF and prompt (Qwen3 v3 vs :8007,
  LFM E2 vs :8003): 140/140 (turn, tactic) pairs agree at 0.5 for both, max |dp| 0.003.
- Memory is the app's resident size (`task_info`), models mmapped: about 1.3 GB with Qwen + whisper,
  0.9-1.1 GB with LFM + whisper.
- The alternate slot now holds LFM2.5-350M **E4** (`snitch-lfm350m-v4.gguf`, the coordinator's
  smallest-phone option; the table above ran E2). E4 in the simulator vs llama-server :8008, scam call
  script text: 80/80 pairs agree at 0.5, max |dp| 0.053, skeleton mode throughout.
- App size: Qwen 609 MB, LFM 361 MB, each whisper 167 MB + 169 MB Core ML encoder. Shipping one tagger
  and one whisper: about 0.95 GB (Qwen) or 0.7 GB (LFM). The dev build bundles all four (1.6 GB).

### Before: tagger in full mode (run 2026-11-29 04:06-04:12)

The whole JSON object generated token by token (~60 decodes), as on the laptop. Same calls; this run
also still had the llama.rn bug that returned every earlier completion's tokens with each new one.

| whisper | tagger | STT p50 / p95 ms | tagger p50 / p95 ms | turn end to scores p50 / p95 / max ms | peak memory MB | exact tags vs script |
|---|---|---|---|---|---|---|
| fine-tuned v1 | Qwen3-0.6B v3 | 725 / 976 | 1463 / 1880 | 2227 / 2918 / 3493 | 1258 | 28/28 |
| fine-tuned v1 | LFM2.5-350M E2 | 1375 / 1568 | 1105 / 1204 | 2638 / 2724 / 2737 | 823 | 26/28 |
| stock | Qwen3-0.6B v3 | 1045 / 1191 | 1666 / 1734 | 2754 / 2920 / 3047 | 1305 | 26/28 |
| stock | LFM2.5-350M E2 | 1434 / 1592 | 1086 / 1194 | 2632 / 2698 / 2710 | 1096 | 26/28 |

Skeleton mode cut the tagger from 1.46 s to 0.45 s (Qwen) and from 1.1 s to 0.37 s (LFM). STT also ran
faster in the second run (0.6 vs 0.7-1.4 s); the first run was hotter and longer, so part of that
difference is likely thermal.

### Live relay through the Cloudflare hub (run 2026-11-29 06:16)

The iPhone app connected to `mobile/cloud-relay` (Worker + Durable Object, free plan) over the
internet, with no laptop in the path. `test/sim_call.py` played Vonage: it streamed
scam_police_bail.wav to the hub's `/audio` in real time, the hub forwarded the frames to the phone,
and the phone sent back the scores (ft-small-v4 + Qwen3-0.6B v3, skeleton mode).

| turns tagged | STT ms (min-max) | tagger ms (min-max) | orange | red |
|---|---|---|---|---|
| 8/8 | 517-638 | 417-441 | turn 4 (police + secrecy) | turn 5 (police + money) |

Same tags and levels as the laptop server and the local hub. The warning went out as `ui_only`
(sim call, no Vonage credentials on the Worker yet).

## Android emulator (Pixel 10 AVD, arm64, Android 17 / API 37, 4 cores)

Same codebase, debug APK, llama.cpp and whisper.cpp built from source for arm64-v8a (CPU only: no
Hexagon SDK on this Mac, no Core ML on Android). Models copied into the app's private files folder.
Fine-tuned whisper + Qwen3-0.6B v3 in skeleton mode, `scam_police_bail`, cold run (2026-11-29 04:37):

| turns | STT p50 / p95 ms | tagger p50 / p95 ms | turn end to scores p50 / max ms | exact tags vs script |
|---|---|---|---|---|
| 8 | 4877 / 5117 | 925 / 1111 | 5776 / 6103 | 8/8 |

The emulator runs whisper on 4 emulated cores without a GPU or NPU, so these numbers say nothing about
an Android phone; they show the same pipeline and the same tags on Android.

## iOS Simulator (iPhone 17 Pro, iOS 26.5, on the M-series Mac)

Not representative of the phone: in the simulator whisper's Core ML encoder runs on the Mac's CPU
(no Neural Engine) and whisper's Metal path is off.

| call | turns | STT p50 / p95 ms | tagger p50 / p95 ms | turn end to scores p50 / max ms |
|---|---|---|---|---|
| scam_police_bail | 8 | 4419 / 4598 | 494 / 546 | 4906 / 5130 |

Tags through STT matched the call script on all 8 turns (turn 4 also gets shock 0.52).
Through the `/phone` relay (server in sim mode, `ANALYSIS_MODE=phone`), end of caller turn to risk on
the Oma screen was 3.3 s, almost all of it STT on the Mac CPU.

## Parity with the laptop

`llama.rn` reported p = 1.0 / 0.0 at temperature 0 (post-sampling probabilities). With
`patches/llama.rn+0.12.9.patch` it reports the raw-logit softmax, like llama-server. Same text,
same GGUF, phone (simulator, Metal) vs llama-server on :8003:

| scam_police_bail turn | tactic | phone | llama-server |
|---|---|---|---|
| 1 | claims_police | 0.9998 | 0.9997 |
| 2 | claims_relative | 0.0140 | 0.0161 |
| 4 | shock | 0.3488 | 0.3800 |
| 4 | secrecy | 0.6227 | 0.6399 |
| 5 | money_request | 0.9965 | 0.9965 |
| 7 | pickup | 1.0000 | 1.0000 |

All 80 (turn, tactic) pairs agree at the 0.5 threshold; the largest difference is 0.031.
