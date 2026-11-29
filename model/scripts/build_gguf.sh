#!/usr/bin/env bash
# Turn a trained distil SLM into a quantized GGUF for llama-server (distil-hackathon,
# "Run it on the laptop"). Q8_0 under 1B, Q4_K_M otherwise.
#
#   bash model/scripts/build_gguf.sh <slm-id> <student: LFM2.5-350M|Qwen3-0.6B|Qwen3-1.7B> <name>
#
# Writes model/artifacts/gguf/<name>.gguf (gitignored). Needs model/artifacts/base/<student>
# (Hugging Face weights) and llama.cpp-src (convert_hf_to_gguf.py, build/bin/llama-quantize).
set -euo pipefail
# Heavy on RAM and CPU: run one build at a time, with few threads, so other sessions stay responsive.
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-4}
cd "$(dirname "$0")/../.."
slm=$1 student=$2 name=$3
A=model/artifacts
work=$A/slm/$name
mkdir -p "$work" "$A/gguf"
[ -f "$work/model.tar" ] || distil slm download --destination "$work" "$slm"
tar -xf "$work/model.tar" -C "$work"
adapter=$(dirname "$(find "$work" -name adapter_config.json | head -1)")
.venv/bin/python model/scripts/merge.py "$adapter" "$A/base/$student" "$work/merged"
.venv/bin/python llama.cpp-src/convert_hf_to_gguf.py "$work/merged" --outfile "$work/f16.gguf" --outtype f16 > "$work/convert.log" 2>&1
case "$student" in *350M*|*0.6B*|*0.8B*) quant=Q8_0 ;; *) quant=Q4_K_M ;; esac
llama.cpp-src/build/bin/llama-quantize "$work/f16.gguf" "$A/gguf/$name.gguf" "$quant" "$OMP_NUM_THREADS" > "$work/quantize.log" 2>&1
rm -rf "$work/merged" "$work/f16.gguf"
ls -la "$A/gguf/$name.gguf"
