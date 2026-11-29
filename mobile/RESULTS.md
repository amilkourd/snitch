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

iPhone17,1, iOS 26.6.1, 8 GB RAM, Release build (Hermes), whisper encoder on Core ML, whisper decoder
and tagger on Metal. Run 2026-11-29 04:06-04:12 with "Benchmark all models", started from the Mac
(`snitchphone://bench-all`); results file pulled with `devicectl` and printed with
`scripts/device_results.py`. Tagger in "full" mode (the whole JSON object generated, as on the laptop).

**Warm runs** (pass 2, both calls, 14 turns each, turns analysed back to back):

| whisper | tagger | STT p50 / p95 ms | tagger p50 / p95 ms | turn end to scores p50 / p95 / max ms | peak memory MB | exact tags vs script (all passes) |
|---|---|---|---|---|---|---|
| fine-tuned v1 | Qwen3-0.6B v3 | 725 / 976 | 1463 / 1880 | 2227 / 2918 / 3493 | 1258 | 28/28 |
| fine-tuned v1 | LFM2.5-350M E2 | 1375 / 1568 | 1105 / 1204 | 2638 / 2724 / 2737 | 823 | 26/28 |
| stock | Qwen3-0.6B v3 | 1045 / 1191 | 1666 / 1734 | 2754 / 2920 / 3047 | 1305 | 26/28 |
| stock | LFM2.5-350M E2 | 1434 / 1592 | 1086 / 1194 | 2632 / 2698 / 2710 | 1096 | 26/28 |

- Cold (pass 1) runs are within 10 % of the warm ones: the models are warmed up at load.
- Loads: whisper 0.2-0.3 s, Qwen 0.8-1.0 s, LFM 0.1-0.8 s (memory-mapped).
- Memory is the app's resident size (`task_info`), models mmapped. With Qwen + whisper: about 1.25-1.3 GB;
  with LFM + whisper: 0.8-1.1 GB.
- The same STT model ran 0.7 s per turn in the first pair and 1.4 s later in the run. The pairs ran
  one after another for 6 minutes, so this is most likely thermal throttling, not the tagger. A repeat
  run per pair will tell.
- App size: Qwen 609 MB, LFM 361 MB, each whisper 167 MB + 169 MB Core ML encoder. Shipping one
  tagger and one whisper: about 0.95 GB (Qwen) or 0.7 GB (LFM).

**Parity on the phone** (script text, no STT) vs llama-server on the laptop, same GGUF and prompt:
Qwen3 v3 vs :8007 and LFM E2 vs :8003, 14 turns x 10 tactics each: 140/140 pairs agree at 0.5 for both,
max |dp| 0.003.

**Against the target** (end of caller turn to risk on screen at most 1.5 s): not met in full mode. Turn
end to scores is 2.2 s p50 with the best pair. The tagger generates the whole object (~60 tokens), one
decode per token, which is most of the time.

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
