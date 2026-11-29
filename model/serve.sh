#!/usr/bin/env bash
# Serve the Snitch tagger locally (docs/CONTRACT.md § Serving):
#   fine-tuned student on 127.0.0.1:8001, its untuned base (same size, same quant) on 127.0.0.1:8002.
# Both with the chat template (--jinja) and Qwen3 thinking off. Logs go to model/artifacts/logs/.
# N-gram speculative decoding drafts the JSON keys from the prompt: same outputs, about half the
# latency (0.6B: 241 -> 110 ms p50 per turn on an M5 Max).
#
#   bash model/serve.sh            # start :8001 and :8002
#   bash model/serve.sh extra      # also start the comparison ports :8003-:8009 (coordinator's list)
#   bash model/serve.sh stop       # stop every port this script starts (8001-8009)
#
# Comparison ports (EXTRA_* override the files):
#   :8003 LFM2.5-350M student M12 (E2)      :8004 LFM2.5-350M base      :8005 Qwen3-0.6B student M13 (E2)
#   :8006 LFM2.5-350M student M14 (E3, "v3")                            :8007 Qwen3-0.6B student M15 (E3)
#   :8008 LFM2.5-350M student M16 (E4, hard negatives)                    :8009 Qwen3-0.6B student M17 (E4)
#
# Override the models with FT_GGUF=... BASE_GGUF=... and the binary with LLAMA_SERVER=...
set -euo pipefail
cd "$(dirname "$0")/.."

ART=model/artifacts
LLAMA_SERVER=${LLAMA_SERVER:-$(command -v llama-server || echo llama.cpp-src/build/bin/llama-server)}
FT_GGUF=${FT_GGUF:-$ART/gguf/snitch-tagger.gguf}
BASE_GGUF=${BASE_GGUF:-$ART/gguf/base.gguf}
EXTRA_LFM_GGUF=${EXTRA_LFM_GGUF:-$ART/gguf/snitch-lfm350m-v2-3.gguf}
EXTRA_LFM_BASE_GGUF=${EXTRA_LFM_BASE_GGUF:-$ART/gguf/base-LFM2.5-350M-Q8_0.gguf}
EXTRA_QWEN_GGUF=${EXTRA_QWEN_GGUF:-$ART/gguf/snitch-0.6b-v2-3.gguf}
EXTRA_LFM_V3_GGUF=${EXTRA_LFM_V3_GGUF:-$ART/gguf/snitch-lfm350m-v3.gguf}
EXTRA_QWEN_V3_GGUF=${EXTRA_QWEN_V3_GGUF:-$ART/gguf/snitch-0.6b-v3.gguf}
EXTRA_LFM_V4_GGUF=${EXTRA_LFM_V4_GGUF:-$ART/gguf/snitch-lfm350m-v4.gguf}
EXTRA_QWEN_V4_GGUF=${EXTRA_QWEN_V4_GGUF:-$ART/gguf/snitch-0.6b-v4.gguf}
mkdir -p "$ART/logs"

stop() {
  for port in 8001 8002 8003 8004 8005 8006 8007 8008 8009; do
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
if [ "${1:-start}" = extra ]; then
  start "$EXTRA_LFM_GGUF" 8003 lfm350m-e2
  start "$EXTRA_LFM_BASE_GGUF" 8004 lfm350m-base
  start "$EXTRA_QWEN_GGUF" 8005 qwen0.6b-e2
  start "$EXTRA_LFM_V3_GGUF" 8006 lfm350m-v3
  start "$EXTRA_QWEN_V3_GGUF" 8007 qwen0.6b-v3
  start "$EXTRA_LFM_V4_GGUF" 8008 lfm350m-v4
  start "$EXTRA_QWEN_V4_GGUF" 8009 qwen0.6b-v4
fi
