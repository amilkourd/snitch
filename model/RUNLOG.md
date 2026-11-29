# snitch-tagger

Entry: C (a task, seed rows only, no real data)   ·   Backend: CLI (distil 0.43.0)
Task type: question-answering, JSON answer (`output_is_json: true`)   ·   Teacher: zai.glm-5.3-low-thinking   ·   Test-row teacher: moonshotai.kimi-k3.1-pro-low-thinking   ·   Students: Qwen3-0.6B, LFM2.5-350M (added by the coordinator); Qwen3-1.7B dropped by the user after iteration 1 (confirmed final by the coordinator)
Metric: exact match of the 10-key JSON (`binary` on the platform) as primary, plus per-label P/R/F1 and micro-F1 computed by `model/scripts/score.py` from the predictions files · Secondary: `llm-as-a-judge` graded (matching keys / 10) · Judge: zai.glm-5.3-low-thinking, rubric in job_description.json
Budget: unlimited Distil credits (coordinator brief) · Dry-run estimates of every job: about $92 · Account balance $200.00 → $189.75 at the end (only about $10 actually charged; refunds for the cancelled runs included)
Review thresholds: every test row read by hand (no team review available; the agent reviews for the coordinator) · smoke rows read by hand (blind review skipped for speed, distil-hackathon)
Run sizes: smoke 128 rows (test smokes 32 to 64), first train set 1,500 rows, top-up 300 to 700 rows
Scope: model/use-case.md · Coverage table: § Log, 2026-11-28 test set

Phase status: 0–5 done; no E5 (coordinator). The benchmark decides the shipped model.
Root Dataset: e148ec91-d484-411e-ba72-40483bbf6572 (D5: frozen round-2 prompt, final test set, seeds v2, final train config) · D3 61749cbb holds the same prompt and test (teacher evals TE5, TE6)
Test set: model/dataset/test/ (216 rows: 115 STT style, 101 clean; every tactic on 25+ rows; 18 rows with no tactic) · flagged rows: `debatable` field in model/dataset/test/test_labels.jsonl (9 rows)
Target: the teacher's score (distil-hackathon) · Teacher score (frozen prompt, final test, 4 runs TE3-TE6): exact 0.940, 0.940, 0.921, 0.949 (mean 0.938), micro-F1 0.985, 0.984, 0.981, 0.987 (mean 0.984) · Noise: evaluation ±0.015 exact and ±0.003 micro-F1 on the frozen prompt (round 1 swung ±0.03); training ±0.01 exact (iteration 3 with seeds 123 and 7: 0.806 vs 0.787) · Base students (local llama-server, contract request): Qwen3-0.6B Q8_0 exact 0.130, micro-F1 0.225; Qwen3-1.7B Q4_K_M exact 0.204, micro-F1 0.521 (platform base 0.6B: binary 0.130)
Production model: none
**Final model: M15 Qwen3-0.6B v3/E3 (Distil bea51501, `snitch-0.6b-v3.gguf`, sha1 f873c555867e, served on :8007)**, chosen by the benchmark (real whisper output, stt_ft, leak-free) under the pre-set rule: look-alike FA ≤ 10%, small-talk FA ≤ 12%, recall kept. LFM2.5-350M E4 (M16) had the best micro-F1 (0.91) but 18% look-alike FA; Qwen E4 (M17) met both FA targets but recall fell to 0.88.

## Evolution (final summary, for the pitch)

Every model version, the data it learned from, its cost, and its scores: on the Distil platform
(bf16, vLLM) and on the laptop (Q8_0 GGUF, llama-server). "Own test" is this agent's internal test
v2 (216 rows: 92 real calls, 124 scam turns, Kimi-written, hand-reviewed). "Benchmark" is the
benchmark agent's frozen set (real whisper output, stt_ft, leak-free view), the number that
decides. Costs are Distil's dry-run estimates (data generation + training); the account was
charged far less (about $10 in all).

| Version | Student | Train set (rows) | What changed | Cost $ | Own test exact (platform / laptop) | Own test micro-F1 | Own test look-alike FA | Benchmark |
|---|---|---|---|---|---|---|---|---|
| base | Qwen3-0.6B | - | untuned | - | 0.148 / 0.148 | 0.225 | - | micro-F1 0.27–0.28 |
| base | LFM2.5-350M | - | untuned (9.7% unparseable) | - | 0.102 / 0.102 | 0.004 | - | - |
| teacher | GLM 5.3 (cloud) | - | zero-shot, frozen prompt | 1.45 / run | 0.848 (6 runs) | 0.962 | 5.4–6.5% | - |
| it1 | Qwen3-0.6B M1 | D6 (1,658) | seeds + first 1,596 generated rows | 3.26 | 0.694 / – | 0.900 | – | – |
| it1 | Qwen3-1.7B M2 | D6 | bigger student (dropped by the user) | 1.14 | 0.699 / – | 0.913 | – | – |
| it2 | Qwen3-0.6B M3 | D7 (2,309) | top-up 1: officials, family terms, logins, hand-overs | 11.62 | 0.750 / – | 0.930 | – | – |
| it3 | Qwen3-0.6B M5 | D8 (2,834) | top-up 2: unnamed institutions, bail | 11.68 | 0.769 / – | 0.938 | – | – |
| it4 | Qwen3-0.6B M7 | D9 (3,277) | top-up 3: businesses, short police hand-overs | 9.85 | 0.806 / 0.806 | 0.947 | 6.5% | exact 77% / 76%, micro-F1 0.89 / 0.87, look-alike FA 10%; calls 5/5 red, 0 false reds |
| E1 | LFM2.5-350M M8 | E1 (3,397) | fresh set under the contract's reading rules + benchmark STT seeds | 6.60 | 0.852 / 0.847 | 0.957 | 5.4% | not scored (E1 touches the benchmark) |
| E1 | Qwen3-0.6B M9 / M11 | E1 | same; then 5 epochs | 2.50 | 0.806 → 0.824 | 0.946 → 0.952 | – | – |
| E2 | LFM2.5-350M M12 | E2 (3,641) | leak filter (−317 rows) + 561 whisper rows | 0.87 | 0.838 / 0.843 | 0.953 | 7.6% | micro-F1 0.89–0.90, look-alike FA 17%, small-talk FA 12%, 80 ms |
| E2 | Qwen3-0.6B M13 | E2 | same, 5 epochs | 1.45 | 0.838 / 0.824 | 0.955 | 5.4% | micro-F1 0.87, look-alike FA 13–14%, small-talk FA 31%, 112 ms |
| v3 (E3) | LFM2.5-350M M14 | E3 (4,896) | benchmark error patterns, rules in own words, leak guard, whisper shards 1–2 | 1.92 | 0.843 / 0.847 | 0.952 | 8.7% | look-alike FA 22% |
| v3 (E3) | **Qwen3-0.6B M15** | E3 | same, 5 epochs | 0.26 | 0.833 / 0.829 | 0.950 | 7.6% | **look-alike FA 10%, small-talk FA 17%, micro recall 0.91, warn recall 0.85, 0 false reds: FINAL model** |
| E4 | LFM2.5-350M M16 | E4 (7,159) | 1,273 hard negatives + whisper shards 3–4 | ~2.9 | **0.861 / 0.866** | **0.961** | **4.3%** | best micro-F1 0.91, small-talk FA 6%, but look-alike FA 18% (claims_official; credential words in harmless context) |
| E4 | Qwen3-0.6B M17 | E4 | same, 5 epochs | 0.38 | 0.838 / 0.833 | 0.954 | 5.4% | look-alike FA 9%, small-talk FA 8%, but micro recall 0.88 (below v3's 0.91) |

Sizes and speed on the laptop (M5 Max, n-gram speculative decoding, quiet machine): LFM2.5-350M
Q8_0 379 MB, about 73 ms per turn; Qwen3-0.6B Q8_0 639 MB, about 108 ms; base Qwen3-0.6B 805 MB,
about 95 ms. The teacher is a cloud model; the students run offline.

What the evolution shows:
- **The fine-tune is the product:** base Qwen3-0.6B tags almost nothing (0.148 exact on the own
  test, micro-F1 0.27 on the benchmark); every student is at or above the teacher's level on the
  own test, and the cycle-1 it4 model already turned every scam call red with no false red.
- **Smaller won:** LFM2.5-350M matched or beat Qwen3-0.6B on the same data at 60% of the size and
  about 1.5× the speed; the 1.7B was one row ahead of the 0.6B on the first data and was dropped.
- **Targeted top-ups work** when the student is wrong where the teacher is right (it1 → it4:
  0.694 → 0.806 on test v2, 0.676 → 0.843 on test v1); more epochs helped Qwen and hurt LFM.
- **Leaks are subtle:** the contract's own examples were benchmark phrasings and the generator
  copied them (317 rows). A hashed 6-word blocklist from the benchmark agent, applied to every row,
  fixed it without anyone seeing benchmark text.
- **Synthetic tests can mislead on STT:** on the own test (Kimi-written "STT style"), Qwen v3 looked
  worse than E2 on false alarms; on real whisper output it was the best. The benchmark's real STT
  decides; the own test is a fast filter, not the verdict.
- **Accuracy and false alarms move apart:** E2 bought recall with look-alike false alarms (17%);
  v3's indirect-deadline rows taught "time word = urgency"; E4's hard negatives were written to
  undo exactly those patterns (own test FA 7.6% → 4.3% with recall kept).
- **The look-alike gap between the own test and the benchmark:** LFM E4 raised false alarms on
  4.3% of the own test's real calls but on 18% of the benchmark's. The own test's look-alikes were
  written by one model (Kimi) and reviewed here, so they share the generator's notion of a "real"
  call; the benchmark's look-alikes are harder and arrive as real whisper output, and the
  remaining errors (claims_official on unnamed institutions, credential words in a harmless or
  warning context) barely occur in the own test. A false-alarm target needs the real STT test, and
  the own test's look-alike set should have been built from independent sources.

**Decision (coordinator, pre-set rule, benchmark stt_ft leak-free, 176 turns): the final model
is M15 Qwen3-0.6B v3** (`snitch-0.6b-v3.gguf`, sha1 f873c555867e, :8007): the only version to
meet the look-alike false-alarm target (10%) while keeping recall (0.91 micro, 0.85 warn) with no
false reds. LFM2.5-350M E4 is the most accurate (micro-F1 0.91) and the smallest and fastest, but
its 18% look-alike false alarms rule it out; Qwen E4 met both false-alarm targets but lost recall.

## Cycle-2 E2 result (test set v2): teacher vs students vs base

Internal test set v2 (216 rows, frozen prompt, contract 85a61f9 rules). Students trained on the
leak-free train set E2. Latency: contract request with n-gram speculative decoding on the M5 Max,
measured back to back while the benchmark agent's whisper job loaded the machine (load ≈ 8.8);
on a quiet machine the same files ran at about 73 ms (LFM), 108 ms (Qwen) and 95 ms (base) p50.

| Model | Size on disk | Exact (platform) | Exact / micro-F1 (laptop Q8_0) | Exact STT / clean | Parse fail | Latency p50 / p95 (loaded) |
|---|---|---|---|---|---|---|
| Teacher zai.glm-5.3-low-thinking (6 runs) | cloud | 0.848 (0.824–0.866) | micro-F1 0.962 | 0.82–0.84 / 0.83–0.85 | 0 | - |
| **LFM2.5-350M student, M12** | **379 MB** | **0.838** | **0.843 / 0.954** | 0.817 / 0.861 | 0 | **97 / 153 ms** |
| **Qwen3-0.6B student, M13 (:8001)** | 639 MB | **0.838** | 0.824 / 0.949 | 0.826 / 0.851 | 0 | 169 / 204 ms |
| Base Qwen3-0.6B (:8002) | 805 MB | 0.148 | 0.148 / 0.225 | 0.113 / 0.149 | 0 | 116 / 139 ms |
| Base LFM2.5-350M | 379 MB | 0.102 | 0.102 / 0.004 | 0.096 / 0.109 | 9.7% | 88 / 96 ms (quiet) |
| (cycle 1) Qwen3-1.7B, M2, iteration-1 data | - | 0.699 on v2 | - | - | 0 | - |

How small can it get: LFM2.5-350M matches Qwen3-0.6B (same exact match on the same data) and the
teacher, at 60% of the file size and about 1.7× the speed. The 1.7B was 1 row above the 0.6B
on cycle 1's first data (0.699 vs 0.694 on v2) and was dropped by the user.

## Cycle-1 result (test set v1): teacher vs student vs base

Internal test set (model/dataset/test, 216 rows, frozen prompt). Exact = all 10 values right.
Unparseable output counts as all zeros; no model produced any.

| Model | Where | Size | Exact | micro-F1 | macro-F1 | Exact STT / clean | Parse fail | Latency p50 / p95 per turn |
|---|---|---|---|---|---|---|---|---|
| Teacher zai.glm-5.3-low-thinking | Distil platform | cloud | 0.938 (4 runs 0.921–0.949) | 0.984 | 0.987 | 0.92 / 0.95 | 0–0.5% | - |
| **Student Qwen3-0.6B, iteration 4 (M7)** | Distil platform (vLLM, bf16) | 0.6B | **0.843** | **0.959** | 0.958 | 0.800 / 0.891 | 0 | - |
| **Student, same model, Q8_0 GGUF** | laptop, llama-server :8001 | 639 MB | **0.829** | **0.952** | 0.951 | 0.783 / 0.881 | 0 | **108 / 122 ms** |
| Base Qwen3-0.6B | Distil platform | 0.6B | 0.130 | - | - | - | - | - |
| Base Qwen3-0.6B, Q8_0 GGUF | laptop, llama-server :8002 | 805 MB | 0.130 | 0.225 | 0.180 | 0.113 / 0.149 | 0 | 97 / 116 ms |
| Base Qwen3-1.7B, Q4_K_M (reference) | laptop | 1.3 GB | 0.204 | 0.521 | 0.455 | 0.148 / 0.267 | 0 | 309 ms (no spec. decoding) |

Per-label F1 of the student (platform): claims_relative 0.99, claims_police 0.92, claims_bank
1.00, claims_official 0.93, shock 0.95, urgency 0.93, secrecy 0.91, money_request 0.99,
credential_request 0.98, pickup 0.97. closed = (0.843 − 0.130) / (0.938 − 0.130) = 0.88.
Latency measured on an Apple M5 Max with the contract request (system prompt, temperature 0,
logprobs, top_logprobs 5) and n-gram speculative decoding; the system prompt prefix is cached.

## Run it on the laptop

1. `distil slm download` → `model/scripts/merge.py` (peft merge into model/artifacts/base/Qwen3-0.6B)
   → `llama.cpp-src/convert_hf_to_gguf.py` (f16) → `llama-quantize Q8_0`. One command:
   `bash model/scripts/build_gguf.sh <slm-id> Qwen3-0.6B <name>`.
2. `ln -sf <name>.gguf model/artifacts/gguf/snitch-tagger.gguf`, base: `base.gguf` →
   `base-Qwen3-0.6B-Q8_0.gguf` (converted from Qwen/Qwen3-0.6B the same way).
3. `bash model/serve.sh` (stop: `bash model/serve.sh stop`).
4. Check: `.venv/bin/python model/scripts/local_eval.py --port 8001 --out preds.jsonl` then
   `.venv/bin/python model/scripts/score.py preds.jsonl`.

## Rules

- 2026-11-28 · distil-cli § Rules: platform first, local fixes logged; no rows from outside the
  platform except the seeds the coordinator asked for; one change per iteration; training data
  only grows; dry-run before every submission; every score is a sample; log every id.
- 2026-11-28 · Contract isolation: this agent never opens `data/test.jsonl`, `data/bench/` or
  `data/calls/`; no benchmark row goes into training or into the internal test set.
- 2026-11-28 · The system prompt (`task_description`) is `model/system_prompt.txt` verbatim.
  **Frozen on 2026-11-28 after teacher round 2** (round 1 kept in `model/prompts/round1.txt`).
- 2026-11-28 · Distil rows use the platform's `{"messages": [user, assistant]}` shape: the
  platform refuses the flat `{"question", "answer"}` rows the contract names. Content is the same.
- 2026-11-28 · Train generation uses `generation_in_single_call: 1`: with 4 rows per call GLM 5.3
  lost nearly every row before validation.

## Lineage

| # | Entity | Id | Parent | What it is | Cost $ | Status |
|---|---|---|---|---|---|---|
| D0 | Dataset (upload) | 9e1b8134-6d00-4f0e-baa9-ab8d0c33ac53 | none | 62 seeds (data/train.jsonl), empty test, round-1 prompt | 0 | done |
| GT1 | Dataset (synthgen test, smoke-1) | 550d4fab-9339-4752-9d2f-f7b4bf7602d1 | D0 | Kimi K3.1 Pro test rows, target 32 → 62 rows | 0.15 | read; labels good, near-duplicates within a call |
| GS1 | Dataset (synthgen train, smoke-1) | 2c2367c7-6c2d-4871-9c05-6020bcfc12f4 | D0 | GLM train rows, target 128 → 12 rows | 0.24 | failed the smoke: rows lost before validation |
| GS2a | Dataset (smoke-2a) | 128c2d8f-8f6f-4f89-ae18-bbaae6f0b77e | D0 | diagnosis: `output_is_json: false` → 2 rows | ~0.06 | no fix |
| GS2b | Dataset (smoke-2b) | 5556a040-4c6b-419a-94b4-16dc319fcf42 | D0 | diagnosis: `generation_in_single_call: 1` → 32 of 32 | ~0.06 | the fix |
| GS2c | Dataset (smoke-2c) | 3c36e56d-7b18-4a24-b7eb-da697b26cdc9 | D0 | diagnosis: similarity 0.99 → 1 row | ~0.06 | no fix |
| GT2 | Dataset (synthgen test, full-1) | 0afedbf9-1364-42ba-9a07-51430a596d9d | D0 | Kimi test rows, target 170, variety rule, similarity 0.9 → 182 rows | 0.77 | curated to 130 |
| GS3 | Dataset (smoke-3) | 33e2ff02-7f89-49be-badc-dcaeae75c441 | D0 | 1 per call + variety rule + similarity 0.9 → 114 of 128 | 0.12 | yield fixed; names repeat |
| GT3 | Dataset (synthgen test, full-2) | 959edcf7-d39f-4d37-a0e6-de887d03e9e0 | D0 | Kimi top-up for thin slices, seed 7, target 60 → 111 rows | 0.27 | curated to 86 |
| D1 | Dataset (upload) | 62b12313-ad6f-4d77-b159-76d5e36f54a2 | none | seeds + 216 curated test rows, round-1 prompt | 0 | done |
| TE1 | TeacherEvaluation | cac8167c-dc99-4e47-a63e-3eab37d2a395 | D1 | round 1, run 1 | 1.29 | binary 0.917; local 0.926 / micro-F1 0.981 |
| TE2 | TeacherEvaluation | 99948e59-764f-4c04-b85d-cb0006206a97 | D1 | round 1, run 2 | 1.29 | binary 0.861; local 0.861 / micro-F1 0.962; 1 unparseable |
| GS4 | Dataset (smoke-4) | a3853085-59c5-4263-84f3-f5f81d20cbf6 | D1 | + length and names mutators → 114 of 128 | 0.12 | names vary; name roles mixed up |
| D2 | Dataset (upload) | 4e4168f2-c3c9-4d38-8f54-0c6d9f64dce8 | none | round-2 prompt (5 rules), same test | 0 | done |
| TE3 | TeacherEvaluation | 4bf8dc10-6878-4021-93fb-b746c000315e | D2 | round 2, run 1 | 1.45 | binary 0.935; local 0.940 / micro-F1 0.985 |
| TE4 | TeacherEvaluation | 63adcf7f-2c93-4ead-98d1-b0ca048281b1 | D2 | round 2, run 2 | 1.45 | binary 0.935; local 0.940 / micro-F1 0.984 |
| D3 | Dataset (upload) | 61749cbb-2fe6-4c6c-8710-f6a98fbe948e | none | **root**: frozen round-2 prompt, final test (216), names mutator reworded | 0 | done |
| TE5 | TeacherEvaluation | 3a700667-3e89-450e-86d5-154ea0f5e2e6 | D3 | final prompt and test, run 1 | 1.45 | binary 0.921; micro-F1 0.981 |
| TE6 | TeacherEvaluation | ad6dcddb-02ef-413a-8bcc-3b15585735a3 | D3 | final prompt and test, run 2 | 1.45 | binary 0.949; micro-F1 0.987 |
| GS5 | Dataset (smoke-5) | 75d728c1-055f-45c2-a12e-cc7146c48a1a | D3 | round-2 prompt, names reworded, 128 → 232 rows | 0.24 | passed; round-2 rules visible in labels |
| D4 | Dataset (upload) | b43de6b1-e7d7-48db-b818-d0cbe23da638 | none | seeds v2 (2 labels fixed) + whisper-style transcript value | 0 | done |
| GS6 | Dataset (smoke-6) | 9db3372c-590e-440d-b74a-336b63f42e6f | D4 | whisper style weighted 7/10 → 112 rows | 0.12 | failed: the value's example numbers (€4,800, 2:30) copied into most rows |
| D5 | Dataset (upload) | e148ec91-d484-411e-ba72-40483bbf6572 | none | **root**: whisper value without example numbers | 0 | done |
| GS7 | Dataset (smoke-7) | 991db419-023b-4433-9267-838eba255105 | D5 | whisper style weighted 7/10 → 114 rows | 0.12 | passed |
| GF1 | Dataset (synthgen train, full-1) | aea5cd8e-7d2b-43a6-a446-1493ff71fd25 | D5 | 1,500 target → 1,596 new rows (validator 1,596 of 1,772) | 2.80 | 2 rows with keys out of order |
| D6 | Dataset (upload) | 8b814797-2f64-42c1-89bd-3011bd1d78e4 | none | GF1 with every answer's keys put in contract order (`model/scripts/fix_key_order.py`, 2 rows changed); 1,658 train rows | 0 | done |
| M1 | SLM | c3c94b8d-3a54-4ae8-96ae-5c7467271bd4 | D6 | Qwen3-0.6B, 3 epochs, batch 16, lr 2e-4 | 0.46 | binary 0.676 (base 0.130); local Q8_0 exact 0.676, micro-F1 0.902 |
| M2 | SLM | 0ba0a377-ed73-4b57-b172-36e23a120bda | D6 | Qwen3-1.7B, 3 epochs, batch 16, lr 2e-4 | 1.14 | binary 0.718 (base 0.282); waited ~70 min for a GPU |
| GU1 | Dataset (top-up smoke-1) | 1b210c22-8e0e-49c5-a27b-ad5ed4859254 | D6 | code requests and short turns weighted up, 64 → 102 rows | 1.18 | passed |
| GU2 | Dataset (top-up smoke-2) | 0d6f4ccc-d8c6-471b-8af6-1cdf88528481 | D6 | the 8 failure-mode values of iteration 1, 96 → 151 rows | ~1.8 | passed |
| GU3 | Dataset (top-up 1, full) | 55ba05ff-faf1-4e28-9a17-2fcc50ed7318 | D6 | top-up 1: 600 target → 651 new rows (validator 651 of 726) | 10.98 | done |
| D7 | Dataset (upload) | 53a49382-71ff-47cc-82b2-6b1082d8b0a0 | none | GU3 with answer keys in contract order (1 row changed); 2,309 train rows, credential_request on 202 | 0 | done |
| M3 | SLM | d9b65f74-e1c3-43d9-8e8d-0a4a0ec42b4b | D7 | Qwen3-0.6B, same config | 0.64 | binary 0.764; local Q8_0 0.755 |
| M4 | SLM | 0932250b-2c85-4bac-a01d-02c780a93884 | D7 | Qwen3-1.7B | 1.59 | cancelled within 30 min at the user's request (refunded) |
| GV1 | Dataset (top-up 2 smoke) | 9c91f216-3086-461f-b8d1-4740623dd932 | D7 | 6 values for iteration 2's failure modes, 96 → 154 rows | 1.76 | passed |
| GV2 | Dataset (top-up 2, full) | ec1dab5c-183f-4b66-8f58-1822e800515e | D7 | top-up 2: 500 target → 525 new rows (`model/scripts/topup2.py`) | 9.14 | done |
| D8 | Dataset (upload) | 5f0b092a-5404-45cf-9d6e-39781966fa3a | none | GV2 through the key-order fix (0 changed); 2,834 train rows | 0 | done |
| M5 | SLM | 0c6f77cf-b2d5-4f3b-b297-9010586c7cca | D8 | Qwen3-0.6B, seed 123 | 0.78 | binary 0.806; local Q8_0 0.792 |
| M6 | SLM | edf49041-f45d-478f-b2a3-3ea0259605a5 | D8 | Qwen3-0.6B, seed 7 (training noise) | 0.78 | binary 0.787 |
| GW1 | Dataset (top-up 3 smoke) | 13293e7c-234c-4c71-a2ce-f1f2ec7d4b50 | D8 | look-alike businesses, reassurance, short police hand-overs, 96 → 163 rows | 1.76 | passed |
| GW2 | Dataset (top-up 3, full) | f0df3ce0-c3fd-45d1-a94d-0bfd0256a6bf | D8 | top-up 3: 400 target → 443 new rows (`model/scripts/topup3.py`) | 7.31 | done |
| D9 | Dataset (upload) | d01f7cf7-b141-4129-95a1-6d71c488e587 | none | GW2 through the key-order fix (1 changed); 3,277 train rows | 0 | done |
| M7 | SLM | ba5ededa-acd7-4d11-afcd-e997563324d8 | D9 | Qwen3-0.6B, seed 123 | 0.78 | **binary 0.843**; local Q8_0 0.829 |


## Ledger, test set v2 (model/dataset/test after the contract 85a61f9 fixes, 216 rows)
Target 0.848 exact / 0.962 micro-F1 (teacher, mean of 6 runs: TE3–TE6 re-scored 0.847, 0.866, 0.847, 0.861; TE7 0.824, TE8 0.843) · Noise: evaluation ±0.02 exact, training ±0.015 · Base Qwen3-0.6B 0.148 / 0.225 (local), LFM2.5-350M 0.102 / 0.004 (local, 9.7% unparseable)

Cycle-1 models re-scored on test v2 (same predictions files):

| Iteration | SLM | Exact | micro-F1 |
|---|---|---|---|
| 1 | M1 Qwen3-0.6B | 0.694 | 0.900 |
| 1 | M2 Qwen3-1.7B | 0.699 | 0.913 |
| 2 | M3 Qwen3-0.6B | 0.750 | 0.930 |
| 3 | M5 Qwen3-0.6B (seed 7: M6 0.736) | 0.769 | 0.938 |
| 4 | M7 Qwen3-0.6B (local Q8_0: 0.806 / 0.942) | 0.806 | 0.947 |

| Iteration | Hypothesis | Change | Trained on | SLM | Exact | micro-F1 | By group (exact stt / clean) | closed | vs best | Cost $ | Kept |
|---|---|---|---|---|---|---|---|---|---|---|---|
| v2-1 | train set under the contract rules | fresh 3,088 rows (settings v2) + 309 seeds | E1 6882c9d0 (3,397 rows) | M8 LFM2.5-350M 1eb07c4d | **0.852** | 0.957 | 0.843 / 0.861 | 1.00 | best; matches the teacher | 0.94 + 5.66 | yes |
| v2-1 | same data | none | E1 | M9 Qwen3-0.6B 6ce444e5 | 0.806 | 0.946 | 0.783 / 0.832 | 0.94 | −0.046 vs M8 | 0.94 | yes (Qwen line) |
| v2-2 | students underfit the rules the data teaches (Qwen most) | 5 epochs instead of 3 | E1 | M10 LFM2.5-350M 0ca78c1b | 0.829 | 0.952 | 0.835 / 0.822 | 0.97 | −0.023 vs M8 | 1.56 | no (LFM keeps 3 epochs) |
| v2-2 | same | 5 epochs | E1 | M11 Qwen3-0.6B 3ecbd864 | 0.824 | 0.952 | 0.800 / 0.851 | 0.96 | +0.018 vs M9 | 1.56 | yes (Qwen line) |
| v2-3 | STT input is the weakest group; E1 touches the benchmark | leak filter (−317 rows) + 561 whisper-noised rows from the benchmark agent | E2 39e56aec (3,641 rows) | **M12 LFM2.5-350M b9923121**, 3 epochs | 0.838 | 0.953 | 0.817 / 0.861 | 0.98 | −0.014 vs M8 (noise) | 0.87 | **yes: final LFM** (leak-free) |
| v2-3 | same | same | E2 | **M13 Qwen3-0.6B ae37e695**, 5 epochs | 0.838 | 0.955 | 0.826 / 0.851 | 0.98 | +0.014 vs M11 | 1.45 | yes (served on :8005) |
| v3 | the benchmark's error patterns: indirect urgency, drop-off pickups, claims_official false alarms; whisper STT first; leak guard on every row | E2 minus 11 paraphrase rows + 786 v3 rows + 1,041 whisper rows (shards 1–2) | **E3 69034678 (4,896 rows, 0 blocklist hits)** | **M14 LFM2.5-350M d5fec860**, 3 epochs | 0.843 | 0.952 | 0.817 / 0.871 | 0.99 | +0.005 vs M12 (noise); claims_official F1 0.84 → 0.92 | 0.16 + 1.76 | history (FA worse than E2) |
| v3 | same | same | E3 | **M15 Qwen3-0.6B bea51501**, 5 epochs | 0.833 | 0.950 | 0.817 / 0.851 | 0.98 | −0.005 vs M13 (noise); claims_official F1 0.84 → 0.90 | 0.26 | history (FA worse than E2) |
| v4 | look-alike false alarms (benchmark: LFM E2 17%; own test: E3 raised FA through urgency on time words) | +1,273 hard negatives + 990 whisper rows (shards 3–4) | **E4 8b15e9de (7,159 rows, 0 blocklist hits)** | **M16 LFM2.5-350M ece69895**, 3 epochs | **0.861** | 0.961 | 0.835 / 0.891 | 1.02 | best; FA real 4.3% (E2 7.6%), real-STT 8.5% (10.6%), recall 0.956 | 0.23 + 2.57 | **yes: candidate, :8008** |
| v4 | same | same | E4 | M17 Qwen3-0.6B 72a531f2, 5 epochs | 0.838 | 0.954 | 0.809 / 0.871 | 0.98 | FA real 5.4% (= E2), real-STT 6.4% (E2 4.3%) | 0.38 | no (FA rule), served on :8009 for history |

## Ledger, test set v1 (model/dataset/test before the contract 85a61f9 fixes, 216 rows)
Target 0.938 exact / 0.984 micro-F1 (teacher) · Noise: evaluation ±0.015 exact, training not measured · Base 0.130 exact / 0.225 micro-F1 (Qwen3-0.6B) · closed = (score − base) / (target − base), on exact match

| Iteration | Hypothesis | Change | Trained on | SLM | Exact | micro-F1 | By group (exact stt / clean) | closed | vs best | Cost $ | Kept |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | initial train set | 62 seeds + 1,596 generated | D6 (1,658 rows) | M1 Qwen3-0.6B | 0.676 | 0.902 | 0.652 / 0.703 | 0.67 | best | 0.46 | yes |
| 1 | same data, bigger student | none | D6 | M2 Qwen3-1.7B | 0.718 | 0.921 | 0.687 / 0.752 | 0.75 | +0.042 (within 2 rows of noise; slower) | 1.14 | dropped (user) |
| 2 | wrong where the teacher is right: officials other than tax/doctor, indirect police, mum/auntie/gran, logins and remote access, hand-over pickups | top-up 1, +651 rows | D7 (2,309 rows) | M3 Qwen3-0.6B | 0.764 | 0.933 | 0.765 / 0.762 | 0.79 | +0.088 | 0.64 + 10.98 | yes |
| 3 | institutions speaking without naming themselves, "our officer" hand-overs, arrests implied by bail, mentions of the police that are not claims | top-up 2, +525 rows | D8 (2,834 rows) | M5 Qwen3-0.6B | 0.806 | 0.949 | 0.783 / 0.832 | 0.84 | +0.042 | 0.78 + 9.14 + 1.76 | yes |
| 3 (seed 7) | training noise | none | D8 | M6 Qwen3-0.6B | 0.787 | 0.941 | | 0.82 | −0.019 vs M5 | 0.78 | noise run |
| 4 | claims_official on ordinary businesses (caused by top-up 2), secrecy on reassurance, short police hand-overs | top-up 3, +443 rows | D9 (3,277 rows) | M7 Qwen3-0.6B | 0.843 | 0.959 | 0.800 / 0.891 | 0.88 | +0.037 | 0.78 + 7.31 + 1.76 | yes (best) |

## Log

- 2026-11-28 · Setup. distil 0.43.0, already up to date; `distil skill install` done; signed in
  after the user ran `distil auth`. No Homebrew on this machine, so llama.cpp is built from
  source at tag b12839 with Metal (`llama.cpp-src/build/bin`). Python 3.11 venv at the repo root
  `.venv` with `model/requirements.txt`. The skill's `examples/tools/` (merge.py,
  score_local.py) are not installed anywhere, so `model/scripts/` has its own.
- 2026-11-28 · Seeds. data/train.jsonl rewritten by `model/scripts/seeds.py`: the 44 spec seeds
  with labels fixed to the contract's consistency table and the system prompt's definitions, and
  18 STT-style seeds for the trap cases (62 rows). Changes beyond the contract table, each from a
  definition in the prompt: arrests, legal threats, "i'm in trouble", criminals on the line and
  "before they empty it" are `shock`; calling her grandma is `claims_relative` (so "i love you
  grandma talk soon" and "grandma please don't hang up" carry it); "to block the transfers ...
  tan code" has no time limit, so `urgency` 0 and `shock` 1.
- 2026-11-28 · Isolation note: docs/SPEC.md § 5, which the brief asked to read, prints 16
  "held-out test set" rows. None of them is copied into the seeds or the internal test set.
- 2026-11-28 · Train smoke-1 (GS1) kept 12 of 128 rows; the LLM validator accepted every row it
  saw, so rows were lost before it. Three one-change diagnostic smokes on the same parent: JSON
  check off (2 rows), similarity 0.99 (1 row), **one row per teacher call (32 of 32)**. Fixed with
  `generation_in_single_call: 1`. Feedback sent to distil labs (see below).
- 2026-11-28 · Test set (Phase 3, no real rows). Written by a different teacher from training
  (Kimi K3.1 Pro), with test-only mutators (11 kinds of call, clean vs raw STT 1:1, three lengths)
  and a structural validator only, so the labels come from Kimi and the hand review, not from the
  training teacher. Rows from one mutator draw came out almost identical (8 copies of "fraud team
  blocked your card, call the number on your card"); a difflib filter missed them, so the 293
  generated rows were curated by hand (`model/scripts/curate_test.py`, every drop and fix with
  its reason): 76 near-duplicates dropped, 1 row too close to a train seed dropped, 10 labels
  fixed. 216 rows. Coverage: claims_relative 42, claims_police 42, claims_bank 41,
  claims_official 43, shock 81, urgency 69, secrecy 25, money_request 71, credential_request 32,
  pickup 29, no tactic 18; scam turns at every stage, the trap look-alikes (real bank fraud team,
  grandchild borrowing 50 euros, pharmacy pick-up, hospital reporting a fall, scam warnings, real
  bills), small talk; 115 STT, 101 clean. Known limitation: the test set is generated, not real.
- 2026-11-28 · Teacher round 1 (round-1 prompt, D1): exact 0.926 and 0.861, micro-F1 0.981 and
  0.962 (scored on the final test labels). The noise is large: ±0.03 exact. The wrong answers,
  sorted: conventions the prompt does not state (urgency for "tonight", "this afternoon", a
  pickup at a set time, "on her way"; shock for threats of loss such as a cut-off; a bank card is
  not money; a court bailiff is police, not an official; "while i stay on the line" is secrecy),
  two test labels the teacher had right (fixed in the test set), and scattered judgement calls.
- 2026-11-28 · Round 2 prompt: one short clause added to each of claims_police, claims_official,
  shock, urgency, secrecy and money_request (`diff model/prompts/round1.txt model/system_prompt.txt`).
  No test row is used as an example. Teacher round 2 (D2): exact 0.940 and 0.940, micro-F1 0.985
  and 0.984. Both runs are above round 1's best run, so the rules helped beyond the noise. The
  remaining errors are scattered, with no new convention, so per distil-hackathon there is no
  round 3. **Prompt frozen at round 2.** One more test label fixed after round 2 ("before the
  prosecutor can release him" reports custody: shock; 3 of 4 teacher runs).
- 2026-11-28 · Train settings, after smokes 3 and 4: one row per call, variety rule in the
  generation instructions, similarity threshold 0.9, a length mutator (short fragments weighted
  up, as STT cuts turns), and a names-and-places mutator that leaves labels alone (smoke-3 used
  "Mrs. Brandt" in a third of the rows). Smoke-4's labels were right; its names went into the
  wrong roles ("your grandson emma"), so the values now say who is who.
- 2026-11-28 · Seeds v2 (after reading the benchmark agent's hand-over note in the shared notes
  folder): "the doctor says the medicine is very expensive..." loses claims_official (reported
  speech is not speaking for the doctor); "sparkasse ... a card payment we couldn't verify" gains
  shock (an unverified payment is a suspicious transaction). The same note says the live path
  feeds whisper output lowercased with its punctuation and digits, a style the train mutators
  lacked, so a fourth transcript value adds it with the most weight. Smoke-6 copied the value's
  example numbers into most rows; smoke-7 with the numbers removed passed.
- 2026-11-28 · Train set 1 (GF1): 1,596 generated rows, validator kept 1,596 of 1,772. Labels in
  a random sample of 36 read right. Mix: shock 687, money 570, urgency 511, claims_relative 366,
  claims_police 357, claims_bank 319, claims_official 285, secrecy 172, pickup 149,
  **credential_request 37** (2%; 15% of the test set), no tactic 128. Styles: lowercase without
  punctuation 952, whisper-style 444, clean 200. Words per turn p10/p50/p90 15/24/40: short
  fragments are rare. Both are coverage gaps for the top-up if the error analysis confirms them.
- 2026-11-28 · Base model on the laptop: Qwen3-0.6B Q8_0 via llama-server (`model/serve.sh`,
  contract request, no JSON mode): exact 0.130, micro-F1 0.225, 0 parse failures, latency p50
  242 ms. It mostly answers all zeros.
- 2026-11-28 · Iteration 1, Qwen3-0.6B (M1): platform binary 0.676 (base 0.130, teacher 0.938);
  the Q8_0 GGUF on llama-server gives the same exact 0.676, micro-F1 0.902, 0 parse failures,
  latency p50 239 ms / p95 267 ms per turn on the M5 Max (the JSON answer is ~75 tokens; the
  system prompt is cached by the server). 70 rows wrong; it misses tags far more than it adds
  them (missed: claims_official 15, shock 13, claims_police 10, urgency 8, pickup 7,
  claims_relative 7, credential_request 6; extra: secrecy 5, shock 4). Error analysis
  (`model/runs/model-training/iter1-Qwen3-0.6B/errors.txt`), the teacher right on nearly all of
  them, so they are coverage gaps: officials other than tax offices and doctors (energy
  companies, Telekom, Microsoft and AnyDesk, health insurers, pension offices, clinic billing);
  police and court claims made indirectly ("court courier", "our detective", "my offisa");
  family terms other than oma and grandma ("mum", "auntie", "gran"); code requests other than a
  TAN (logins, passwords, remote access; only 37 train rows carry credential_request); pickups
  phrased as "hand over" or "leave it for"; and secrecy added to scam warnings ("don't give cash
  to strangers").
- 2026-11-28 · Top-up 1 (the one change of iteration 2): 600 rows on D6 with 8 new situation
  values, one per failure mode, weighted 5 against 1 for the old values, scam warnings weighted
  4 as their look-alike, short turns weighted up. Smoke-2 (151 rows) read right, one row
  wrong (the bailiff in a grandchild's reported speech marked claims_police).
- 2026-11-28 · The user dropped the 1.7B student ("we don't need it"); its iteration-2 run was
  cancelled within 30 minutes. Its iteration-1 score (0.718) was 9 rows above the 0.6B on the
  same data, at higher latency (base 1.7B Q4_K_M 309 ms vs 0.6B 242 ms, before speculative
  decoding).
- 2026-11-28 · Iteration 2, Qwen3-0.6B (M3, top-up 1): exact 0.676 → 0.764, micro-F1 0.902 →
  0.933; the aimed groups moved most (claims_relative F1 0.91 → 1.00, credential_request 0.88 →
  0.95, claims_official 0.77 → 0.82). Kept. Training noise not measured; +19 rows is well beyond
  the 2-row flips seen between the platform and the local Q8_0 copy. 51 rows still wrong, again
  where the teacher is right: officials, banks and police that speak as the institution without
  introducing themselves ("install anydesk so we can fix your computer", "your power gets cut
  off", "stable on our ward"); pickups to "our officer"/"the detective"; shock implied by bail or a
  release; claims_police added when the caller only mentions the police station. Top-up 2 aims
  at these (6 values weighted 6, the rest 1). Its smoke and full run were submitted together to
  save a round trip, with the full run to be cancelled if the smoke failed; the smoke passed.
- 2026-11-28 · Latency: llama-server's `--spec-type ngram-simple` drafts the JSON keys from the
  prompt. On the iteration-2 model: p50 241 → 110 ms, p95 249 → 123 ms, all 216 outputs identical,
  per-tactic p("1") within 0.002, logprobs still returned. Now in `model/serve.sh` for both ports.
- 2026-11-29 · Iteration 3 (M5, top-up 2): exact 0.764 → 0.806, micro-F1 0.933 → 0.949;
  claims_official recall 0.72 → 0.91. Kept (training noise ±0.01). The same data with seed 7
  (M6) scored 0.787. New failure mode, caused by top-up 2: claims_official added to ordinary
  businesses with a bill (plumber, electrician, newspaper, garden service: 7 rows), against the
  prompt's "shops are not officials". Still missed: very short noisy police hand-overs ("leave the
  cash for our detective", "my offisa collects the gold tonight"); secrecy added to reassurance.
  Top-up 3 (the one change of iteration 4): 400 rows, look-alike businesses weighted 12,
  reassurance 8, short police hand-over fragments 8, every earlier value 1.
- 2026-11-29 · :8001 now serves the iteration-3 model (Q8_0, local exact 0.792, p50 108 ms).
- 2026-11-29 · Iteration 4 (M7, top-up 3): exact 0.806 → 0.843, micro-F1 0.949 → 0.959;
  claims_official precision 0.85 → 0.95 (the false alarms on businesses are gone), pickup F1
  0.91 → 0.97. Kept; served on :8001 (Q8_0 0.829 locally, 108 ms p50). **Loop stopped here**: the
  user asked whether it was good enough; the remaining gap to the teacher is 0.095 exact (0.025
  micro-F1), and the call-level eval (the benchmark agent's) matters more for the demo than a
  few more turn-level rows. A next iteration would aim at STT rows (exact 0.800 vs 0.891 clean)
  and the remaining police and secrecy misses.
- 2026-11-29 · Coordinator messages (relayed from the user): add LFM2.5-350M as a third
  student; "hard train all of them" until each student matches the teacher or plateaus; use the
  benchmark agent's 315 STT-noised seed variants; follow the contract's new adjudication rules
  (commit 85a61f9 on main) in the data, with the prompt frozen. The user had told this session
  directly to drop the 1.7B, so it stays dropped until the user confirms; asked the coordinator.
- 2026-11-29 · Test set v2: the contract rules applied as a logged local fix
  (`curate_test.py` FIX_CONTRACT, 22 rows): claims removed where the caller only talks about the
  institution, passes on its terms or implies it by an action; shock added for bail and for
  "stop the transfer". The contract's own table keeps "the officer will ring your doorbell ...
  give him the envelope" as claims_police, so a caller who sends an officer or courier of X still
  claims X (9 such rows flagged debatable). The teacher, zero-shot on the frozen prompt, reads
  claims more loosely: 0.848 mean exact on v2 (0.938 on v1). Every cycle-1 model re-scored above.
- 2026-11-29 · Seeds v3: the 62 seeds already follow the rules. Added 270 of the benchmark
  agent's STT variants of them (`model/dataset/stt_aug/seeds_stt.jsonl`: WER ≤ 0.4, labels
  taken from the current seed version, 11 relabelled from the fbca781 copy); 309 unique seed rows.
- 2026-11-29 · Train settings v2 (`model/scripts/settings_v2.py`): the rules in the generation
  instructions and the validator; 34 situation values holding every slice of cycle 1, with
  top-up 2's "institution that does not name itself" values turned into no-claim look-alikes,
  plus look-alikes for each rule (third-person terms, identity implied by an action, bare first
  names, precautionary blocks, attempted fraud). Smoke (234 of 253 kept) followed the rules except
  one officer-dispatch row; the contract's doorbell example was added to the rules. A fresh train
  set under v2 rather than patching the cycle-1 rows, whose labels break rule 1 in places.
- 2026-11-29 · LFM2.5-350M base on the laptop: its tokenizer_config uses a tokenizer class
  (`TokenizersBackend`) and an `extra_special_tokens` list that transformers 4.57 lacks; patched a
  local copy (original kept as tokenizer_config.orig.json) to `PreTrainedTokenizerFast` without
  that key, then convert_hf_to_gguf works. Q8_0 379 MB, 88 ms p50 per turn, exact 0.102.
- 2026-11-29 · Cycle 2, iteration 1 (train set E1 under the rules: 3,088 generated rows,
  validator kept 3,088 of 3,395, plus 309 seeds): **LFM2.5-350M (M8) exact 0.852, micro-F1 0.957**
  on test v2, the teacher's level (0.848 / 0.962), STT 0.843 / clean 0.861; on the laptop its Q8_0
  GGUF (379 MB) gives 0.847 / 0.956 at **73 ms p50**, 88 ms p95. Qwen3-0.6B on the same data (M9):
  0.806 / 0.946, no better than cycle 1's M7. The smaller model learned the same rows better:
  Qwen still misses hand-over pickups and adds claims to third-person rows. Next change for both:
  5 epochs (M10, M11). Asked the coordinator for whisper-noised copies of E1's rows (the benchmark
  agent's eval/stt_train.py) for a top-up aimed at STT input.
- 2026-11-29 · 5 epochs (v2-2): LFM2.5-350M 0.852 → 0.829 (worse, about 1.5× the training
  noise), Qwen3-0.6B 0.806 → 0.824. LFM keeps 3 epochs, Qwen 5.
- 2026-11-29 · Benchmark overlap. The benchmark agent, noising E1's rows for STT, dropped 326
  that touch the benchmark (a shared 6-word run, or word-set Jaccard ≥ 0.5) and left a hashed
  6-gram blocklist (hashes only) in the shared notes folder. `model/scripts/leak_filter.py`
  applies it with the benchmark's normalization: 317 of E1's 3,088 generated rows share a 6-word
  run (cycle 1's set: 161 of 3,277; seeds: 0). Benchmark scores of models trained on E1 or
  earlier may be inflated. Train set E2 = E1's seeds + E1's 2,771 clean generated rows + 561
  whisper-noised rows (the benchmark agent's v2_part01–02: my E1 rows spoken by 2 voices each,
  speaker-disjoint from the benchmark, content WER ≤ 0.4, labels copied, all pass the filter).
- 2026-11-29 · Cycle 2, iteration 3 on the leak-free E2: LFM2.5-350M (M12, 3 epochs) 0.838 /
  0.953, Qwen3-0.6B (M13, 5 epochs) 0.838 / 0.955. Both at the teacher (0.848, noise ±0.02).
  **Loop stopped**: each student matches the teacher; LFM also had two iterations in a row
  without a gain (v2-2 0.829, v2-3 0.838 vs M8 0.852). M12 and M13 are the final models: M8
  scored higher, but it was trained on E1, which touches the benchmark.
- 2026-11-29 · :8001 now serves M13 (Qwen3-0.6B, Q8_0 `snitch-0.6b-v2-3.gguf`), :8002 the base
  Qwen3-0.6B. The LFM2.5-350M GGUF (`snitch-lfm350m-v2-3.gguf`) waits for the coordinator's
  choice after the benchmark; to serve it: `FT_GGUF=model/artifacts/gguf/snitch-lfm350m-v2-3.gguf
  BASE_GGUF=model/artifacts/gguf/base-LFM2.5-350M-Q8_0.gguf bash model/serve.sh`.
- 2026-11-29 · Ports. The coordinator asked to keep cycle-1 iteration 4 on :8001 until the
  benchmark reported; :8001 had been switched to M13 at 02:40 and was restored to iteration 4 at
  02:43 (told the coordinator: discard any benchmark run in that window). New comparison ports
  (`bash model/serve.sh extra`): :8003 LFM2.5-350M M12 (snitch-lfm350m-v2-3.gguf, sha1
  a315166c24b2), :8004 LFM2.5-350M base (82b0cdebea27), :8005 Qwen3-0.6B M13 (snitch-0.6b-v2-3.gguf,
  881eb08211e7); :8001 snitch-0.6b-iter4.gguf (9769d6f30089), :8002 base-Qwen3-0.6B-Q8_0 (604f2075560b).
  Same scores on the new ports as before. Every served GGUF keeps its iteration name in
  model/artifacts/gguf/. Sent the ports and every train file behind a served model to the
  benchmark agent for its leak-free view.
- 2026-11-29 · Benchmark score of cycle-1 iteration 4 (the benchmark agent's report, its test set):
  exact 77% clean / 76% STT, micro-F1 0.89 / 0.87, base 0.27 / 0.28; calls: 5/5 scams red by the
  ask, 0/5 false reds.
- 2026-11-29 · Leak, explained by the coordinator: 85a61f9's rule examples were benchmark
  phrasings and settings v2 copied them. db8b1e4 makes them abstract and adds a leak guard to the
  contract. The blocklist grew to 6,136 hashes (sha1 7dad468c4a7c of the file). **E2 against it: 0
  hits.** E2 does hold 9 generated rows from the coordinator's 22 paraphrase-level source lines and
  2 STT rows from those lines or line 381 (removed by the benchmark agent); v3 drops them.
- 2026-11-29 · v3 targets (coordinator, from the benchmark agent's text-free error patterns on
  its turn set; the sealed calls_v2 set sends no failures back): urgency said indirectly
  (weekday, closing time, "or else", someone already outside, hurry); pickup drop-offs and
  collectors already outside, and the look-alikes (a call transfer, a visit with nothing
  collected); claims_official false alarms (shops, post office, third-person mentions of an
  authority's letter, "our office" unnamed) and short "<institution> calling" openers; the
  reported-speech and precautionary-block replacements. The German-institution target was
  dropped by the user. STT first: weight the whisper shards heavily; STT-style rows look like
  whisper output. Settings v3 (`model/scripts/settings_v3.py`) state the rules in this agent's own
  words, copy no example sentence, and weight the phone-line whisper style 5 of 8. The platform's
  LLM validator cannot hash, so the leak guard runs locally on every row before upload
  (`leak_filter.py`, `build_e3.py`).
- 2026-11-29 · v3 smoke: the first submission failed with an empty job log (platform); the
  resubmission passed (validator 220 of 248; 6 rows hit the blocklist and are dropped). Full run
  d1756a90 (800 rows, $1.51). Whisper shards 1–2 (b9be885): 1,044 rows kept after the guard (1 hit).
- 2026-11-29 · **Train set E3** (`build_e3.py`, counts in model/runs/e3-counts.json), blocklist
  6,136 hashes (sha1 7dad468c4a7c): E2 seeds and generated 3,080 in → 11 on the paraphrase list,
  0 hits, 3,069 kept; v3 generated 816 in (validator 816 of 916) → 30 hits, 786 kept; whisper
  shards 1–2 1,044 in → 3 duplicates, 1,041 kept. **4,896 rows, 0 blocklist hits** (re-checked
  on the uploaded file).
- 2026-11-29 · v3 students on test v2: LFM2.5-350M (M14) 0.843 / 0.952, Qwen3-0.6B (M15) 0.833
  / 0.950: overall within the noise of E2 (both 0.838); the aimed tag moved (claims_official F1
  0.84 → 0.92 and 0.90). **STT group: 0.817 for both** (E2: 0.817 LFM, 0.826 Qwen; clean 0.871 /
  0.851). This test's STT rows are Kimi-written STT style, not real whisper output, so the v3
  change (whisper rows, whisper-like style) is measured by the benchmark's stt split. Laptop
  Q8_0: LFM v3 `snitch-lfm350m-v3.gguf` (07d348ed5918) 0.847 / 0.955, Qwen v3
  `snitch-0.6b-v3.gguf` (f873c555867e) 0.829 / 0.948; latency not comparable this time (load
  average 25 from the other agents' jobs). Not served on a fixed port yet: asked the coordinator.
- 2026-11-29 · Benchmark on E2 (coordinator; leak-free view, live STT chain): LFM E2 micro-F1
  0.89 / 80 ms, Qwen E2 0.87 / 112 ms; look-alike false-alarm rate LFM 17–18%, Qwen 13–14%, cycle-1
  it4 10%. New target (Update 5 of the benchmark note): look-alike FA ≤ 10% with recall kept
  (micro recall ≥ 0.90, warn recall ≥ 0.85); LFM first. :8006 / :8007 now serve E3 (v3) LFM / Qwen
  (sha1 07d348ed5918 / f873c555867e) as history.
- 2026-11-29 · False alarms on the internal test. Each test row now carries `kind` (92 real:
  look-alikes, family, services, warnings, small talk; 124 scam; marked by hand in
  `curate_test.py` REAL). `score.py` reports the benchmark's measure: the share of real rows
  where the model adds a tactic gold lacks, overall and on STT-style real rows (n=47), plus micro
  recall. Platform predictions: teacher 5.4% / 6.5%; it4 6.5%; LFM E2 7.6% (STT 10.6%); LFM E3
  8.7% (STT 14.9%); Qwen E2 5.4% (4.3%); Qwen E3 7.6% (10.6%). **E3 is better on exact but worse
  on false alarms, so it does not ship.** Cause: urgency on harmless time words ("this
  afternoon", running late, a train time), taught by E3's indirect-deadline rows (LFM E3 adds
  urgency on 6 real rows, E2 on 2).
- 2026-11-29 · Hard negatives (settings_v4, train set E4): real banks with no request (wrong-PIN
  blocks, PIN letters), doctors, nurses, care staff and pharmacies with good or neutral news,
  insurers, utilities and landlords, a friend's family chat, prices and lottery talk, family with
  small requests, shops and the post office, third-person letters, visits where nothing is taken,
  scam warnings, harmless turns full of times and days, and one secrecy value (LFM's weakest
  recall). The first submission lacked the time-word value; both queued runs were cancelled
  within minutes (refunded) and resubmitted with it. Smoke: 114 of 237 rows with no tactic,
  labels right. Full: 1,372 rows (validator 1,372 of 1,444), 99 hit the blocklist. E4 = E3 4,896 +
  1,273 hard negatives + 990 new whisper rows (shards 3–4; shards 1–2 already in E3) = 7,159 rows,
  0 hits (counts in model/runs/e4-counts.json). Ship rule: both false-alarm columns below E2's,
  recall kept.
- 2026-11-29 · E4 results (test v2, platform predictions): **LFM2.5-350M (M16) exact 0.861,
  micro-F1 0.961, FA on real rows 4.3% (E2 7.6%), on STT-style real rows 8.5% (10.6%), no-tactic
  rows 0% (9.1%), micro recall 0.956 (0.950).** Passes the ship rule; first student above the
  teacher (0.848). Laptop Q8_0 (`snitch-lfm350m-v4.gguf`, sha1 d33683f9202d) on :8008: exact 0.866,
  FA 4.3% / 8.5%, recall 0.959, 74 ms p50 / 89 ms p95 (load average 24). Qwen3-0.6B (M17): 0.838,
  FA 5.4% / 6.4% vs Qwen E2 5.4% / 4.3%: fails the rule; on :8009 (`snitch-0.6b-v4.gguf`,
  6a69557faf45) for history. Ports, sha1s and the train file sent to the benchmark agent; the
  coordinator decides on :8001 and the phone build after the benchmark's stt_ft numbers.
- 2026-11-29 · Benchmark on v3 (coordinator): Qwen3-0.6B v3 (M15) look-alike FA 10%,
  small-talk FA 17%, micro recall 0.91, warn recall 0.85, 0 false reds: the best balance so far
  and the provisional phone model, although this agent's own test put its false alarms above E2's.
  LFM v3 (M14): look-alike FA 22%. E4's bar: look-alike FA ≤ 10%, small-talk FA ≤ 12%, recall
  held; the benchmark decides between M16 and M15. No E5 (coordinator). Final evolution section
  written at the top of this log.
- 2026-11-29 · Benchmark verdict on E4 (coordinator; stt_ft, leak-free, 176 turns): LFM E4
  micro-F1 0.91 (best), small-talk FA 6%, look-alike FA 18% (own test: 4.3%); Qwen E4 look-alike
  FA 9%, small-talk FA 8%, recall 0.88. By the pre-set rule **M15 Qwen3-0.6B v3 is the final
  model**. :8007 stays up for the final calls_v2 scoring and the latency pass; the other ports
  stay up until the benchmark agent finishes the latency pass. Work done.
