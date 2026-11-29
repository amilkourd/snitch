# stt/: whisper for dirty phone calls

The STT agent's folder: a whisper fine-tuned for phone-call audio (8 kHz band, G.711, packet loss,
noise, accented callers), trained on Modal, converted for faster-whisper, and the held-out eval
that decides whether the live path uses it. Results and every run: [RUNLOG.md](RUNLOG.md).

## On the phone (round 2: the phone replaces the laptop)

whisper.cpp runs the same files on iPhone and Android (`ggml-*.bin`, quantized q5_0). On iPhone, put the
Core ML encoder next to it (`ggml-<run>-encoder.mlmodelc`, whisper.cpp built with `WHISPER_COREML=1`) so the
encoder runs on the Neural Engine.

| phone | model | files | size |
|---|---|---|---|
| iPhone | ft-small-v4 | `ggml-ft-small-v4-q5_0.bin` + `ggml-ft-small-v4-encoder.mlmodelc` | 175 MB + 168 MB |
| Android | ft-base-v5 | `ggml-ft-base-v5-q5_0.bin` | 55 MB |

Get them (gitignored, also on the Modal Volume `snitch-stt` at `/runs/<run>/phone/`):

```bash
mkdir -p stt/models/phone/_dl && stt/.venv/bin/modal volume get snitch-stt /runs/ft-small-v4/phone stt/models/phone/_dl/
```

Compile the Core ML package on a Mac:

```bash
xcrun coremlc compile coreml-encoder-ft-small-v4.mlpackage . && mv coreml-encoder-ft-small-v4.mlmodelc ggml-ft-small-v4-encoder.mlmodelc
```

Decode like the eval: greedy (`best_of 1`), temperature 0, no fallback, no timestamps, language `en`.
Score a phone build on the laptop with `stt/eval_whispercpp.py` (whisper.cpp v1.9.6 built under
`stt/data/tools/whisper.cpp`).

## Switch the live model (laptop path, round 1)

The live path (`server/stt.py`) reads `WHISPER_MODEL`: a faster-whisper name (`base.en`, the
default) or a path to a CTranslate2 model directory. Recommended: `ft-small-v4` (round 2; see RUNLOG.md):

```bash
WHISPER_MODEL=$PWD/stt/models/ft-small-v4 .venv/bin/uvicorn server.main:app --port 8000
```

| model | bench WER (phone) | codes right | per turn, CPU int8 | per turn, MPS float16 |
|---|---|---|---|---|
| base.en (stock) | 0.137 | 85 % | 0.24 s | 0.05 s |
| ft-base-v3 | 0.086 | 93 % | 0.24 s | 0.05 s |
| ft-small-v1 | 0.045 | 100 % | 0.84 s | 0.11 s |
| ft-small-v4 (round 2) | 0.038 | 99.2 % | 0.80 s | 0.11 s |

`server/stt.py` runs whisper on the CPU today. On the Apple GPU (`device="mps"`,
`compute_type="float16"`) small.en is 7x faster with the same accuracy, but that needs a device
switch in server/ (functions agent).

`stt/models/` is gitignored. Get a trained model from the Modal Volume (download into an
existing folder, then rename; `volume get` straight to a new path can write a single file):

```bash
mkdir -p stt/models/_dl && stt/.venv/bin/modal volume get snitch-stt /runs/ft-base-v1/ct2-int8 stt/models/_dl/ && mv stt/models/_dl/ct2-int8 stt/models/ft-base-v1 && rmdir stt/models/_dl
```

Use an absolute path in `WHISPER_MODEL` if the server runs from another folder (the models
are not in git, so copy `stt/models/<name>` to the checkout that runs the server).

## Reproduce

```bash
uv venv --python 3.11 stt/.venv && VIRTUAL_ENV=stt/.venv uv pip install -r stt/requirements.txt
```

1. Held-out eval audio (benchmark turns and calls through the benchmark's own channel, clean
   copies, held-out digit codes):

   ```bash
   stt/.venv/bin/python stt/make_eval_sets.py --bench-dir <worktree with data/bench>
   ```

2. Baselines:

   ```bash
   stt/.venv/bin/python stt/eval_wer.py --model base.en --name stock
   stt/.venv/bin/python stt/eval_wer.py --model base.en --name stock+prompt --prompt initial
   ```

3. Training text (9k lines, filtered against every held-out line):

   ```bash
   stt/.venv/bin/python stt/corpus.py --n 9000
   ```

4. Audio:

   ```bash
   nice -n 10 stt/.venv/bin/python stt/render_say.py
   ```

   This renders macOS `say` with English voices and Anna (German). ElevenLabs batches are planned
   by `stt/eleven_plan.py` and generated through the ElevenLabs connector. Each request holds 25
   lines joined by `<break time="1.2s" />`. `stt/eleven_job.py` records each batch so nothing is
   generated twice, then downloads and splits it with `stt/eleven_split.py`.

5. Upload and train on Modal (H100):

   ```bash
   cd stt
   ../stt/.venv/bin/modal volume put snitch-stt data/say /say
   ../stt/.venv/bin/modal volume put snitch-stt data/eleven/seg /eleven/seg
   ../stt/.venv/bin/modal volume put snitch-stt data/eleven/segments.jsonl /eleven/segments.jsonl
   ../stt/.venv/bin/modal run train_modal.py::prep
   ../stt/.venv/bin/modal run train_modal.py::train_run --base openai/whisper-small.en --run ft-small-v1 --lr 1.25e-5 --warmup 150 --eval-every 150
   ../stt/.venv/bin/modal run train_modal.py::compare --models openai/whisper-base.en,ft-small-v1
   ```

   `prep` builds the real-speech training set (LibriSpeech, VoxPopuli) with large-v3
   pseudo-labels, the real-speech eval sets, and a large-v3 QC score for every TTS clip.

6. Convert. `train` already writes `/runs/<run>/ct2-int8`, equivalent to:

   ```bash
   ct2-transformers-converter --model best --output_dir ct2-int8 --quantization int8 --copy_files tokenizer.json preprocessor_config.json
   ```

7. Eval the fine-tuned model:

   ```bash
   stt/.venv/bin/python stt/eval_wer.py --model stt/models/ft-small-v1 --name ft-small-v1
   stt/.venv/bin/python stt/latency.py base.en stt/models/ft-small-v1
   stt/.venv/bin/python stt/report.py stock ft-small-v1
   ```

8. Optional, your own voice:

   ```bash
   stt/.venv/bin/python stt/record.py --speaker you
   stt/.venv/bin/python stt/record.py --build
   ```

## Files

| file | what |
|---|---|
| `bench_channel.py` | frozen copy of the benchmark's say + phone channel (held-out audio must match it) |
| `channel.py` | the training channel: a randomized superset (codecs, packet loss, noise types, band edges, clipping, reverb, echo, AGC) |
| `make_eval_sets.py` | renders the held-out eval audio |
| `eval_wer.py` | normalized WER, digit-code accuracy, CPU latency |
| `corpus.py` | training text (spoken form + whisper-style target), held-out filter |
| `voice_check.py` | screens `say` voices for intelligibility |
| `render_say.py` | `say` audio for the corpus |
| `eleven_plan.py`, `eleven_job.py`, `eleven_split.py`, `eleven_voices.json` | ElevenLabs batches, bookkeeping, splitting, voice split (train vs eval) |
| `eleven_eval_lines.txt` | hand-written held-out lines for the ElevenLabs eval voices |
| `train_modal.py` | Modal: real-speech prep, TTS QC, training, CTranslate2 conversion |
| `record.py` | record and build the real-voice eval |
| `latency.py`, `report.py`, `report_round2.py` | per-turn latency (CPU and MPS), markdown tables from `results/` |
| `critical.py` | critical-word recall (scam-deciding words and numbers) and confusions |
| `phonecodecs.py` | AMR-NB / GSM-FR / Opus through ctypes, for the round-2 mobile channel |
| `corpus_v2.py`, `corpus_v3.py` | round-2 text: critical-word templates; diverse caller turns (large-v3 targets) |
| `eleven_plan2.py`, `eleven_voices_v2.json`, `make_dev.py`, `dev_confusions.py` | round-2 ElevenLabs batches, dev set, confusion hunting |
| `eval_whispercpp.py` | scores a whisper.cpp phone build (q5_0 + Core ML, or CPU only) |
| `results/*.json` | metrics per eval run (no text) |

## Rules this folder keeps

- No benchmark text in training. Every training line is checked against `data/bench/`,
  `data/test.jsonl` and `data/calls/` by exact match and shared 6-word runs. The benchmark
  voices are never used for training audio. Benchmark lines are never sent to ElevenLabs.
- Audio, transcripts and models stay in gitignored `stt/data/` and `stt/models/`. Committed results
  hold metrics only.
- Local CPU work runs with at most 4 threads.
