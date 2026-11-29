"""Merge a distil LoRA adapter into its base model, for GGUF conversion.

    .venv/bin/python model/scripts/merge.py <adapter-dir> <base-model-dir> <out-dir>

<adapter-dir> is model-adapter/ from the extracted model.tar; <base-model-dir> the student's
Hugging Face weights (model/artifacts/base/<student>).
"""
from __future__ import annotations

import sys

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


def main() -> None:
    adapter, base, out = sys.argv[1:4]
    model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.bfloat16)
    model = PeftModel.from_pretrained(model, adapter)
    model = model.merge_and_unload()
    model.save_pretrained(out, safe_serialization=True)
    AutoTokenizer.from_pretrained(base).save_pretrained(out)
    print(f"merged {adapter} into {base} -> {out}")


if __name__ == "__main__":
    main()
