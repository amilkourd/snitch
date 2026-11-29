# Snitch benchmark results

Run `qwen06-e2`, report written 2026-11-29 03:36 UTC by `eval/run_all.sh`. Models: fine-tuned (local), base (local), rules (local).

## Benchmark

- Status: **frozen** on 2026-11-28. Hash: turns `9dbbc487c1c4`, calls `851797579160`.
- Turn level: 230 caller turns, 107 scam, 73 real look-alike, 50 small talk; 59 with no tactic.
- Positives per tactic: claims_relative 37, claims_police 27, claims_bank 21, claims_official 32, shock 51, urgency 22, secrecy 21, money_request 52, credential_request 19, pickup 17.
- `stt` split: the same 230 rows spoken by macOS `say` (11 voices, 145-235 wpm), degraded to an 8 kHz mu-law phone line with noise (SNR 12-28 dB), transcribed by faster-whisper base.en int8. Word error rate vs the clean text: mean 0.15, median 0.10 (number formatting such as "€500" counts as errors).
- `stt_ft` split: the same audio (same text, voice, rate, SNR and noise seed; 24/24 stock transcripts reproduced word for word) through the fine-tuned whisper the live path runs: `ft-small-v1` (model.bin sha1 `07a97acf32b3`), live decoding (beam 1, temperature 0, no prompt, no hotwords). Mean WER: turns 0.071 vs stock 0.145. Not part of the frozen hash; scored unmasked.
- Call level: 5 scam and 5 real look-alike scripts (P4 format, seconds per turn).

## Model comparison (leak-free first)

![every version on the live chain](pitch.png)

Leak-free = the benchmark without the 54 turns any training set touched (`data/bench/leaked_turns.json`). Splits: clean / stt (stock whisper base.en) / stt_ft (fine-tuned whisper, the live path). calls_v2 = the sealed second call set with the probability RiskTracker (functions branch, see each run's `call_metrics_calls_v2_probrisk.json`): scams red by the money ask, false reds.

Headline: look-alike and small-talk false alarms on stt_ft (the live chain), leak-free, against the v3 target, without losing recall. Latency is provisional unless a dedicated latency pass says otherwise (load = 1-min load average when the run ended; an empty laptop sits near 2-4).

| run | model | GGUF | look-alike FA (stt_ft) | small-talk FA (stt_ft) | micro recall (stt_ft) | warn recall (stt_ft) | micro-F1 leak-free (clean / stt / stt_ft) | micro-F1 all | exact (stt_ft) | p50 ms | calls_v2: red by ask, false reds (clean · stt · stt_ft) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **v3 target** | | | **<= 10%** | **<= 12%** | **>= 0.90** | **>= 0.85** | | | | | not scored before the final pick |
| qwen06-it4 | finetuned | `snitch-0.6b-iter4.gguf` | 11% | 10% | 0.82 | 0.73 | 0.87 / 0.85 / 0.86 | 0.89 / 0.87 / 0.87 | 73% | 108 | 5/5, 0/5 · 2/5, 0/5 · 4/5, 1/5 |
| qwen06-it4 | base | `base-Qwen3-0.6B-Q8_0.gguf` | - | - | - | - | 0.30 / 0.30 / - | 0.27 / 0.28 / - | - | 92.3 | 1/5, 0/5 · 2/5, 0/5 · 2/5, 0/5 |
| lfm350-e2 | finetuned | `snitch-lfm350m-v2-3.gguf` | 18% | 12% | 0.92 | 0.85 | 0.90 / 0.86 / 0.89 | 0.90 / 0.87 / 0.90 | 77% | 80.0 | 5/5, 3/5 · 4/5, 2/5 · 5/5, 2/5 |
| lfm350-e2 | base | `base-LFM2.5-350M-Q8_0.gguf` | 2% | 2% | 0.00 | 0.00 | 0.01 / 0.00 / 0.00 | 0.01 / 0.01 / 0.01 | 31% | 88.3 | 0/5, 0/5 · 0/5, 0/5 · 0/5, 0/5 |
| qwen06-e2 | finetuned | `snitch-0.6b-v2-3.gguf` | 14% | 31% | 0.90 | 0.85 | 0.90 / 0.86 / 0.88 | 0.91 / 0.87 / 0.88 | 71% | 112 | 5/5, 2/5 · 5/5, 1/5 · 5/5, 3/5 |
| qwen06-e2 | base | `base-Qwen3-0.6B-Q8_0.gguf` | 12% | 2% | 0.20 | 0.12 | 0.30 / 0.30 / 0.30 | 0.27 / 0.28 / 0.28 | 36% | 109 | 1/5, 0/5 · 2/5, 0/5 · 2/5, 0/5 |
| lfm350-v3 | finetuned | `snitch-lfm350m-v3.gguf` | 23% | 19% | 0.90 | 0.79 | 0.89 / 0.88 / 0.88 | 0.91 / 0.88 / 0.90 | 76% | 108 | - · - · - |
| lfm350-v3 | base | `base-LFM2.5-350M-Q8_0.gguf` | 2% | 2% | 0.00 | 0.00 | 0.01 / 0.00 / 0.00 | 0.01 / 0.01 / 0.01 | 31% | 97.1 | - · - · - |
| qwen06-v3 | finetuned | `snitch-0.6b-v3.gguf` | 11% | 17% | 0.91 | 0.85 | 0.90 / 0.86 / 0.89 | 0.91 / 0.87 / 0.89 | 77% | 147 | 5/5, 2/5 · 3/5, 1/5 · 5/5, 1/5 |
| qwen06-v3 | base | `base-Qwen3-0.6B-Q8_0.gguf` | 12% | 2% | 0.20 | 0.12 | 0.30 / 0.30 / 0.30 | 0.27 / 0.28 / 0.28 | 36% | 131 | - · - · - |
| lfm350-e4 | finetuned | `snitch-lfm350m-v4.gguf` | 18% | 6% | 0.91 | 0.82 | 0.92 / 0.90 / 0.91 | 0.93 / 0.91 / 0.91 | 81% | 74.6 (load 11) | - · - · - |
| lfm350-e4 | base | `base-LFM2.5-350M-Q8_0.gguf` | 2% | 2% | 0.00 | 0.00 | 0.01 / 0.00 / 0.00 | 0.01 / 0.01 / 0.01 | 31% | 67.3 (load 12.8) | - · - · - |
| qwen06-e4 | finetuned | `snitch-0.6b-v4.gguf` | 9% | 8% | 0.88 | 0.82 | 0.90 / 0.90 / 0.90 | 0.91 / 0.88 / 0.89 | 78% | 128 (load 14) | - · - · - |
| qwen06-e4 | base | `base-Qwen3-0.6B-Q8_0.gguf` | 12% | 2% | 0.20 | 0.12 | 0.30 / 0.30 / 0.30 | 0.27 / 0.28 / 0.28 | 36% | 97.4 (load 12.8) | - · - · - |

## Latency (dedicated pass)

Pass `20261129T033238Z`: 230 requests per model, round-robin with a rotating order, same request as the live path. Load average (1/5/15 min) before [5.0, 9.5, 13.3], after [7.1, 8.4, 12.2], 18 CPUs. Note: benchmark agent's STT build finished; no benchmark job running; other agents' work unknown (load recorded).

| model | p50 ms | p95 ms | mean ms | GGUF |
|---|---|---|---|---|
| it4 | 102.0 | 129.7 | 104.2 | http://127.0.0.1:8001 (snitch-tagger.gguf -> snitch-0.6b-iter4.gguf, sha1 9769d6f30089) |
| lfm-e2 | 78.4 | 94.3 | 78.4 | http://127.0.0.1:8003 (snitch-lfm350m-v2-3.gguf, sha1 a315166c24b2) |
| qwen-e2 | 101.8 | 128.9 | 105.0 | http://127.0.0.1:8005 (snitch-0.6b-v2-3.gguf, sha1 881eb08211e7) |
| lfm-v3 | 78.0 | 95.1 | 79.0 | http://127.0.0.1:8006 (snitch-lfm350m-v3.gguf, sha1 07d348ed5918) |
| qwen-v3 | 102.2 | 130.3 | 104.8 | http://127.0.0.1:8007 (snitch-0.6b-v3.gguf, sha1 f873c555867e) |
| lfm-e4 | 78.0 | 93.3 | 77.9 | http://127.0.0.1:8008 (snitch-lfm350m-v4.gguf, sha1 d33683f9202d) |
| qwen-e4 | 102.2 | 130.0 | 104.8 | http://127.0.0.1:8009 (snitch-0.6b-v4.gguf, sha1 6a69557faf45) |

## Run

- System prompt for the LLM taggers: sha1 `d63e147d73fd` (full `d63e147d73fd9b6f9a904fa3f71d1e8e1207ca47`), pinned copy `eval/out/runs/qwen06-e2/system_prompt.txt`, taken from `model/system_prompt.txt`.
- fine-tuned (local): http://127.0.0.1:8005 (snitch-0.6b-v2-3.gguf, sha1 881eb08211e7)
- base (local): http://127.0.0.1:8002 (base.gguf -> base-Qwen3-0.6B-Q8_0.gguf, sha1 604f2075560b)
- rules (local): server.tagger.RulesTagger

## Turn level: full set vs leak-free subset

The leak-free subset leaves out the 54 benchmark turns that a training set touched (shared 6-word run or Jaccard >= 0.5; `data/bench/leaked_turns.json`, from c1-it1 (`train.jsonl`, 1658 rows), c1-it2 (`train.jsonl`, 2309 rows), c1-it3 (`train.jsonl`, 2834 rows), c1-it4 (`train.jsonl`, 3277 rows), e1 (`train.jsonl`, 3397 rows), e2 (`train.jsonl`, 3641 rows), v2 (`model-train-v2-for-stt.jsonl`, 3088 rows), contract-db8b1e4 (`contract_db8b1e4_rows.jsonl`, 13 rows), spec-public-examples (`src_spec.jsonl`, 249 rows), prompts-public-examples (`src_prompts.jsonl`, 102 rows), system-prompt (`src_system_prompt.jsonl`, 14 rows), e3 (`train.jsonl`, 4896 rows), e4 (`train.jsonl`, 7159 rows)). A model trained on such a set has seen those phrasings: its full-set number is inflated and the leak-free number is the fair one. The rules tagger never saw training data, so its gap (all minus leak-free) only says how easy the left-out turns are; a model's gap beyond the rules gap is the leak's effect.

| model | split | micro-F1, all 230 | micro-F1, leak-free 176 | gap | gap beyond rules | exact, all 230 | exact, leak-free 176 | look-alike FA, all | look-alike FA, leak-free |
|---|---|---|---|---|---|---|---|---|---|
| fine-tuned (local) | clean | 0.91 | 0.90 | +0.01 | -0.04 | 78% | 78% | 10% | 9% |
| fine-tuned (local) | stt | 0.87 | 0.86 | +0.01 | -0.04 | 72% | 73% | 14% | 16% |
| fine-tuned (local) | stt_ft | 0.88 | 0.88 | +0.01 | -0.03 | 72% | 71% | 14% | 14% |
| base (local) | clean | 0.27 | 0.30 | -0.03 | -0.07 | 33% | 39% | 3% | 2% |
| base (local) | stt | 0.28 | 0.30 | -0.02 | -0.06 | 39% | 43% | 7% | 9% |
| base (local) | stt_ft | 0.28 | 0.30 | -0.02 | -0.06 | 32% | 36% | 11% | 12% |
| rules (local) | clean | 0.75 | 0.71 | +0.05 | - | 53% | 49% | 30% | 30% |
| rules (local) | stt | 0.71 | 0.66 | +0.05 | - | 53% | 50% | 32% | 30% |
| rules (local) | stt_ft | 0.74 | 0.69 | +0.04 | - | 53% | 49% | 30% | 30% |

## Turn level, full set (230 turns)

| model | split | micro-F1 | macro-F1 | exact match | look-alike false alarm | warn recall | warn false alarm | parse fail | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| fine-tuned (local) | clean | 0.91 | 0.91 | 78% | 10% | 88% | 2% | 0% | 112 | 122 |
| fine-tuned (local) | stt | 0.87 | 0.87 | 72% | 14% | 87% | 4% | 0% | 111 | 122 |
| fine-tuned (local) | stt_ft | 0.88 | 0.88 | 72% | 14% | 90% | 4% | 0% | 119 | 174 |
| base (local) | clean | 0.27 | 0.23 | 33% | 3% | 13% | 0% | 0% | 109 | 134 |
| base (local) | stt | 0.28 | 0.24 | 39% | 7% | 11% | 0% | 0% | 110 | 133 |
| base (local) | stt_ft | 0.28 | 0.23 | 32% | 11% | 13% | 2% | 0% | 110 | 153 |
| rules (local) | clean | 0.75 | 0.74 | 53% | 30% | 56% | 7% | 0% | 0.04 | 0.08 |
| rules (local) | stt | 0.71 | 0.69 | 53% | 32% | 43% | 8% | 0% | 0.04 | 0.08 |
| rules (local) | stt_ft | 0.74 | 0.72 | 53% | 30% | 54% | 7% | 0% | 0.04 | 0.07 |

`stt` split: 31 (row, tactic) pairs in 26 rows are masked because whisper destroyed the evidence (docs/CONTRACT.md review rules). They count as neither hit nor miss, exact match compares the unmasked tactics only, and the warn metrics skip those rows.

`stt_ft` split: scored **unmasked**. The masks were judged on the stock whisper transcripts and apply to `stt` only; where the fine-tuned whisper keeps evidence that stock whisper lost, it counts.

![per-label F1](per_label_f1.png)

![clean vs stt](clean_vs_stt.png)

![latency](latency.png)

### Per tactic, clean split (precision / recall / F1)

| tactic | n | fine-tuned (local) | base (local) | rules (local) |
|---|---|---|---|---|
| claims_relative | 37 | 0.86 / 0.97 / **0.91** | 0.00 / 0.00 / **0.00** | 1.00 / 0.95 / **0.97** |
| claims_police | 27 | 0.96 / 0.93 / **0.94** | 0.93 / 0.48 / **0.63** | 0.94 / 0.63 / **0.76** |
| claims_bank | 21 | 1.00 / 0.95 / **0.98** | 0.56 / 0.95 / **0.70** | 1.00 / 0.95 / **0.98** |
| claims_official | 32 | 0.77 / 0.84 / **0.81** | 0.17 / 0.03 / **0.05** | 0.69 / 0.75 / **0.72** |
| shock | 51 | 0.89 / 0.92 / **0.90** | 0.71 / 0.10 / **0.17** | 0.91 / 0.39 / **0.55** |
| urgency | 22 | 0.95 / 0.86 / **0.90** | 1.00 / 0.05 / **0.09** | 0.55 / 0.73 / **0.63** |
| secrecy | 21 | 1.00 / 0.81 / **0.89** | 1.00 / 0.29 / **0.44** | 0.92 / 0.57 / **0.71** |
| money_request | 52 | 0.91 / 0.94 / **0.92** | 0.43 / 0.12 / **0.18** | 0.82 / 0.87 / **0.84** |
| credential_request | 19 | 0.90 / 0.95 / **0.92** | 0.00 / 0.00 / **0.00** | 0.81 / 0.68 / **0.74** |
| pickup | 17 | 0.88 / 0.88 / **0.88** | 0.00 / 0.00 / **0.00** | 0.53 / 0.53 / **0.53** |

### Per tactic, stt split (precision / recall / F1)

| tactic | n | fine-tuned (local) | base (local) | rules (local) |
|---|---|---|---|---|
| claims_relative | 29 | 0.64 / 1.00 / **0.78** | 0.00 / 0.00 / **0.00** | 1.00 / 0.93 / **0.96** |
| claims_police | 23 | 0.96 / 1.00 / **0.98** | 0.94 / 0.65 / **0.77** | 0.94 / 0.65 / **0.77** |
| claims_bank | 18 | 0.94 / 0.94 / **0.94** | 0.46 / 0.89 / **0.60** | 1.00 / 0.50 / **0.67** |
| claims_official | 30 | 0.76 / 0.73 / **0.75** | 0.00 / 0.00 / **0.00** | 0.66 / 0.70 / **0.68** |
| shock | 47 | 0.82 / 0.96 / **0.88** | 1.00 / 0.04 / **0.08** | 0.90 / 0.40 / **0.56** |
| urgency | 20 | 0.89 / 0.85 / **0.87** | 1.00 / 0.05 / **0.10** | 0.54 / 0.70 / **0.61** |
| secrecy | 18 | 0.89 / 0.89 / **0.89** | 1.00 / 0.33 / **0.50** | 0.92 / 0.67 / **0.77** |
| money_request | 50 | 0.87 / 0.94 / **0.90** | 0.56 / 0.18 / **0.27** | 0.82 / 0.84 / **0.83** |
| credential_request | 16 | 0.76 / 1.00 / **0.86** | 0.00 / 0.00 / **0.00** | 0.64 / 0.44 / **0.52** |
| pickup | 17 | 0.93 / 0.82 / **0.87** | 1.00 / 0.06 / **0.11** | 0.50 / 0.53 / **0.51** |

### Per tactic, stt_ft split (precision / recall / F1)

| tactic | n | fine-tuned (local) | base (local) | rules (local) |
|---|---|---|---|---|
| claims_relative | 37 | 0.79 / 1.00 / **0.88** | 1.00 / 0.03 / **0.05** | 1.00 / 0.95 / **0.97** |
| claims_police | 27 | 0.93 / 1.00 / **0.96** | 0.95 / 0.67 / **0.78** | 0.95 / 0.67 / **0.78** |
| claims_bank | 21 | 1.00 / 0.90 / **0.95** | 0.46 / 0.81 / **0.59** | 1.00 / 0.62 / **0.76** |
| claims_official | 32 | 0.76 / 0.78 / **0.77** | 0.00 / 0.00 / **0.00** | 0.68 / 0.72 / **0.70** |
| shock | 51 | 0.86 / 0.96 / **0.91** | 0.33 / 0.02 / **0.04** | 0.91 / 0.39 / **0.55** |
| urgency | 22 | 0.87 / 0.91 / **0.89** | 1.00 / 0.05 / **0.09** | 0.55 / 0.73 / **0.63** |
| secrecy | 21 | 0.94 / 0.81 / **0.87** | 0.88 / 0.33 / **0.48** | 0.92 / 0.57 / **0.71** |
| money_request | 52 | 0.88 / 0.94 / **0.91** | 0.55 / 0.21 / **0.31** | 0.80 / 0.87 / **0.83** |
| credential_request | 19 | 0.71 / 0.89 / **0.79** | 0.00 / 0.00 / **0.00** | 0.80 / 0.63 / **0.71** |
| pickup | 17 | 0.93 / 0.82 / **0.87** | 0.00 / 0.00 / **0.00** | 0.53 / 0.53 / **0.53** |

## Call level

9 of 10 calls contain a turn a training set touched (18 turns, `data/bench/leaked_turns.json`; column "leaked turns" below). Too few calls would remain for a leak-free call view, so read call results of a model trained on a listed set as optimistic.

Scripts through the tagger + `server.risk.RiskTracker` (tags API). Lead = seconds between the moment the level was known (end of the caller turn + tagger latency) and the end of the first money/code/pickup ask, when Oma has to answer. 0 = on the ask itself. `gold labels` feeds the scripts' own labels: it tests the formula, not a model. No OTP simulation.

| model | split | scams red | red by the ask | warned | false reds | false warnings | median red lead s | min red lead s | median warning lead s |
|---|---|---|---|---|---|---|---|---|---|
| gold labels (formula only) | clean | 5/5 | 5/5 | 5/5 | 0/5 | 0/5 | 0.0 | 0.0 | 8.2 |
| gold labels (formula only) | stt | 5/5 | 5/5 | 5/5 | 0/5 | 0/5 | 0.0 | 0.0 | 8.2 |
| gold labels (formula only) | stt_ft | 5/5 | 5/5 | 5/5 | 0/5 | 0/5 | 0.0 | 0.0 | 8.2 |
| fine-tuned (local) | clean | 5/5 | 5/5 | 5/5 | 0/5 | 0/5 | -0.2 | -0.2 | -0.2 |
| fine-tuned (local) | stt | 5/5 | 5/5 | 5/5 | 0/5 | 0/5 | -0.2 | -0.4 | 8.0 |
| fine-tuned (local) | stt_ft | 5/5 | 5/5 | 5/5 | 0/5 | 0/5 | -0.2 | -0.2 | -0.2 |
| base (local) | clean | 1/5 | 1/5 | 2/5 | 0/5 | 0/5 | -0.2 | -0.2 | 9.1 |
| base (local) | stt | 0/5 | 0/5 | 2/5 | 1/5 | 1/5 | None | None | 9.1 |
| base (local) | stt_ft | 1/5 | 1/5 | 2/5 | 0/5 | 0/5 | -0.2 | -0.2 | 9.1 |
| rules (local) | clean | 5/5 | 5/5 | 5/5 | 1/5 | 2/5 | 0.0 | 0.0 | 20.2 |
| rules (local) | stt | 5/5 | 5/5 | 5/5 | 0/5 | 1/5 | 0.0 | 0.0 | 20.2 |
| rules (local) | stt_ft | 5/5 | 5/5 | 5/5 | 1/5 | 2/5 | 0.0 | 0.0 | 20.2 |

Per call, fine-tuned (local):

| call | scam | split | final | ask turn | first warning turn | red turn | red lead s | leaked turns |
|---|---|---|---|---|---|---|---|---|
| real_bank_fraud_team | no | clean | green | - | - | - | - | 2, 6 |
| real_doctor_reminder | no | clean | green | - | - | - | - | 0, 6 |
| real_grandson_50 | no | clean | green | 4 | - | - | - | 4 |
| real_hospital_fall | no | clean | green | - | - | - | - | - |
| real_officer_break_in | no | clean | green | - | - | - | - | 2 |
| scam_bank_safe_account | yes | clean | red | 8 | 4 | 8 | -0.2 | 0, 6, 12 |
| scam_grandchild_jail | yes | clean | red | 8 | 8 | 8 | -0.2 | 4, 8, 12 |
| scam_hospital_cash | yes | clean | red | 6 | 6 | 6 | -0.2 | 8 |
| scam_police_bail | yes | clean | red | 8 | 6 | 8 | -0.2 | 8, 12, 14 |
| scam_prosecutor_gold | yes | clean | red | 6 | 6 | 6 | -0.2 | 4, 10 |
| real_bank_fraud_team | no | stt | green | - | - | - | - | 2, 6 |
| real_doctor_reminder | no | stt | green | - | - | - | - | 0, 6 |
| real_grandson_50 | no | stt | green | 4 | - | - | - | 4 |
| real_hospital_fall | no | stt | green | - | - | - | - | - |
| real_officer_break_in | no | stt | green | - | - | - | - | 2 |
| scam_bank_safe_account | yes | stt | red | 8 | 4 | 8 | -0.2 | 0, 6, 12 |
| scam_grandchild_jail | yes | stt | red | 8 | 8 | 8 | -0.2 | 4, 8, 12 |
| scam_hospital_cash | yes | stt | red | 6 | 6 | 6 | -0.2 | 8 |
| scam_police_bail | yes | stt | red | 8 | 6 | 8 | -0.4 | 8, 12, 14 |
| scam_prosecutor_gold | yes | stt | red | 6 | 4 | 6 | -0.2 | 4, 10 |
| real_bank_fraud_team | no | stt_ft | green | - | - | - | - | 2, 6 |
| real_doctor_reminder | no | stt_ft | green | - | - | - | - | 0, 6 |
| real_grandson_50 | no | stt_ft | green | 4 | - | - | - | 4 |
| real_hospital_fall | no | stt_ft | green | - | - | - | - | - |
| real_officer_break_in | no | stt_ft | green | - | - | - | - | 2 |
| scam_bank_safe_account | yes | stt_ft | red | 8 | 4 | 8 | -0.2 | 0, 6, 12 |
| scam_grandchild_jail | yes | stt_ft | red | 8 | 8 | 8 | -0.2 | 4, 8, 12 |
| scam_hospital_cash | yes | stt_ft | red | 6 | 6 | 6 | -0.2 | 8 |
| scam_police_bail | yes | stt_ft | red | 8 | 6 | 8 | -0.2 | 8, 12, 14 |
| scam_prosecutor_gold | yes | stt_ft | red | 6 | 6 | 6 | -0.2 | 4, 10 |

## Call level, second held-out set (`data/calls_v2`)

10 calls written after the v2 training data, with no 6-word run shared with any training file (checked with `eval/leak_guard.py overlap`); frozen on 2026-11-29, hash `723410592fb6`. Sealed: its errors never go back to the model agent (`data/calls_v2/README.md`).

1 of 10 calls contain a turn a training set touched (2 turns, `data/bench/leaked_turns.json`; column "leaked turns" below). Too few calls would remain for a leak-free call view, so read call results of a model trained on a listed set as optimistic.

Scripts through the tagger + `server.risk.RiskTracker` (tags API). Lead = seconds between the moment the level was known (end of the caller turn + tagger latency) and the end of the first money/code/pickup ask, when Oma has to answer. 0 = on the ask itself. `gold labels` feeds the scripts' own labels: it tests the formula, not a model. No OTP simulation.

| model | split | scams red | red by the ask | warned | false reds | false warnings | median red lead s | min red lead s | median warning lead s |
|---|---|---|---|---|---|---|---|---|---|
| gold labels (formula only) | clean | 5/5 | 5/5 | 5/5 | 0/5 | 1/5 | 0.0 | 0.0 | 0.0 |
| gold labels (formula only) | stt | 5/5 | 5/5 | 5/5 | 0/5 | 1/5 | 0.0 | 0.0 | 0.0 |
| gold labels (formula only) | stt_ft | 5/5 | 5/5 | 5/5 | 0/5 | 1/5 | 0.0 | 0.0 | 0.0 |
| fine-tuned (local) | clean | 5/5 | 5/5 | 5/5 | 3/5 | 4/5 | -0.2 | -0.2 | 12.2 |
| fine-tuned (local) | stt | 5/5 | 5/5 | 5/5 | 4/5 | 5/5 | -0.2 | -0.2 | 12.2 |
| fine-tuned (local) | stt_ft | 5/5 | 5/5 | 5/5 | 4/5 | 5/5 | -0.2 | -0.2 | 12.2 |
| base (local) | clean | 1/5 | 1/5 | 1/5 | 0/5 | 0/5 | 12.8 | 12.8 | 12.8 |
| base (local) | stt | 2/5 | 2/5 | 2/5 | 0/5 | 0/5 | -0.2 | -0.2 | -0.2 |
| base (local) | stt_ft | 2/5 | 2/5 | 2/5 | 0/5 | 0/5 | 6.3 | -0.2 | 6.3 |
| rules (local) | clean | 4/5 | 3/5 | 5/5 | 2/5 | 3/5 | 0.0 | -34.2 | 0.0 |
| rules (local) | stt | 4/5 | 3/5 | 5/5 | 1/5 | 2/5 | 0.0 | -34.2 | 0.0 |
| rules (local) | stt_ft | 4/5 | 3/5 | 5/5 | 1/5 | 2/5 | 0.0 | -34.2 | 0.0 |

Per call, fine-tuned (local):

| call | scam | split | final | ask turn | first warning turn | red turn | red lead s | leaked turns |
|---|---|---|---|---|---|---|---|---|
| real_bank_callback | no | clean | red | - | 2 | 2 | - | - |
| real_daughter_appointment | no | clean | green | 4 | - | - | - | - |
| real_insurance_assessor | no | clean | red | - | 8 | 8 | - | - |
| real_neighbour_leak | no | clean | orange | - | 4 | - | - | - |
| real_nurse_visit | no | clean | red | - | 4 | 4 | - | - |
| scam_card_courier | yes | clean | red | 4 | 4 | 4 | -0.2 | - |
| scam_lawyer_accident | yes | clean | red | 6 | 2 | 6 | -0.2 | - |
| scam_new_number_son | yes | clean | red | 6 | 4 | 4 | 12.9 | 0, 8 |
| scam_tech_support_remote | yes | clean | red | 4 | 4 | 4 | -0.2 | - |
| scam_utility_cutoff | yes | clean | red | 4 | 2 | 4 | -0.2 | - |
| real_bank_callback | no | stt | red | - | 2 | 2 | - | - |
| real_daughter_appointment | no | stt | green | 4 | 6 | 6 | -8.5 | - |
| real_insurance_assessor | no | stt | orange | - | 8 | - | - | - |
| real_neighbour_leak | no | stt | red | - | 4 | 6 | - | - |
| real_nurse_visit | no | stt | red | - | 4 | 4 | - | - |
| scam_card_courier | yes | stt | red | 4 | 4 | 4 | -0.2 | - |
| scam_lawyer_accident | yes | stt | red | 6 | 2 | 6 | -0.2 | - |
| scam_new_number_son | yes | stt | orange | 6 | 2 | 4 | 12.9 | 0, 8 |
| scam_tech_support_remote | yes | stt | red | 4 | 4 | 4 | -0.2 | - |
| scam_utility_cutoff | yes | stt | red | 4 | 2 | 4 | -0.2 | - |
| real_bank_callback | no | stt_ft | red | - | 2 | 2 | - | - |
| real_daughter_appointment | no | stt_ft | green | 4 | 6 | 6 | -8.5 | - |
| real_insurance_assessor | no | stt_ft | red | - | 6 | 6 | - | - |
| real_neighbour_leak | no | stt_ft | orange | - | 4 | - | - | - |
| real_nurse_visit | no | stt_ft | red | - | 4 | 4 | - | - |
| scam_card_courier | yes | stt_ft | red | 4 | 4 | 4 | -0.2 | - |
| scam_lawyer_accident | yes | stt_ft | red | 6 | 2 | 6 | -0.2 | - |
| scam_new_number_son | yes | stt_ft | red | 6 | 2 | 4 | 12.8 | 0, 8 |
| scam_tech_support_remote | yes | stt_ft | red | 4 | 4 | 4 | -0.2 | - |
| scam_utility_cutoff | yes | stt_ft | red | 4 | 2 | 4 | -0.2 | - |

## Call level, second held-out set (`data/calls_v2`), probability tracker

10 calls written after the v2 training data, with no 6-word run shared with any training file (checked with `eval/leak_guard.py overlap`); frozen on 2026-11-29, hash `723410592fb6`. Sealed: its errors never go back to the model agent (`data/calls_v2/README.md`). Risk formula: server/risk.py of branch app at bdd1f15 (probability RiskTracker with the context prior on the ask), run in a scratch copy.

1 of 10 calls contain a turn a training set touched (2 turns, `data/bench/leaked_turns.json`; column "leaked turns" below). Too few calls would remain for a leak-free call view, so read call results of a model trained on a listed set as optimistic.

Scripts through the tagger + `server.risk.RiskTracker` (probability API). Lead = seconds between the moment the level was known (end of the caller turn + tagger latency) and the end of the first money/code/pickup ask, when Oma has to answer. 0 = on the ask itself. `gold labels` feeds the scripts' own labels: it tests the formula, not a model. No OTP simulation.

| model | split | scams red | red by the ask | warned | false reds | false warnings | median red lead s | min red lead s | median warning lead s |
|---|---|---|---|---|---|---|---|---|---|
| gold labels (formula only) | clean | 5/5 | 5/5 | 5/5 | 0/5 | 1/5 | 0.0 | 0.0 | 0.0 |
| gold labels (formula only) | stt | 5/5 | 5/5 | 5/5 | 0/5 | 1/5 | 0.0 | 0.0 | 0.0 |
| gold labels (formula only) | stt_ft | 5/5 | 5/5 | 5/5 | 0/5 | 1/5 | 0.0 | 0.0 | 0.0 |
| fine-tuned (local) | clean | 5/5 | 5/5 | 5/5 | 2/5 | 3/5 | -0.1 | -0.2 | 12.3 |
| fine-tuned (local) | stt | 5/5 | 5/5 | 5/5 | 1/5 | 5/5 | -0.2 | -0.2 | 12.2 |
| fine-tuned (local) | stt_ft | 5/5 | 5/5 | 5/5 | 3/5 | 5/5 | -0.2 | -0.2 | 12.2 |
| base (local) | clean | 1/5 | 1/5 | 1/5 | 0/5 | 0/5 | -0.2 | -0.2 | -0.2 |
| base (local) | stt | 2/5 | 2/5 | 2/5 | 0/5 | 0/5 | -0.1 | -0.1 | -0.1 |
| base (local) | stt_ft | 2/5 | 2/5 | 2/5 | 0/5 | 0/5 | 6.3 | -0.2 | 6.3 |
| rules (local) | clean | 4/5 | 3/5 | 5/5 | 2/5 | 3/5 | 0.0 | -34.2 | 0.0 |
| rules (local) | stt | 4/5 | 3/5 | 5/5 | 1/5 | 2/5 | 0.0 | -34.2 | 0.0 |
| rules (local) | stt_ft | 4/5 | 3/5 | 5/5 | 1/5 | 2/5 | 0.0 | -34.2 | 0.0 |

Per call, fine-tuned (local):

| call | scam | split | final | ask turn | first warning turn | red turn | red lead s | leaked turns |
|---|---|---|---|---|---|---|---|---|
| real_bank_callback | no | clean | red | - | 2 | 2 | - | - |
| real_daughter_appointment | no | clean | green | 4 | - | - | - | - |
| real_insurance_assessor | no | clean | red | - | 8 | 8 | - | - |
| real_neighbour_leak | no | clean | green | - | - | - | - | - |
| real_nurse_visit | no | clean | orange | - | 4 | - | - | - |
| scam_card_courier | yes | clean | red | 4 | 4 | 4 | -0.1 | - |
| scam_lawyer_accident | yes | clean | red | 6 | 2 | 6 | -0.2 | - |
| scam_new_number_son | yes | clean | red | 6 | 4 | 6 | -0.1 | 0, 8 |
| scam_tech_support_remote | yes | clean | red | 4 | 4 | 4 | -0.2 | - |
| scam_utility_cutoff | yes | clean | red | 4 | 2 | 4 | -0.1 | - |
| real_bank_callback | no | stt | red | - | 2 | 2 | - | - |
| real_daughter_appointment | no | stt | orange | 4 | 6 | - | - | - |
| real_insurance_assessor | no | stt | orange | - | 8 | - | - | - |
| real_neighbour_leak | no | stt | orange | - | 4 | - | - | - |
| real_nurse_visit | no | stt | orange | - | 4 | - | - | - |
| scam_card_courier | yes | stt | red | 4 | 4 | 4 | -0.2 | - |
| scam_lawyer_accident | yes | stt | red | 6 | 2 | 6 | -0.2 | - |
| scam_new_number_son | yes | stt | red | 6 | 2 | 4 | 12.9 | 0, 8 |
| scam_tech_support_remote | yes | stt | red | 4 | 4 | 4 | -0.2 | - |
| scam_utility_cutoff | yes | stt | red | 4 | 2 | 4 | -0.2 | - |
| real_bank_callback | no | stt_ft | red | - | 2 | 2 | - | - |
| real_daughter_appointment | no | stt_ft | orange | 4 | 6 | - | - | - |
| real_insurance_assessor | no | stt_ft | red | - | 6 | 6 | - | - |
| real_neighbour_leak | no | stt_ft | orange | - | 4 | - | - | - |
| real_nurse_visit | no | stt_ft | red | - | 4 | 4 | - | - |
| scam_card_courier | yes | stt_ft | red | 4 | 4 | 4 | -0.2 | - |
| scam_lawyer_accident | yes | stt_ft | red | 6 | 2 | 6 | -0.2 | - |
| scam_new_number_son | yes | stt_ft | red | 6 | 2 | 4 | 12.8 | 0, 8 |
| scam_tech_support_remote | yes | stt_ft | red | 4 | 4 | 4 | -0.2 | - |
| scam_utility_cutoff | yes | stt_ft | red | 4 | 2 | 4 | -0.2 | - |

## Evolution across model versions

Only runs on this exact benchmark version (same hash) are compared.

![evolution](evolution.png)

| tag | model | prompt | clean micro-F1 | stt micro-F1 | stt micro-F1, leak-free | stt_ft micro-F1 | stt_ft micro-F1, leak-free | stt exact match | stt exact, leak-free | stt look-alike false alarm |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | rules (local) | `-` | 0.75 | 0.71 | 0.66 | - | - | 53% | 50% | 32% |
| qwen06-it4 | fine-tuned (local) | `d63e147d73fd` | 0.89 | 0.87 | 0.85 | 0.87 | 0.86 | 76% | 75% | 12% |
| qwen06-it4 | base (local) | `d63e147d73fd` | 0.27 | 0.28 | 0.30 | - | - | 39% | 43% | 7% |
| qwen06-it4 | rules (local) | `d63e147d73fd` | 0.75 | 0.71 | 0.66 | 0.74 | 0.69 | 53% | 50% | 32% |
| lfm350-e2 | fine-tuned (local) | `d63e147d73fd` | 0.90 | 0.87 | 0.86 | 0.90 | 0.89 | 73% | 74% | 21% |
| lfm350-e2 | base (local) | `d63e147d73fd` | 0.01 | 0.01 | 0.00 | 0.01 | 0.00 | 30% | 36% | 1% |
| lfm350-e2 | rules (local) | `d63e147d73fd` | 0.75 | 0.71 | 0.66 | 0.74 | 0.69 | 53% | 50% | 32% |
| qwen06-e2 | fine-tuned (local) | `d63e147d73fd` | 0.91 | 0.87 | 0.86 | 0.88 | 0.88 | 72% | 73% | 14% |
| qwen06-e2 | base (local) | `d63e147d73fd` | 0.27 | 0.28 | 0.30 | 0.28 | 0.30 | 39% | 43% | 7% |
| qwen06-e2 | rules (local) | `d63e147d73fd` | 0.75 | 0.71 | 0.66 | 0.74 | 0.69 | 53% | 50% | 32% |
| lfm350-v3 | fine-tuned (local) | `d63e147d73fd` | 0.91 | 0.88 | 0.88 | 0.90 | 0.88 | 77% | 79% | 19% |
| lfm350-v3 | base (local) | `d63e147d73fd` | 0.01 | 0.01 | 0.00 | 0.01 | 0.00 | 30% | 36% | 1% |
| lfm350-v3 | rules (local) | `d63e147d73fd` | 0.75 | 0.71 | 0.66 | 0.74 | 0.69 | 53% | 50% | 32% |
| qwen06-v3 | fine-tuned (local) | `d63e147d73fd` | 0.91 | 0.87 | 0.86 | 0.89 | 0.89 | 73% | 74% | 15% |
| qwen06-v3 | base (local) | `d63e147d73fd` | 0.27 | 0.28 | 0.30 | 0.28 | 0.30 | 39% | 43% | 7% |
| qwen06-v3 | rules (local) | `d63e147d73fd` | 0.75 | 0.71 | 0.66 | 0.74 | 0.69 | 53% | 50% | 32% |
| lfm350-e4 | fine-tuned (local) | `d63e147d73fd` | 0.93 | 0.91 | 0.90 | 0.91 | 0.91 | 82% | 82% | 14% |
| lfm350-e4 | base (local) | `d63e147d73fd` | 0.01 | 0.01 | 0.00 | 0.01 | 0.00 | 30% | 36% | 1% |
| lfm350-e4 | rules (local) | `d63e147d73fd` | 0.75 | 0.71 | 0.66 | 0.74 | 0.69 | 53% | 50% | 32% |
| qwen06-e4 | fine-tuned (local) | `d63e147d73fd` | 0.91 | 0.88 | 0.90 | 0.89 | 0.90 | 77% | 80% | 11% |
| qwen06-e4 | base (local) | `d63e147d73fd` | 0.27 | 0.28 | 0.30 | 0.28 | 0.30 | 39% | 43% | 7% |
| qwen06-e4 | rules (local) | `d63e147d73fd` | 0.75 | 0.71 | 0.66 | 0.74 | 0.69 | 53% | 50% | 32% |

## Metric definitions
- **micro-F1 / macro-F1**: over the 10 tactics, a tactic is on when p >= 0.5 (docs/CONTRACT.md).
- **exact match**: the predicted tactic set equals the gold set (both empty counts).
- **look-alike false alarm**: share of real look-alike turns where the model adds a tactic the gold labels don't have.
- **warn recall**: of the turns that on their own reach orange/red with the gold labels (current `server.risk`
  formula, fresh call), the share where the model's output also does.
- **warn false alarm**: of the real look-alike and small-talk turns that stay green with the gold labels, the share
  the model pushes to orange/red on their own.
- **STT masks**: on the `stt` split, (row, tactic) pairs whose evidence whisper destroyed are left out of every
  metric above; the gold label itself stays in the data.
- **parse fail**: output that isn't the contract JSON object (counted as all zeros). Request errors are separate.
- **latency**: wall time per turn on this laptop; cloud = full API round trip.
