# data/calls_v2: sealed held-out call set

Ten scripted calls (5 scam, 5 real look-alike), written after the v2 training data. They share no 6-word
run with any training file. Frozen with their own hash in `FROZEN.json`; the label review and every
adjudication are in `REVIEW.md`. Scored with `python -m eval.run_call_eval --calls-set calls_v2`.

## Sealed: never feeds back into training

This set is the final held-out check for the call-level claim ("every scam red by the money ask, no
false reds"). To keep it honest:

- **Nothing about its results goes to the model agent or into any training data:** not its text, not
  its labels, not its errors, and not text-free patterns or summaries of its misses either.
- Feedback to the model agent comes only from the frozen turn benchmark (`data/bench/`), through the
  benchmark agent's text-free hand-over notes.
- Its 6-word runs are in the hashed blocklist (`eval/leak_guard.py`), so no training row may share one.
- Its results go to the coordinator and into `eval/out/results.md` only.
- Changing a file here makes a new call set. Never edit this one; write `calls_v3` instead.

## Usage log

Every time this set is scored, add a dated line: what was scored, where the results went, and whether a decision
followed. Each look at the results makes the set a little less held out; this log says how much.

**Status: final run done (2026-11-29, qwen06-v3).** Any further scoring makes this set a validation set; a new
clean test needs a new set (`calls_v3`).

**Policy from 2026-11-29 on:** model choice is driven by the frozen turn benchmark (the look-alike false-alarm
rate on `stt_ft`, leak-free, without losing recall). This set is scored **once more, on the final candidate**, and
that run is the one quoted. Nothing about its results goes back to the model agent.

| date | what was scored | results went to | decision that followed |
|---|---|---|---|
| 2026-11-29 | qwen06-it4 + rules, clean and stt, tag-list tracker (this branch) and probability tracker (functions branch bfd95f7); commits 8dec780, 3a6ac05 | coordinator; `eval/out/results.md` | **Yes:** the demo shows the probability formula (0 false reds there vs 2/5 with the tag-list tracker). No model decision. |
| 2026-11-29 | qwen06-it4 + rules on stt_ft (fine-tuned whisper), both trackers; commit bfae20c | coordinator; results.md | None. |
| 2026-11-29 | qwen06-it4, lfm350-e2, qwen06-e2 (+ bases, rules), all splits, probability tracker at functions bdd1f15; commit 4013957 | coordinator; results.md, `eval/out/runs/<tag>/` | **None** (coordinator): E2 compared, no decision taken from it. |
| 2026-11-29 | **FINAL, the quoted run.** qwen06-v3 (:8007, snitch-0.6b-v3.gguf, sha1 f873c555867e), chosen by the coordinator's pre-set rule *before* this scoring; rules as reference; clean, stt, stt_ft; probability tracker at functions 4e4717b (incl. bdd1f15) in a scratch copy | coordinator; `eval/out/runs/qwen06-v3/call_metrics_calls_v2_probrisk.json`, results.md | None possible: the model was already chosen. Live chain (stt_ft): 5/5 scams red by the money ask, 1/5 real calls red (insurer), 2/5 real calls with a warning. Clean: 5/5, 2/5 false reds. Stock whisper: 3/5, 1/5. |

Known contact with training data (`data/bench/leaked_turns.json`): cycle-1 training files (behind qwen06-it4) touch
`scam_new_number_son` turns 0 (a paraphrase of the same opener, Jaccard 0.52-0.55) and 8 (a stock 6-word phrase).
These files were written before this set, and the check before the freeze missed them: it covered
`model/dataset/**`, not the uploaded training files. E1, E2 and the v2 STT rows touch no turn of this set.
