# eval/: the Snitch benchmark

One command scores every reachable model on the frozen held-out benchmark:

```bash
eval/run_all.sh v1          # label the run "v1"; later versions: v2, enc1, ...
eval/run_all.sh qwen06-it4 --models rules,base,finetuned \
  --system-prompt ../model-distil-a5b50d/model/system_prompt.txt   # the prompt the model was trained with
```

Output: `eval/out/results.md` plus charts (`per_label_f1.png`, `clean_vs_stt.png`, `latency.png`,
`evolution.png`). Each run appends to `eval/out/history.jsonl`, which feeds the evolution chart
(`--no-history` writes the run files only).

**Leak-free view.** Every turn metric is computed on the full set and on the leak-free subset, which
leaves out the turns listed in `data/bench/leaked_turns.json`: benchmark turns that a training set
touched (a shared normalized 6-word run, or Jaccard >= 0.5). results.md shows both side by side, plus each
model's gap beyond the rules tagger's gap (the rules tagger never trains, so its gap only measures how easy
the left-out turns are). Calls containing a leaked turn are flagged.

```bash
python -m eval.leak_guard leaked path/to/train.jsonl --name v3   # extend leaked_turns.json with a new train set
python -m eval.leak_guard blocklist bench_6gram_sha1.txt         # hashed 6-word blocklist for the model agent
python -m eval.run_turn_eval --model-tag v1 --rescore            # recompute both views from saved predictions
```

**`stt_ft` split (the live path's STT).** The same audio as `stt` (same text, voice, rate, SNR and noise seed,
regenerated in memory and checked against the stock transcripts) through the fine-tuned whisper the live path
runs, with the live decoding (beam 1, temperature 0, no prompt, no hotwords). Files: `data/bench/turns_stt_ft.jsonl`,
`data/calls/stt_ft.jsonl`, `data/calls_v2/stt_ft.jsonl`, metadata (model dir, model.bin sha1, decoding, WER) in
`data/bench/stt_ft_manifest.json`. Not part of the frozen hashes. Scored unmasked: the STT masks apply to `stt` only.

```bash
python -m eval.stt_ft --model /abs/path/to/stt/models/ft-small-v1   # rebuild with another whisper: new files, new run tag
```

**Second call set.** `data/calls_v2/` (10 calls, frozen with its own hash in `data/calls_v2/FROZEN.json`,
review in `data/calls_v2/REVIEW.md`) was written after the v2 training data and shares no 6-word run with
any training file. It sits next to the frozen `data/calls/` and replaces nothing:

```bash
python -m eval.run_call_eval --model-tag v1 --calls-set calls_v2      # -> runs/<tag>/call_metrics_calls_v2.json
python -m eval.stt_pipeline --calls --calls-set calls_v2              # its STT transcripts (already committed)
```

**What is a clean test, and what is not (read before quoting a number).**
- `data/calls_v2` is the clean held-out test: written after the v2 training data, sealed, scored once on the
  final model (qwen06-v3) for the quoted result. See `data/calls_v2/README.md` for its usage log.
- The frozen turn benchmark (`data/bench`) is **partly a validation set since Update 5** of the benchmark agent's
  hand-over note (2026-11-29): text-free error patterns from it fed the E3 and E4 training rounds (hard negatives
  were written to them), and E3/E4/v3 were compared and chosen on it. E3/E4 numbers on it are therefore slightly
  optimistic. It stays the instrument for comparing versions, not the place for the headline claim.
- `data/calls` (the first call set) is compromised for every model: all 10 calls contain a turn that some training
  set touched (`data/bench/leaked_turns.json`).

**System prompt.** The LLM taggers (base, fine-tuned, Gemini Neon, and the Decision 1 tactic definitions) get the
prompt from `--system-prompt PATH`, else `$SNITCH_SYSTEM_PROMPT`, else `model/system_prompt.txt`. It must be
the exact text the model was trained with. Each run copies it to `eval/out/runs/<tag>/system_prompt.txt`
and reads that copy, so the run can be reproduced. Its sha1 goes into the run metrics, every history line
(`prompt_sha1`) and `results.md`. A tag that already holds a different prompt is refused.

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
