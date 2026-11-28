#!/usr/bin/env bash
# Serve the Snitch tagger locally (docs/CONTRACT.md § Serving):
#   fine-tuned student on 127.0.0.1:8001, its untuned base (same size, same quant) on 127.0.0.1:8002.
# Both with the chat template (--jinja) and Qwen3 thinking off. Logs go to model/artifacts/logs/.
# N-gram speculative decoding drafts the JSON keys from the prompt: same outputs, about half the
# latency (0.6B: 241 -> 110 ms p50 per turn on an M5 Max).
#
#   bash model/serve.sh            # start both
#   bash model/serve.sh stop       # stop both
#
# Override the models with FT_GGUF=... BASE_GGUF=... and the binary with LLAMA_SERVER=...
set -euo pipefail
cd "$(dirname "$0")/.."

ART=model/artifacts
LLAMA_SERVER=${LLAMA_SERVER:-$(command -v llama-server || echo llama.cpp-src/build/bin/llama-server)}
FT_GGUF=${FT_GGUF:-$ART/gguf/snitch-tagger.gguf}
BASE_GGUF=${BASE_GGUF:-$ART/gguf/base.gguf}
mkdir -p "$ART/logs"

stop() {
  for port in 8001 8002; do
    pid=$(lsof -ti "tcp:$port" -sTCP:LISTEN 2>/dev/null || true)
    if [ -n "$pid" ]; then kill "$pid" && echo "stopped :$port (pid $pid)"; fi
  done
}

start() {  # start <gguf> <port> <name>
  local gguf=$1 port=$2 name=$3
  if [ ! -f "$gguf" ]; then echo "missing $gguf (see model/RUNLOG.md, laptop section)" >&2; exit 1; fi
  if lsof -ti "tcp:$port" -sTCP:LISTEN >/dev/null 2>&1; then echo ":$port already serving"; return; fi
  nohup "$LLAMA_SERVER" -m "$gguf" --host 127.0.0.1 --port "$port" --alias "$name" \
    --jinja --chat-template-kwargs '{"enable_thinking": false}' \
    -c 4096 -np 1 -ngl 99 --temp 0 \
    --spec-type ngram-simple --spec-ngram-simple-size-n 3 --spec-ngram-simple-size-m 12 \
    > "$ART/logs/$name.log" 2>&1 &
  for _ in $(seq 1 60); do
    if curl -sf "http://127.0.0.1:$port/health" >/dev/null; then echo "$name ready on :$port ($gguf)"; return; fi
    sleep 1
  done
  echo "$name did not come up on :$port, see $ART/logs/$name.log" >&2; exit 1
}

if [ "${1:-start}" = stop ]; then stop; exit 0; fi
start "$FT_GGUF" 8001 snitch-tagger
start "$BASE_GGUF" 8002 base
