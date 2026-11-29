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
