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
| `v2_part01.jsonl` ... `v2_part07.jsonl` | model agent's v2 train set (3,088 rows, contract format, generated under CONTRACT.md 85a61f9), 500 source lines per shard, 2 voices each, content WER <= 0.4 | see the table below |

v2 isolation: every source row that hits the benchmark's hashed 6-word blocklist (`eval/leak_guard.py`) or has
Jaccard >= 0.5 with a benchmark turn is dropped before speaking (328 rows: 304 by a shared 6-word run only,
24 by Jaccard), plus 2 duplicates; 2,758 sentences are spoken. The guard includes the stt_ft transcripts since bfae20c, which blocked 2 more lines (381, 802). The WER cut is content WER (fillers such as
um/uh removed from both sides); rows carry `wer` and `wer_content`, and `source_line` points into the source.

| shard | source lines | sentences | rows kept | garbled dropped | mean WER (content) |
|---|---|---|---|---|---|
| 01 | 1-500 | 448 (52 dropped for the benchmark) | 519 | 377 | 0.231 (0.227) |
| 02 | 501-1000 | 456 (44 dropped for the benchmark) | 526 | 386 | 0.236 (0.232) |
| 03 | 1001-1500 | 442 (57 dropped for the benchmark, 1 duplicate) | 506 | 378 | 0.238 (0.235) |
| 04 | 1501-2000 | 443 (57 dropped for the benchmark) | 491 | 395 | 0.236 (0.232) |
| 05 | 2001-2500 | 440 (60 dropped for the benchmark) | 485 | 395 | 0.244 (0.240) |
| 06 | 2501-3000 | 454 (45 dropped for the benchmark, 1 duplicate) | 523 | 385 | 0.235 (0.232) |
| 07 | 3001-3088 | 75 (13 dropped for the benchmark) | 99 | 51 | 0.243 (0.237) |
| **all** | 1-3088 | 2,758 spoken (328 dropped for the benchmark, 2 duplicates) | **3,149** | 2,367 | 0.237 |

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
