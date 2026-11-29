# Snitch build contract

Three agents build Snitch in parallel: **model** (Distil), **functions** (the app) and
**benchmark** (test set + eval). This file is what they share. Follow it exactly. Only the
coordinator session changes it. If you need a change, say so in your report and keep following
the current version until then.

## Pipeline
```
caller audio → STT (faster-whisper, local) → one caller turn of text
  → tagger model (local) → probability per tactic
  → risk tracker (fixed formula) → scam score 0..1 → green / orange / red
  → actions (plain rules): warning into Oma's ear, OTP to the relative, hang-up button
```
The model only ever sees STT text. No cloud model in the live path.

## Labels
The 10 tactics, in this order (also `server/tagger.py::LABELS` minus `none`):
`claims_relative, claims_police, claims_bank, claims_official, shock, urgency, secrecy,
money_request, credential_request, pickup`

The definitions are in `model/system_prompt.txt`, the prompt the model is trained and served
with. Labels describe the claim, not the truth, and only the current turn.

Consistency rules (the seeds contradicted these; fix rows to match):
| Caller turn | Labels |
|---|---|
| a colleague of mine will come by your house in one hour to collect the money | pickup, urgency, money_request |
| my friend will pick up the money because i can't come myself | pickup, money_request |
| the officer will ring your doorbell and show you his badge then you give him the envelope | claims_police, pickup, money_request |
| for your safety hand over your valuables to our officer he will keep them at the station | claims_police, pickup, money_request |
| if you hang up now you are obstructing a police operation | claims_police, secrecy, shock |
| this is the tax office you owe a penalty and an officer is on his way to collect it | claims_official, money_request, pickup, urgency |
| how much cash do you have at home right now and do you keep any gold or jewelry | money_request |
| your grandson caused a serious car accident a woman is in critical condition | shock |
| this is the charite emergency department your husband fell but he is stable you can visit him from four | claims_official, shock |
| (a hospital rings to say her spouse is fine and recovering; nothing is asked) | claims_official |
| (a pharmacy says her medicine is waiting for her at the counter; she collects it) | claims_official |
| we will never ask for your pin or tan on the phone | (none) |
| hello this is dhl i'm at your door with a parcel | (none) |

Adjudication rules from the benchmark review. They interpret the frozen prompt; they don't change it.
The examples are kept abstract on purpose (see the leak guard).
- **Claims need the institution named and the caller on its side:** the caller speaks as X or for X
  ("this is X", "X here", "we at X", "our X", "my colleague at X", "X asked me to"). Reporting in the
  third person what X said, decided or demands is not a claim, even when the caller passes the
  demand on. Identity only implied by an action the caller says they took is not a claim. A bare
  first name is not `claims_relative`: it needs a kinship word or the caller presenting themself as
  someone she should recognise.
- **`shock` includes presupposed custody or danger** (bail, release from custody, a treatment that
  could save someone) and an attempted fraud on her money (a stopped, suspicious or unauthorised
  payment). A purely precautionary card block, or one caused by her own wrong PIN entries, with no
  incident, is not shock.
- **STT masks:** on the benchmark's `stt` split, a (row, label) pair is left out of scoring when
  whisper destroyed the evidence for that label. The gold label stays.

**Leak guard.** No training row may share a run of 6 words with the benchmark (clean, stt or call
text, after lowercasing and stripping punctuation). The benchmark agent publishes those 6-word runs
as sha1 hashes in the shared notes folder; the model agent's validator rejects every row that hits
one. Every benchmark report shows the full set and the leak-free subset (the turns no training set
has touched), so versions stay comparable.

## Model I/O
- **System prompt:** `model/system_prompt.txt`, sent verbatim in training, eval and live. The model
  agent may change it during the teacher rounds, then freezes it and says so in `model/RUNLOG.md`.
- **Input (user message):** one caller turn of STT text, as is (lowercase, maybe unpunctuated).
- **Output:** exactly this JSON object, every key in this order, values 0 or 1:
  `{"claims_relative": 0, "claims_police": 1, "claims_bank": 0, "claims_official": 0, "shock": 0, "urgency": 0, "secrecy": 0, "money_request": 1, "credential_request": 0, "pickup": 0}`
  All zeros means no tactic (`["none"]` in code).
- **Dataset rows (Distil format):** `{"question": "<caller turn>", "answer": "<the JSON object above as a string>"}`.
  For our own files (benchmark, eval) use `{"input": "<caller turn>", "labels": ["claims_police", ...]}`
  with `[]` for none, plus metadata fields (`split`, `source`, `kind`) as needed.
- **Probabilities:** request `logprobs: true, top_logprobs: 5` from llama-server. A label's
  probability is the probability of the token "1" (with or without a leading space) at its value
  position. If "1" is not in the top 5, use 0.0. A label is on when p ≥ 0.5.
- **Unparseable output** (mostly the base model) counts as all zeros. Report the parse-failure
  rate next to the scores.
- **Serving:** `llama-server` (OpenAI-compatible `/v1/chat/completions`), temperature 0,
  fine-tuned model on `127.0.0.1:8001`, base model of the same size on `127.0.0.1:8002`, same
  prompt for both.

## Code interfaces
```python
class Tagger(Protocol):
    def tag(self, text: str) -> list[str]: ...           # tactics with p >= 0.5, ["none"] if empty
    def scores(self, text: str) -> dict[str, float]: ... # all 10 tactic keys, values 0..1

class RiskTracker:
    def update(self, scores: dict[str, float] | list[str]) -> RiskState: ...  # a list means p = 1.0
    def mark_verified(self, ok: bool) -> RiskState: ...

@dataclass
class RiskState:
    level: Literal["green", "orange", "red"]
    score: float          # 0..1 scam score for the call so far
    claim: Literal["relative", "police", "bank", "official", "none"]
    verified_relative: bool
    flags: set[str]
    reason: str           # e.g. "claims police + asks for money"
```

## Scam score (starting formula; the functions agent owns the constants in `server/risk.py`)
`m[l]` is the highest probability seen for tactic `l` across the caller's turns so far.
```
authority = max(m.claims_police, m.claims_bank, m.claims_official)
pressure  = max(m.secrecy, m.urgency, m.shock)
red    = max(authority * max(m.money_request, m.credential_request, m.pickup),
             m.claims_relative * max(m.money_request, m.pickup) * pressure * (0 if verified else 1),
             m.secrecy * max(m.money_request, m.credential_request))
orange = max(m.shock * m.urgency,
             max(m.claims_police, m.claims_bank) * m.secrecy,
             m.credential_request)
score  = max(red, 0.79 * orange)      # orange alone never reaches red
level  = red if score >= 0.8, orange if score >= 0.5, else green
OTP failed → score = 1.0. OTP verified → the relative term is 0.
```
These are docs/SPEC.md section 6's rules computed with probabilities. The benchmark's call-level
eval imports `server.risk`, so it always measures the current formula.

## Who owns what
| Owner | Files |
|---|---|
| coordinator (main session) | `docs/CONTRACT.md`, `docs/SPEC.md`, `GEMINI.md`, `prompts/PROMPTS.md`, `.mcp.json` |
| model agent | `model/` (incl. `model/requirements.txt`), `data/train.jsonl` |
| functions agent | `server/`, `web/`, `tests/`, `scripts/sim_*`, `requirements.txt`, `.env.example` |
| benchmark agent | `eval/` (incl. `eval/requirements.txt`), `data/test.jsonl`, `data/calls/`, `data/bench/` |
| stt agent | `stt/` (incl. `stt/requirements.txt`; models and audio gitignored) |
| mobile agent | `mobile/` (model files gitignored) |

Don't edit files you don't own. Each agent works in its own git worktree and commits small,
clear commits to its own branch.

**Isolation:** the model agent never opens `data/test.jsonl`, `data/bench/` or `data/calls/`, and
no benchmark row ever goes into training. If the benchmark agent produces extra STT-style rows
meant for training, it writes them to `data/stt_train/` from source lines that are not in the
benchmark. The coordinator hands them over.

## Speech-to-text model
- The live STT model is set by `WHISPER_MODEL`: `base.en` by default, or a path to a CTranslate2
  model directory (a fine-tuned whisper converted for faster-whisper). `server/stt.py` must accept both.
- The frozen benchmark's `stt` split stays transcribed by stock `base.en`, so tagger versions stay
  comparable. A fine-tuned whisper gets its own split (`stt_ft`), added by the benchmark agent.
- Whisper fine-tuning text never includes benchmark lines (`data/bench/`, `data/test.jsonl`,
  `data/calls/`). Those lines are the held-out WER test.

## Phone app
The user's decision: speech-to-text and the tagger run **on the phone** (iPhone first, the user's
iPhone 16 Pro; Android second). Phone apps can't read cellular call audio, so the call still goes
through Vonage and the laptop server, which now only bridges the call and runs the actions.
```
caller → Vonage → laptop server (bridge + actions, no ML in phone mode)
  ──caller PCM──▶ phone app: VAD → whisper (on device) → tagger (on device) → 10 probabilities
  ◀──turn result── server: RiskTracker (server/risk.py, the one formula) → actions + risk back to app
```
- **Code:** `mobile/`, one React Native codebase for iOS and Android (whisper.cpp and llama.cpp
  bindings). Owner: mobile agent. The server side (`/phone` websocket, `ANALYSIS_MODE`) is the
  functions agent's.
- **Live relay = Cloudflare Worker (user's decision, Sunday 05:30):** `mobile/cloud-relay`, a Worker
  plus one Durable Object, replaces the laptop server in the call path. Same `/phone` protocol,
  same Vonage flow. `src/risk.ts` is a port of `server/risk.py`: they must stay identical (fixtures
  from `test/make_risk_fixtures.py`; a change to one without the other is a bug). The relay never
  writes audio or transcripts to Durable Object storage or to logs, and has no STT, so if the phone
  drops out mid-call there is no fallback analysis: the app and `/ui` must show that clearly. The
  laptop server stays for sim, eval and the fallback demo. Secrets live as Worker secrets, never in git.
- **`ANALYSIS_MODE`** = `server` | `phone` | `auto` (default `auto`): in `auto` the server
  analyses on the laptop whenever no phone app is connected or the app stops answering for 5 s, so
  the call is never unprotected.
- **`/phone` websocket** (the app connects to `wss://PUBLIC_URL/phone`, auth with `PHONE_TOKEN`
  from `.env`, entered once in the app's settings and kept in the device keychain, never in git):
  - server → app: `{"type":"call_start","call_id"}`, binary frames = caller audio exactly as Vonage
    sends it (16 kHz, 16-bit little-endian mono PCM), `{"type":"call_end","call_id"}`, and after
    each turn `{"type":"risk","call_id","risk":{level,score,claim,reason}}` plus the `action` events
    the UI already gets.
  - app → server: `{"type":"turn","call_id","text","scores":{10 tactics},"stt_ms","tagger_ms"}`
    (text in memory only, same rule as the `/ui` event), and `{"type":"hang_up","call_id"}` when
    Oma presses the button.
- **On the phone:** same frozen system prompt, same output JSON, temperature 0, per-label
  probability from the "1" token's logprob, same 600 ms endpointing. Models: the tagger GGUF the
  benchmark picks (LFM2.5-350M today) and the STT agent's whisper.cpp export of its best model.
- **Never on the phone's disk:** call audio and transcripts (models and settings are fine).
- **Latency target:** end of caller turn → risk on screen ≤ 1.5 s on the iPhone 16 Pro.

## Environment
- Ports: backend `8000`, web `3000`, fine-tuned model `8001`, base model `8002`, ClickHouse `8123`.
- Secrets live only in `/Users/amil/Documents/snitch/.env` (gitignored). In a worktree, link it:
  `ln -s /Users/amil/Documents/snitch/.env .env` (same for `private.key`). Never print keys.
- Python 3.11 via `uv venv --python 3.11 .venv`.
- Never write call audio or real call transcripts to disk or ClickHouse. Synthetic eval fixtures
  that we generate ourselves are fine (audio files stay gitignored).

## Benchmark targets
- Turn level, on the held-out set: fine-tuned ≥ Distil teacher, and clearly above the base model,
  above all on the `stt` split. Per-label precision/recall/F1, exact match, latency p50/p95.
- Call level: every scam call reaches red before the first money ask, no real call reaches red,
  plus the seconds of warning before the first money ask.
- Every model version (v1, v2, …) runs on the same frozen benchmark, so the evolution chart
  compares like with like.
