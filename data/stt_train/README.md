# data/stt_train: STT-noised training rows

Training sentences spoken by macOS `say`, sent through the same 8 kHz mu-law phone line as the
benchmark, and transcribed by faster-whisper base.en int8 (the live-path STT). Labels are copied
from the source sentence. Built by the benchmark agent with `eval/stt_train.py`; the coordinator
hands them to the model agent (docs/CONTRACT.md, "Isolation").

Safe to train on:
- **No benchmark content.** Every source sentence is checked against the benchmark (turns, STT
  transcripts and call scripts): Jaccard >= 0.5 or a shared 6-word sequence drops it.
- **Different voices.** Training audio never uses a benchmark voice (speaker-disjoint), so the
  benchmark's stt split stays a fair test of unseen speakers.
- **Readable labels.** Variants whose word error rate is above 0.5 are dropped: whisper lost too
  much for the source labels to still be true.

## Files
| file | source | rows |
|---|---|---|
| `seeds_fbca781.jsonl` | `data/train.jsonl` at commit fbca781 (model agent: 62 seeds, relabelled to the contract), 6 voices each | 315 kept of 372 (57 dropped, WER > 0.5); all 62 sentences covered; mean WER 0.22 |

Every row carries `stt.wer`: filter tighter (e.g. `wer <= 0.4`) if the noisiest rows hurt training.

Row format (contract style, like `data/train.jsonl`):
`{"key", "input": <whisper transcript, lowercased>, "labels": [...], "split": "train", "source": "stt_aug",
"kind", "source_input": <the clean sentence>, "source_origin", "stt": {"voice", "rate_wpm", "snr_db", "wer"}}`.
Lines with `"dropped": true` are garbled variants kept only so a rerun can resume; skip them.

## Make more
```bash
.venv/bin/python -m eval.stt_train path/to/generated_train.jsonl --name distil_train_r1 --variants 4
```
Accepts contract rows, `{"input", "output": {"tactics"}}`, `{"question", "answer"}` or Distil
`{"messages": [...]}`. About 1 s of CPU per variant (whisper capped at 4 threads): 1,500 sentences
x 4 voices is about 1.7 hours, resumable.
