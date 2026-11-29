#!/usr/bin/env bash
# One command: score every model that is reachable on the frozen benchmark, write eval/out/results.md.
#
#   eval/run_all.sh                 # run tag "dev"
#   eval/run_all.sh v1              # label the run v1 in eval/out/history.jsonl (evolution chart)
#   eval/run_all.sh v2 --models rules,finetuned
#   eval/run_all.sh enc1 --plugin encoder=model.encoder:Tagger
#   eval/run_all.sh v3 --system-prompt path/to/system_prompt.txt   # the prompt the model was trained with
#
# The prompt (default $SNITCH_SYSTEM_PROMPT, else model/system_prompt.txt) is copied to
# eval/out/runs/<tag>/system_prompt.txt and the run reads that copy; its sha1 goes into the metrics,
# eval/out/history.jsonl and results.md.
#
# Models are skipped cleanly when their endpoint or key is missing: base needs llama-server on
# :8002 (BASE_MODEL_ENDPOINT), fine-tuned on :8001 (MODEL_ENDPOINT), Gemini needs GEMINI_API_KEY
# (+ GEMINI_MODEL_REASON for Neon) in .env. Extra flags go to both eval scripts.
set -euo pipefail
cd "$(dirname "$0")/.."

TAG="${1:-${MODEL_TAG:-dev}}"
[ $# -gt 0 ] && shift
PY="${PYTHON:-.venv/bin/python}"

if [ ! -x "$PY" ]; then
  uv venv --python 3.11 .venv
  PY=.venv/bin/python
fi
"$PY" -c "import httpx, numpy, matplotlib, dotenv, google.genai" 2>/dev/null \
  || uv pip install --python "$PY" -r eval/requirements.txt

# The STT transcripts are committed and frozen. Rebuild only if missing (needs macOS `say`).
if [ ! -s data/bench/turns_stt.jsonl ]; then
  "$PY" -m eval.stt_pipeline --turns --calls
fi

"$PY" -m eval.run_turn_eval --model-tag "$TAG" "$@"
"$PY" -m eval.run_call_eval --model-tag "$TAG" "$@"
"$PY" -m eval.report --tag "$TAG"
