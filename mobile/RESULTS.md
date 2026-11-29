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

_Pending: needs the Apple ID in Xcode for signing (see the coordinator thread)._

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
