# Snitch

**A scam-call guard for grandma that runs on her phone.** Snitch listens to the caller, spots the
tricks scammers use (fake police, the grandchild in trouble, the "bank security team"), and warns
her before the money question, while the call is still going.

The speech-to-text and the scam model both run **on the phone**. No cloud AI listens to the call,
and no audio or transcript is ever stored.

Built at Big Berlin Hack 2026 (Distil Labs track: "Going Offline") by **Amil Kourdoughli**.

![From base model to the final tagger](eval/out/pitch.png)

| | untuned base model | keyword rules | **Snitch** |
|---|---|---|---|
| tactic detection, micro-F1 (held-out, real phone-audio transcripts) | 0.30 | 0.69 | **0.89** |
| real calls that only *sound* like scams, wrongly flagged | – | 30% | **11%** |
| sealed test calls never seen in training: scams red **before the money ask** | – | – | **5 / 5** |
| end of the caller's sentence → scam score, **on an iPhone 16 Pro** | – | – | **1.04 s** |

---

## The problem

Shock calls are an industrial business. In Germany alone, fake police calls cost victims about
**€49.5M** (around **€10,000 per case**), and grandchild-trick and shock calls about **€49M** more,
with 6,656 grandchild-trick and shock-call cases recorded in 2024.

The trick is always the same: **cut the victim off from everyone.** "Don't tell anyone, don't call
your bank, stay on the line." By the time a relative hears about it, the money is gone.

Snitch is the relative who is always on the line.

## What happens during a call

```mermaid
sequenceDiagram
    participant S as Caller
    participant V as Vonage number
    participant R as Snitch relay (Cloudflare)
    participant P as Grandma's iPhone
    S->>V: calls grandma's protected number
    V->>P: rings her phone (normal call)
    V->>R: streams ONLY the caller's voice
    R->>P: caller audio (websocket)
    Note over P: on-device: whisper → tactic model → 10 probabilities
    P->>R: scores (no audio, no text stored)
    Note over R: fixed scam-score formula → green / orange / red
    R->>V: warning played into grandma's ear only
    R->>P: screen turns red, one big "Hang up" button
```

- **Green / orange / red** on a full-screen display she can read without glasses.
- **A spoken warning only she hears.** The caller never hears it.
- **"It's me, grandma":** when the caller claims to be family, Snitch texts a one-time code to the
  *real* relative's number. The caller can't read it back, and that settles it.
- **One big button** hangs up. Snitch never hangs up for her. She stays in control.

## How it works

```
caller audio ──▶ whisper (fine-tuned, on device) ──▶ one caller turn of text
   ──▶ tactic tagger (Distil-trained 0.6B, on device) ──▶ P(tactic) for 10 tactics
   ──▶ scam score (fixed formula) ──▶ green / orange / red ──▶ actions
```

**10 tactics**, labelled per caller turn: `claims_relative`, `claims_police`, `claims_bank`,
`claims_official`, `shock`, `urgency`, `secrecy`, `money_request`, `credential_request`, `pickup`.

**The model does not decide.** It reports what the caller is doing, as a probability per tactic
read straight from the token log-probabilities. A small, auditable formula turns those into a
score: an authority claim × a money ask is red; family + money + pressure is red unless the OTP
check passed; secrecy + money is red; shock + urgency alone is orange. Every action is a plain
rule on that score. The full spec is in [`docs/CONTRACT.md`](docs/CONTRACT.md) and
[`server/risk.py`](server/risk.py).

---

## Training the scam model with Distil Labs

The goal: a model small enough for a phone that tags scam tactics as well as a large cloud model.
Distil Labs turns a task description and a few dozen examples into a fine-tuned small model, using
a big teacher model to generate and label the training data.

**1. Task definition.** One caller turn in, a fixed JSON object out, with all 10 tactics in a
fixed order, each 0 or 1:
```json
{"claims_relative": 0, "claims_police": 1, "claims_bank": 0, "claims_official": 0, "shock": 1,
 "urgency": 0, "secrecy": 0, "money_request": 1, "credential_request": 0, "pickup": 0}
```
Fixed slots mean every label has a known position, so its probability is just P("1") at that slot.
That's the 0–1 signal the scam score needs.

**2. Seeds and prompt.** 62 hand-checked seed turns (scam lines, real look-alike calls, small talk).
Three rounds of teacher evaluations sharpened the label definitions before the prompt was frozen
([`model/system_prompt.txt`](model/system_prompt.txt)). The teacher (GLM 5.3 on the Distil
platform) scores 0.848 exact match on the internal test.

**3. Synthetic data → train → error analysis → targeted top-up, repeated.** Each round, Distil
generated new turns, a validator enforced the labelling rules, the students were trained, and
their mistakes defined the next top-up: unnamed officials, family words, logins, hand-overs,
indirect deadlines, and finally 1,273 **hard negatives** (real banks, nurses, insurers and
neighbours that sound like scams but aren't).

**4. Real speech-to-text noise.** Phone audio doesn't produce clean text. Thousands of training
sentences were spoken by TTS voices, pushed through a simulated phone line and transcribed by
whisper, so the model learns from real STT mistakes ("your pin" → "you're thin").

**5. Two students, one winner.**

| version | student | train rows | own test exact | held-out micro-F1 (live STT) | look-alike false alarms |
|---|---|---|---|---|---|
| base | Qwen3-0.6B | – | 0.148 | 0.30 | – |
| it4 | Qwen3-0.6B | 3,277 | 0.806 | 0.86 | 10% |
| E2 | LFM2.5-350M | 3,641 | 0.838 | 0.89 | 17% |
| **v3** | **Qwen3-0.6B** | **4,896** | **0.833** | **0.89** | **11%** ✅ final |
| E4 | LFM2.5-350M | 7,159 | **0.861** (above the teacher) | **0.91** | 18% |

The final model was picked by a rule written down *before* the last round: lowest false alarms on
real look-alike calls without losing recall. LFM2.5-350M E4 is the most accurate and the smallest,
and it beat its own teacher, but it still flags too many real calls. Total platform spend for every
training round: about **$10**.

**6. Ship it.** Merge → GGUF Q8_0 (639 MB) → llama.cpp: `llama-server` on a laptop (102 ms per
turn on an M5 Max), `llama.rn` on the phone. On the phone the model only predicts the 10 value
tokens ("skeleton scoring", identical probabilities), which takes the tagger from 1.46 s to
0.45 s per turn.

Full run log, every round with costs and scores: [`model/RUNLOG.md`](model/RUNLOG.md).

## Retraining whisper for dirty phone calls

Stock whisper is trained on clean speech. A scammer on a phone line comes through band-limited,
compressed and noisy, and the one word that matters ("pin", "card", "code", "bail") is the one it
mishears. So whisper was fine-tuned on phone audio.

- **Voices:** about 5,400 lines read by ElevenLabs voices (German-accented, British, American,
  Australian, Irish, Scottish, older and fast-talking speakers), about 7,000 lines from macOS
  voices, and 23 h of real speech (LibriSpeech, VoxPopuli) so general English doesn't get worse.
- **Phone-line simulator:** speakerphone reverb, TV noise, clipping, AGC pumping, mobile codecs
  (AMR-NB, GSM-FR, Opus at 6–12 kbit/s) with bursty packet loss, then the landline leg (G.711
  μ-law/A-law, band-limit, echo, hiss).
- **Text dense in the words that decide the score,** with every held-out benchmark line filtered
  out (exact, 6-word overlap and near-paraphrase checks).
- **Training:** H100s on Modal, 5–12 minutes per run, then export to CTranslate2 (laptop), ggml
  q5_0 (phone) and a Core ML encoder (iPhone Neural Engine).

| held-out, through a phone line | stock whisper | **fine-tuned small.en** |
|---|---|---|
| word error rate, benchmark phone turns | 0.137 (base.en) | **0.038** |
| critical-word recall (pin, card, police, bail, …), mobile channel | 0.760 (small.en) | **0.905** |
| spoken OTP codes read right | 85% | **99%** |
| clean English, LibriSpeech word error rate | 0.041 (base.en) | **0.035** (no regression) |

On the iPhone 16 Pro it transcribes a turn in about 0.6 s. Details: [`stt/RUNLOG.md`](stt/RUNLOG.md).

---

## An honest benchmark

A scam detector that cries wolf gets switched off, and a benchmark that leaks into training proves
nothing. So the evaluation was built to be hard to fool:

- **230 held-out caller turns** (scams, real look-alike calls, small talk), every label reviewed
  by a second blind annotator (91% raw agreement, then adjudicated with written rules).
- **Real speech-to-text:** every turn is spoken, sent through a phone line and transcribed, and the
  model is scored on what whisper actually wrote.
- **Leak guard:** every training row is checked against hashed 6-word runs of the benchmark. Anything
  that ever touched the benchmark is reported separately, and the headline numbers use the
  leak-free 176 turns.
- **A sealed call set:** 10 fresh calls (fake tech support, fake lawyer, "new number, it's your
  son", a card courier, a utility cut-off, plus five real look-alikes), scored **once**, on the
  final model.

**Result on the sealed calls (live chain: fine-tuned whisper + final model):** all 5 scams turn red
by the money ask, one of them 13 s early. One of the 5 real calls (an insurer booking an assessor)
also goes red, and a real bank callback gets an orange warning. That's why Snitch only ever warns
and never hangs up on its own. Full report: [`eval/out/results.md`](eval/out/results.md).

## The phone app

[`mobile/`](mobile/) is one React Native codebase for iPhone and Android, with whisper.cpp
(`whisper.rn`, Core ML encoder on iOS) and llama.cpp (`llama.rn`) on the device.

| iPhone 16 Pro, warm | |
|---|---|
| speech-to-text per turn | ~0.6 s |
| tactic model per turn | 0.45 s |
| end of caller turn → scores | **1.04 s p50, 1.11 s max** |
| tagging vs the laptop server | 140/140 identical decisions |
| memory / app size | 1.3 GB peak / ~0.95 GB |

The same code runs on Android: it's tested in the emulator, but not yet on a real Android phone.
Pairing is one QR scan from the iPhone camera.

## The relay: no laptop, no server to babysit

Phones can't read cellular call audio, so the call goes through a Vonage number. A
**Cloudflare Worker + Durable Object** ([`mobile/cloud-relay/`](mobile/cloud-relay/)) bridges it:
it answers the call, forwards only the caller's voice to the phone, runs the scam-score formula, and
fires the Vonage actions (whispered warning, OTP SMS, hang-up). It runs on Cloudflare's free plan.
It has no speech-to-text, keeps no audio or text, and refuses every request without the right key.
`src/risk.ts` is checked against `server/risk.py` on 400 random calls (identical to 1e-12).

The Python server in [`server/`](server/) runs the same pipeline on a laptop: whisper, the tagger,
the risk tracker, Vonage, OTP, and the `/demo` big screen in [`web/`](web/). It's the reference
implementation and the simulator.

## Built for operators

Snitch is designed so a **phone operator could offer it as a service**: an opt-in "scam guard" for
older customers, or for their families to switch on.

- **The relay moves into the operator's network.** No Vonage number, no forwarding: the operator
  already carries the call and can stream the caller's leg to the customer's phone and whisper the
  warning into the customer's leg.
- **The intelligence stays on the customer's device,** so the operator never processes call content
  in the cloud. That's a strong privacy story, and it scales with zero inference cost.
- **The OTP check uses the operator's own SMS,** and the "trusted relatives" list is a setting in the
  customer's account.
- **It complements network-level spam blocking:** that catches known bad numbers; Snitch catches
  what's being *said*, which spoofed and fresh numbers can't hide.
- **For landlines or very old phones,** the same model runs on a small box at home or at the
  operator's edge (a 639 MB model at 0.1 s per turn).

## Privacy and safety

- Call audio and transcripts live in memory only: never on disk, in a database, in logs or in
  Durable Object storage.
- No cloud AI in the live call path. Whisper and the tactic model run on the device.
- Snitch never hangs up by itself. The warning is spoken only to the protected person.
- Secrets live in `.env` (gitignored) or as Worker secrets, never in git.

---

## Repository

| path | what |
|---|---|
| [`model/`](model/) | Distil Labs training: prompt, seeds, data scripts, run log, serving (`serve.sh`) |
| [`stt/`](stt/) | whisper fine-tuning: corpus, phone-line simulator, Modal training, evals, run log |
| [`eval/`](eval/) | benchmark: turn and call evals, leak guard, latency, charts (`eval/out/`) |
| [`data/`](data/) | benchmark turns, call scripts, sealed `calls_v2`, STT training rows |
| [`server/`](server/) | Python server: Vonage bridge, STT, tagger client, risk, OTP, actions |
| [`web/`](web/) | Next.js `/demo` big screen and `/oma` screen |
| [`mobile/`](mobile/) | React Native app (iOS + Android) and the Cloudflare relay (`cloud-relay/`) |
| [`docs/`](docs/) | product spec and design / data rules |

## Run it

```bash
# Python 3.11
uv venv --python 3.11 .venv && uv pip install -r requirements.txt
.venv/bin/python -m pytest -q tests            # 170 tests

# serve the tagger (fine-tuned on :8001, untuned base on :8002)
bash model/serve.sh

# simulate a call end to end, no phone needed
ENABLE_SIM=1 .venv/bin/uvicorn server.main:app --port 8000
.venv/bin/python scripts/sim_call.py --scenario fake_police

# reproduce the benchmark
eval/run_all.sh
```

- **Phone app:** [`mobile/README.md`](mobile/README.md)
- **Relay:** [`mobile/cloud-relay/README.md`](mobile/cloud-relay/README.md) (`npx wrangler deploy`)
- **Secrets:** copy `.env.example` to `.env`.

## Built with

**Distil Labs** (model training) · **Vonage** Voice + Messages API (call bridge, warnings, OTP) ·
**ElevenLabs** (training voices) · **Modal** (H100 fine-tuning) · **Cloudflare** Workers + Durable
Objects (relay) · whisper / faster-whisper / whisper.cpp · llama.cpp · Qwen3 · LFM2.5 ·
React Native · FastAPI · Next.js

---

Made by **Amil Kourdoughli** · Big Berlin Hack, November 2026
