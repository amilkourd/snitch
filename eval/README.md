# eval/: the Snitch benchmark

One command scores every reachable model on the frozen held-out benchmark:

```bash
eval/run_all.sh v1          # label the run "v1"; later versions: v2, enc1, ...
```

Output: `eval/out/results.md` plus charts (`per_label_f1.png`, `clean_vs_stt.png`, `latency.png`,
`evolution.png`). Each run appends to `eval/out/history.jsonl`, which feeds the evolution chart.

| model | how it is reached | skipped when |
|---|---|---|
| rules | `server.tagger.RulesTagger` | never |
| base | llama-server, `BASE_MODEL_ENDPOINT` (default `http://127.0.0.1:8002`) | no server |
| finetuned | llama-server, `MODEL_ENDPOINT` (default `http://127.0.0.1:8001`) | no server |
| gemini-decision-1 | Decisions API, one yes/no question per tactic (P5a) | no `GEMINI_API_KEY` |
| gemini-neon | `GEMINI_MODEL_REASON`, JSON mode, same system prompt as the local model (P5b) | no key or model id |
| plug-in | `--plugin name=package.module:Class`, `Class().scores(text) -> {tactic: p}` | import fails |

## Data (benchmark agent only; never used for training)
- `data/bench/turns.jsonl`: 230 caller turns, `{"id", "input", "labels", "kind", "split": "clean", "style", "source", "note"?}`.
- `data/bench/turns_stt.jsonl`: the same rows spoken by macOS `say`, sent through an 8 kHz mu-law phone
  line with noise and transcribed by faster-whisper base.en int8 (`eval/stt_pipeline.py`,
  settings in `stt_manifest.json`). Same labels, `split: "stt"`.
- `data/calls/*.json`: 5 scam and 5 real look-alike calls (P4 format + `sec` and `labels` per turn,
  `stt` transcript per caller turn).
- `data/test.jsonl`: the original 16 held-out rows (also t001-t016 in the benchmark).
- `data/bench/REVIEW.md`: every label and the review outcome. `FROZEN.json`: hashes after sign-off.

## Labels and masks
Labels follow `model/system_prompt.txt` (frozen round 2) plus the adjudication rules in
`docs/CONTRACT.md`: a claim needs the institution named with the caller on its side (third-person
mentions such as "the court accepts..." are not claims); `shock` includes presupposed custody and
attempted fraud on her money, but not a precautionary card block. On the `stt` split, rows may carry
`"mask": [tactics]`: whisper destroyed the evidence for those tactics, so those (row, tactic) pairs
are not scored (neither hit nor miss; exact match compares the rest). The masks survive
`stt_pipeline.py` reruns and are dropped if a row's text changes.

## Scripts
| script | what |
|---|---|
| `stt_pipeline.py` | (re)builds the stt split; only new or changed rows unless `--force` |
| `run_turn_eval.py` | turn-level metrics per model and split |
| `run_call_eval.py` | call-level: tagger + `server.risk.RiskTracker`, lead time before the first ask |
| `report.py` | results.md + charts |
| `make_review.py` | data/bench/REVIEW.md |
| `bench_label_qa.py` | P7a screen with Gemini Decision 1, points the reviewer at suspicious rows |
| `freeze.py` | writes data/bench/FROZEN.json after the review |
