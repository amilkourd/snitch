"""Fine-tune whisper (base.en / small.en) for dirty phone-call audio on a Modal H100.

Data on the Modal Volume `snitch-stt` (mounted at /vol):
  /vol/say/      macOS `say` renders of stt/corpus.py lines (clean 16 kHz, npz shards + jsonl)
  /vol/eleven/   ElevenLabs renders of a subset of the same lines (train voices only)
  /vol/real/     real human speech, built here by prep_real(): LibriSpeech train-clean-100 and
                 VoxPopuli English (many non-native European speakers), labelled with
                 whisper-large-v3 pseudo-labels (whisper's own casing, punctuation and numbers)
                 and kept only where the pseudo-label agrees with the human transcript
  /vol/qc/       whisper-large-v3 WER of every TTS clip vs its target (drops garbled renders)
  /vol/evalsets/ real-speech eval sets for stt/eval_wer.py (LibriSpeech test-clean, accented
                 VoxPopuli, EdAcc German L1), built by prep_eval()
  /vol/runs/<run>/  checkpoints, metrics, and ct2-int8/ (the faster-whisper model)

Every training example goes through stt/channel.py on the fly (a new random phone line each time).

    modal volume put snitch-stt stt/data/say /say           # upload (see stt/README.md)
    modal run stt/train_modal.py::prep                     # real speech + eval sets + TTS QC
    modal run stt/train_modal.py::train_run --base openai/whisper-base.en --run ft-base-v1
    modal volume get snitch-stt /runs/ft-base-v1/ct2-int8 stt/models/ft-base-v1
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import modal

APP = "snitch-stt"
app = modal.App(APP)
vol = modal.Volume.from_name("snitch-stt", create_if_missing=True)
hf_vol = modal.Volume.from_name("snitch-stt-hf", create_if_missing=True)
HERE = Path(__file__).resolve().parent

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libsndfile1", "libopencore-amrnb0", "libgsm1", "libopus0")  # mobile codecs (phonecodecs.py)
    .pip_install(
        "torch==2.5.1", "transformers==4.46.3", "accelerate==1.1.1", "numpy==1.26.4", "scipy==1.14.1",
        "soundfile==0.12.1", "pyarrow==18.1.0", "httpx==0.27.2", "whisper-normalizer==1.0.1",
        "sentencepiece==0.2.0",
    )
    .env({"HF_HOME": "/hf", "TOKENIZERS_PARALLELISM": "false"})
    .add_local_file(HERE / "channel.py", "/root/channel.py")
    .add_local_file(HERE / "phonecodecs.py", "/root/phonecodecs.py")
    .add_local_file(HERE / "critical.py", "/root/critical.py")
)

# CTranslate2 conversion runs in its own CPU image: the ctranslate2 4.5 wheel cannot load in
# Modal's sandbox ("cannot enable executable stack"); 4.9.1 matches the laptop's faster-whisper.
ct2_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install("torch==2.5.1", index_url="https://download.pytorch.org/whl/cpu")
    .pip_install("ctranslate2==4.9.1", "transformers==4.57.1", "numpy==1.26.4", "sentencepiece==0.2.0")
)

# Phone export: whisper.cpp ggml (iPhone + Android) and a Core ML encoder (iPhone).
WHISPER_CPP_TAG = "v1.9.6"
OPENAI_WHISPER_TAG = "v20250625"
phone_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "cmake", "build-essential")
    .pip_install("torch==2.5.1", index_url="https://download.pytorch.org/whl/cpu")
    .pip_install("transformers==4.46.3", "numpy==1.26.4", "sentencepiece==0.2.0", "huggingface_hub==0.26.5",
                 "coremltools==8.1", "openai-whisper==20250625")
    .pip_install("ane_transformers==0.1.3", extra_options="--no-deps")  # pins torch<=1.11; only LayerNormANE is used
    .run_commands(
        f"git clone --depth 1 --branch {WHISPER_CPP_TAG} https://github.com/ggml-org/whisper.cpp /opt/whisper.cpp",
        "cmake -S /opt/whisper.cpp -B /opt/whisper.cpp/build -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_TESTS=OFF",
        "cmake --build /opt/whisper.cpp/build -j 8",
        f"git clone --depth 1 --branch {OPENAI_WHISPER_TAG} https://github.com/openai/whisper /opt/openai-whisper",
    )
    .env({"HF_HOME": "/hf"})
)

SR = 16000
TEACHER = "openai/whisper-large-v3"


# ------------------------------------------------------------------------------- helpers

def _normalizer():
    from whisper_normalizer.english import EnglishTextNormalizer
    n = EnglishTextNormalizer()
    run = re.compile(r"\b\d(?: \d)+\b")
    return lambda s: run.sub(lambda m: m.group(0).replace(" ", ""), n(s))


def _edits(r: list[str], h: list[str]) -> int:
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)]


def _wer(norm, ref: str, hyp: str) -> float:
    r, h = norm(ref).split(), norm(hyp).split()
    return _edits(r, h) / max(1, len(r))


def _parquet(dataset: str, config: str, split: str, idx: int) -> Path:
    """Download one auto-converted parquet shard of a HF dataset (cached on the hf volume)."""
    import httpx
    dst = Path("/hf/parquet") / dataset.replace("/", "__") / config / split / f"{idx}.parquet"
    if dst.exists() and dst.stat().st_size > 0:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/api/datasets/{dataset}/parquet/{config}/{split}/{idx}.parquet"
    tmp = dst.with_suffix(".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(60, read=600)) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    tmp.rename(dst)
    hf_vol.commit()
    return dst


def _decode(audio_struct: dict):
    import io

    import numpy as np
    import soundfile as sf
    from scipy import signal
    data, sr = sf.read(io.BytesIO(audio_struct["bytes"]), dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    if sr != SR:
        g = np.gcd(sr, SR)
        data = signal.resample_poly(data, SR // g, sr // g).astype("float32")
    return data


def _rows(path: Path, columns: list[str]):
    import pyarrow.parquet as pq
    pf = pq.ParquetFile(path)
    for batch in pf.iter_batches(batch_size=256, columns=columns):
        yield from batch.to_pylist()


def _save_shards(items: list[dict], audio: dict, out: Path, prefix: str, shard: int = 1000) -> None:
    import numpy as np
    out.mkdir(parents=True, exist_ok=True)
    lines = []
    for s in range(0, len(items), shard):
        chunk = items[s:s + shard]
        name = f"{prefix}_{s // shard:02d}"
        np.savez(out / f"{name}.npz", **{it["key"]: (audio[it["key"]] * 32767).clip(-32768, 32767).astype("int16")
                                         for it in chunk})
        for it in chunk:
            lines.append(json.dumps({**it, "shard": name}, ensure_ascii=False))
    (out / f"{prefix}.jsonl").write_text("\n".join(lines) + "\n")


def _teacher():
    import torch
    from transformers import pipeline
    return pipeline("automatic-speech-recognition", model=TEACHER, torch_dtype=torch.float16, device="cuda:0")


def _transcribe(pipe, arrays: list, bs: int = 32) -> list[str]:
    out = pipe([{"raw": a, "sampling_rate": SR} for a in arrays], batch_size=bs,
               generate_kwargs={"language": "en", "task": "transcribe"}, return_timestamps=False)
    return [o["text"].strip() for o in out]


# ------------------------------------------------------------------------------- data prep

@app.function(image=image, gpu="H100", cpu=16, memory=65536, timeout=4 * 3600,
              volumes={"/vol": vol, "/hf": hf_vol})
def prep_real(libri_shards: int = 3, vox_shards: int = 1, max_wer: float = 0.15) -> dict:
    """Real speech for training: decode, keep 1-15 s, pseudo-label with large-v3, filter by WER."""
    norm = _normalizer()
    pipe = _teacher()
    stats = {}
    for name, dataset, config, split, n_shards, text_col, cols in [
        ("libri", "openslr/librispeech_asr", "all", "train.clean.100", libri_shards, "text",
         ["id", "audio", "text", "speaker_id"]),
        ("vox", "facebook/voxpopuli", "en", "train", vox_shards, "raw_text",
         ["audio_id", "audio", "raw_text", "normalized_text", "speaker_id"]),
    ]:
        items, audio = [], {}
        for idx in range(n_shards):
            p = _parquet(dataset, config, split, idx)
            for row in _rows(p, cols):
                ref = (row.get(text_col) or "").strip()
                if not ref:
                    continue
                a = _decode(row["audio"])
                if not 1.0 <= len(a) / SR <= 15.0:
                    continue
                key = f"{name}_{row.get('id') or row.get('audio_id')}"
                audio[key] = a
                items.append({"key": key, "ref": ref, "speaker": str(row.get("speaker_id")), "source": name,
                              "dur_s": round(len(a) / SR, 2)})
        t0 = time.time()
        hyps = []
        for s in range(0, len(items), 512):
            hyps += _transcribe(pipe, [audio[it["key"]] for it in items[s:s + 512]])
        kept = []
        for it, h in zip(items, hyps):
            w = _wer(norm, it["ref"], h)
            if w <= max_wer and h:
                kept.append({**it, "text": h, "teacher_wer": round(w, 3)})
        kept_audio = {it["key"]: audio[it["key"]] for it in kept}
        _save_shards(kept, kept_audio, Path("/vol/real"), name)
        vol.commit()
        stats[name] = {"decoded": len(items), "kept": len(kept), "hours": round(sum(i["dur_s"] for i in kept) / 3600, 2),
                       "label_s": round(time.time() - t0)}
        print(name, stats[name], flush=True)
    (Path("/vol/real") / "stats.json").write_text(json.dumps(stats, indent=1))
    vol.commit()
    return stats


@app.function(image=image, cpu=8, memory=32768, timeout=3 * 3600, volumes={"/vol": vol, "/hf": hf_vol})
def prep_eval(n: int = 200) -> dict:
    """Held-out real-speech eval sets in stt/eval_wer.py's format (id, ref + int16 npz)."""
    import random

    import numpy as np
    out = Path("/vol/evalsets")
    out.mkdir(parents=True, exist_ok=True)
    stats = {}

    def save(name: str, rows: list[dict], audio: dict) -> None:
        np.savez_compressed(out / f"{name}.npz", **{r["id"]: (audio[r["id"]] * 32767).clip(-32768, 32767).astype("int16")
                                                     for r in rows})
        (out / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        stats[name] = len(rows)
        vol.commit()

    # LibriSpeech test-clean: general clean English
    rows, audio = [], {}
    for row in _rows(_parquet("openslr/librispeech_asr", "all", "test.clean", 0), ["id", "audio", "text"]):
        a = _decode(row["audio"])
        if 1.5 <= len(a) / SR <= 15:
            rows.append({"id": f"lc_{row['id']}", "ref": row["text"].lower(), "kind": "librispeech"})
            audio[rows[-1]["id"]] = a
    random.Random(0).shuffle(rows)
    save("libri_clean", rows[:n], audio)

    # VoxPopuli accented English (non-native speakers in the European Parliament)
    rows, audio, accents = [], {}, {}
    for idx in range(2):
        for row in _rows(_parquet("facebook/voxpopuli", "en_accented", "test", idx),
                         ["audio_id", "audio", "raw_text", "normalized_text", "accent"]):
            acc = str(row.get("accent"))
            accents[acc] = accents.get(acc, 0) + 1
            ref = (row.get("normalized_text") or row.get("raw_text") or "").strip()
            if not ref:
                continue
            a = _decode(row["audio"])
            if 1.5 <= len(a) / SR <= 15:
                rows.append({"id": f"va_{row['audio_id']}", "ref": ref, "kind": "voxpopuli_accented", "accent": acc})
                audio[rows[-1]["id"]] = a
    random.Random(0).shuffle(rows)
    de = [r for r in rows if r["accent"].lower() in ("de", "en_de", "german")]
    save("vox_accented", rows[:n], audio)
    if de:
        save("vox_german", de[:n], audio)
    stats["vox_accents"] = accents

    # EdAcc (conversational, many L1s): German L1 speakers
    rows, audio, l1s = [], {}, {}
    for idx in range(10):
        for row in _rows(_parquet("edinburghcstr/edacc", "default", "test", idx), ["audio", "text", "l1", "accent", "speaker"]):
            l1 = str(row.get("l1"))
            l1s[l1] = l1s.get(l1, 0) + 1
            if "german" not in l1.lower():
                continue
            ref = re.sub(r"<[^>]*>", " ", row.get("text") or "").strip()
            ref = " ".join(ref.split())
            if len(ref.split()) < 3:
                continue
            a = _decode(row["audio"])
            if 1.5 <= len(a) / SR <= 15:
                rows.append({"id": f"ed_{len(rows):04d}", "ref": ref, "kind": "edacc_german", "speaker": row.get("speaker")})
                audio[rows[-1]["id"]] = a
        if len(rows) >= 3 * n:
            break
    random.Random(0).shuffle(rows)
    save("edacc_german", rows[:n], audio)
    stats["edacc_l1"] = l1s
    (out / "stats.json").write_text(json.dumps(stats, indent=1))
    vol.commit()
    return stats


@app.function(image=image, gpu="H100", cpu=8, memory=65536, timeout=3 * 3600, volumes={"/vol": vol, "/hf": hf_vol})
def qc_tts() -> dict:
    """large-v3 WER of every clean TTS clip against its target text -> /vol/qc/<source>.jsonl."""
    import numpy as np
    norm = _normalizer()
    pipe = _teacher()
    out = Path("/vol/qc")
    out.mkdir(parents=True, exist_ok=True)
    stats = {}
    for source, paths in [("say", sorted(Path("/vol/say").glob("shard_*.jsonl")) + sorted(Path("/vol/say_v2").glob("v2_shard_*.jsonl"))
                           + sorted(Path("/vol/say_v3").glob("v3_shard_*.jsonl"))),
                          ("eleven", [Path("/vol/eleven/segments.jsonl")])]:
        paths = [p for p in paths if p.exists()]
        if not paths:
            continue
        man = [json.loads(l) for p in paths for l in p.read_text().splitlines() if l.strip()]
        old = {}
        if (out / f"{source}.jsonl").exists():
            old = {j["key"]: j for j in map(json.loads, (out / f"{source}.jsonl").read_text().splitlines()) if j}
        man = [r for r in man if _item_key(r, source) not in old]
        res = list(old.values())
        for group in _group_by_shard(man, source):
            shard_path, rows = group
            with np.load(shard_path) as z:
                arrays = [z[_audio_key(r, source)].astype("float32") / 32768 for r in rows]
            hyps = _transcribe(pipe, arrays)
            for r, h in zip(rows, hyps):
                res.append({"key": _item_key(r, source), "wer": round(_wer(norm, r["text"], h), 3), "hyp": h})
        (out / f"{source}.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in res))
        w = np.array([x["wer"] for x in res])
        stats[source] = {"n": len(res), "mean_wer": round(float(w.mean()), 3),
                         "over_0.3": int((w > 0.3).sum()), "over_0.5": int((w > 0.5).sum())}
        print(source, stats[source], flush=True)
    vol.commit()
    return stats


def _audio_key(r: dict, source: str) -> str:
    return r["id"] if source == "say" else str(r["idx"])


def _item_key(r: dict, source: str) -> str:
    return f"say:{r['id']}" if source == "say" else f"eleven:{r['key']}:{r['idx']}"


def _group_by_shard(man: list[dict], source: str):
    groups: dict[str, list[dict]] = {}
    for r in man:
        if source == "say":
            d = r.get("dir") or ("/vol/say_v2" if r["shard"].startswith("v2_") else
                                 "/vol/say_v3" if r["shard"].startswith("v3_") else "/vol/say")
            p = f"{d}/{r['shard']}.npz"
        else:
            p = f"/vol/eleven/seg/{r['key']}.npz"
        groups.setdefault(p, []).append(r)
    return list(groups.items())


@app.local_entrypoint()
def prep(real: bool = True, evalsets: bool = True, qc: bool = True):
    calls = []
    if real:
        calls.append(("real", prep_real.spawn()))
    if evalsets:
        calls.append(("eval", prep_eval.spawn()))
    if qc:
        calls.append(("qc", qc_tts.spawn()))
    for name, c in calls:
        print(name, json.dumps(c.get(), indent=1))


# ------------------------------------------------------------------------------- training

@app.function(image=image, gpu="H100", cpu=24, memory=131072, timeout=6 * 3600,
              volumes={"/vol": vol, "/hf": hf_vol})
def train(base: str = "openai/whisper-base.en", run: str = "ft-base-v1", epochs: float = 3.0,
          lr: float = 2.5e-5, batch: int = 64, eleven_rep: int = 2, real_frac: float = 1.0,
          say_max_wer: float = 0.4, eleven_max_wer: float = 0.3, warmup: int = 300,
          eval_every: int = 300, seed: int = 17, max_steps: int = 0, val_max: int = 700,
          tts_clean: float = 0.12, real_clean: float = 0.12, channel_version: int = 1,
          say_dirs: str = "/vol/say", init_from: str = "", phone_export: bool = False) -> dict:
    import random
    import shutil
    import subprocess
    import sys

    import numpy as np
    import torch
    from transformers import (Seq2SeqTrainer, Seq2SeqTrainingArguments, WhisperFeatureExtractor,
                              WhisperForConditionalGeneration, WhisperTokenizerFast)

    sys.path.insert(0, "/root")
    from channel import degrade

    t_start = time.time()
    rng = random.Random(seed)
    norm = _normalizer()
    run_dir = Path("/vol/runs") / run
    run_dir.mkdir(parents=True, exist_ok=True)

    # ---- load all clean audio + targets
    audio: dict[str, np.ndarray] = {}
    items: list[dict] = []
    qc, qc_hyp = {}, {}
    for src in ("say", "eleven"):
        p = Path(f"/vol/qc/{src}.jsonl")
        if p.exists():
            for j in map(json.loads, p.read_text().splitlines()):
                qc[j["key"]], qc_hyp[j["key"]] = j["wer"], j.get("hyp", "")
    dropped = {"say": 0, "eleven": 0}
    say_man = [json.loads(l) for d in say_dirs.split(",") for jl in sorted(Path(d).glob("*shard_*.jsonl"))
               for l in jl.read_text().splitlines() if l.strip()]
    for r in say_man:
        r.setdefault("dir", "/vol/say_v2" if r["shard"].startswith("v2_") else
                     "/vol/say_v3" if r["shard"].startswith("v3_") else "/vol/say")
    for shard, rows in _group_by_shard(say_man, "say"):
        with np.load(shard) as z:
            for r in rows:
                k = _item_key(r, "say")
                pseudo = r["shard"].startswith("v3_")  # lowercase source text: train on large-v3's transcript
                if (qc.get(k, 1.0 if pseudo else 0.0) > (0.15 if pseudo else say_max_wer)
                        or (pseudo and not qc_hyp.get(k))):
                    dropped["say"] += 1
                    continue
                audio[k] = z[r["id"]]
                items.append({"key": k, "text": qc_hyp[k] if pseudo else r["text"], "source": "say",
                              "line": r["id"].rstrip("b")})
    el_path = Path("/vol/eleven/segments.jsonl")
    if el_path.exists():
        el_man = [json.loads(l) for l in el_path.read_text().splitlines() if l.strip()]
        el_man = [r for r in el_man if r["split"] == "train"]
        for shard, rows in _group_by_shard(el_man, "eleven"):
            with np.load(shard) as z:
                for r in rows:
                    k = _item_key(r, "eleven")
                    if qc.get(k, 0.0) > eleven_max_wer:
                        dropped["eleven"] += 1
                        continue
                    audio[k] = z[str(r["idx"])]
                    items.append({"key": k, "text": r["text"], "source": "eleven", "line": r["line_id"]})
    for jl in sorted(Path("/vol/real").glob("*.jsonl")):
        rows = [json.loads(l) for l in jl.read_text().splitlines() if l.strip()]
        if real_frac < 1.0:
            rows = rows[: int(len(rows) * real_frac)]
        for shard, rr in _group(rows):
            with np.load(f"/vol/real/{shard}.npz") as z:
                for r in rr:
                    audio[r["key"]] = z[r["key"]]
                    items.append({"key": r["key"], "text": r["text"], "source": r["source"], "line": r["key"]})

    # ---- validation split: held-out lines (both takes / all voices of a line go together)
    lines = sorted({it["line"] for it in items})
    rng.shuffle(lines)
    val_lines = set(lines[: max(300, len(lines) // 40)])
    train_items = [it for it in items if it["line"] not in val_lines]
    val_items = [it for it in items if it["line"] in val_lines]
    rng.shuffle(val_items)
    val_items = val_items[:val_max]
    train_items = train_items + [it for it in train_items if it["source"] == "eleven"] * (eleven_rep - 1)
    counts = {s: sum(1 for it in train_items if it["source"] == s) for s in ("say", "eleven", "libri", "vox")}
    print("train items", counts, "val", len(val_items), "dropped by QC", dropped, flush=True)

    fe = WhisperFeatureExtractor.from_pretrained(base)
    tok = WhisperTokenizerFast.from_pretrained(base)
    model = WhisperForConditionalGeneration.from_pretrained(f"/vol/runs/{init_from}/best" if init_from else base)
    model.config.apply_spec_augment = True
    model.config.mask_time_prob = 0.05
    model.config.mask_feature_prob = 0.05
    model.config.mask_feature_length = 10
    model.config.dropout = 0.05
    model.generation_config.forced_decoder_ids = None
    model.config.forced_decoder_ids = None

    pool_keys = rng.sample([it["key"] for it in items], min(800, len(items)))
    pool = [audio[k] for k in pool_keys]

    class SpeechSet(torch.utils.data.Dataset):
        def __init__(self, rows: list[dict], train_mode: bool):
            self.rows, self.train_mode = rows, train_mode

        def __len__(self) -> int:
            return len(self.rows)

        def __getitem__(self, i: int) -> dict:
            it = self.rows[i]
            a = audio[it["key"]].astype(np.float32) / 32768.0
            r = np.random.default_rng() if self.train_mode else np.random.default_rng(1000 + i)
            clean_p = real_clean if it["source"] in ("libri", "vox") else tts_clean
            a = degrade(a, r, pool, clean_prob=clean_p if self.train_mode else 0.12,
                        version=channel_version)[: 30 * SR]
            feats = fe(a, sampling_rate=SR, return_tensors="np").input_features[0]
            return {"input_features": feats, "labels": tok(it["text"]).input_ids}

    start_id = model.config.decoder_start_token_id

    def collate(batch: list[dict]) -> dict:
        feats = torch.tensor(np.stack([b["input_features"] for b in batch]))
        lab = tok.pad({"input_ids": [b["labels"] for b in batch]}, return_tensors="pt")
        labels = lab["input_ids"].masked_fill(lab["attention_mask"].ne(1), -100)
        if (labels[:, 0] == start_id).all():
            labels = labels[:, 1:]
        return {"input_features": feats, "labels": labels}

    def metrics(pred) -> dict:
        p, l = pred.predictions, pred.label_ids
        p = np.where(p != -100, p, tok.pad_token_id)
        l = np.where(l != -100, l, tok.pad_token_id)
        hyp = tok.batch_decode(p, skip_special_tokens=True)
        ref = tok.batch_decode(l, skip_special_tokens=True)
        e = n = 0
        for r_, h_ in zip(ref, hyp):
            rr, hh = norm(r_).split(), norm(h_).split()
            e += _edits(rr, hh)
            n += len(rr)
        return {"wer": e / max(1, n)}

    steps = max_steps or int(epochs * len(train_items) / batch)
    args = Seq2SeqTrainingArguments(
        output_dir=str(run_dir / "ckpt"), per_device_train_batch_size=batch, per_device_eval_batch_size=64,
        learning_rate=lr, warmup_steps=warmup, max_steps=steps, lr_scheduler_type="linear", weight_decay=0.01,
        bf16=True, eval_strategy="steps", eval_steps=eval_every, save_strategy="steps", save_steps=eval_every,
        save_total_limit=2, load_best_model_at_end=True, metric_for_best_model="wer", greater_is_better=False,
        predict_with_generate=True, generation_max_length=160, generation_num_beams=1, logging_steps=25,
        dataloader_num_workers=20, dataloader_persistent_workers=True, report_to="none",
        remove_unused_columns=False, seed=seed,
    )
    trainer = Seq2SeqTrainer(model=model, args=args, train_dataset=SpeechSet(train_items, True),
                             eval_dataset=SpeechSet(val_items, False), data_collator=collate,
                             compute_metrics=metrics)
    base_eval = trainer.evaluate()
    print("base model on val:", base_eval, flush=True)
    trainer.train()
    final_eval = trainer.evaluate()
    best = run_dir / "best"
    if best.exists():
        shutil.rmtree(best)
    trainer.save_model(str(best))
    tok.save_pretrained(str(best))
    fe.save_pretrained(str(best))
    shutil.rmtree(run_dir / "ckpt", ignore_errors=True)
    vol.commit()
    # conversions run remotely too, so a detached run finishes without the laptop
    ct2_path = convert.remote(run)
    phone = export_phone.remote(run, base, True) if phone_export else None
    out = {"run": run, "base": base, "steps": steps, "epochs": epochs, "lr": lr, "batch": batch,
           "tts_clean": tts_clean, "real_clean": real_clean, "eleven_rep": eleven_rep,
           "channel_version": channel_version, "say_dirs": say_dirs, "init_from": init_from,
           "train_counts": counts, "val_n": len(val_items), "qc_dropped": dropped,
           "val_wer_base": base_eval.get("eval_wer"), "val_wer_final": final_eval.get("eval_wer"),
           "log": trainer.state.log_history, "minutes": round((time.time() - t_start) / 60, 1),
           "gpu": torch.cuda.get_device_name(0), "ct2": ct2_path, "phone": phone}
    (run_dir / "metrics.json").write_text(json.dumps(out, indent=1))
    vol.commit()
    return {k: v for k, v in out.items() if k != "log"}


@app.function(image=ct2_image, cpu=8, memory=32768, timeout=1800, volumes={"/vol": vol})
def convert(run: str) -> str:
    """/vol/runs/<run>/best (HF) -> /vol/runs/<run>/ct2-int8 (faster-whisper, int8)."""
    import shutil
    import subprocess
    vol.reload()
    best, ct2 = Path("/vol/runs") / run / "best", Path("/vol/runs") / run / "ct2-int8"
    if ct2.exists():
        shutil.rmtree(ct2)
    subprocess.run(["ct2-transformers-converter", "--model", str(best), "--output_dir", str(ct2),
                    "--quantization", "int8", "--copy_files", "tokenizer.json", "preprocessor_config.json"],
                   check=True)
    vol.commit()
    return str(ct2)


@app.function(image=image, gpu="H100", cpu=8, memory=65536, timeout=3600, volumes={"/vol": vol, "/hf": hf_vol})
def eval_gpu(model_ref: str, sets: list[str]) -> dict:
    """Quick comparison on the GPU (HF fp16, greedy). /vol/heldout/ holds the eval audio, which the
    training function never reads. Final numbers come from stt/eval_wer.py on the laptop (CPU int8)."""
    import numpy as np
    import torch
    from transformers import WhisperFeatureExtractor, WhisperForConditionalGeneration, WhisperTokenizerFast
    vol.reload()
    path = f"/vol/runs/{model_ref}/best" if not model_ref.startswith("openai/") else model_ref
    fe = WhisperFeatureExtractor.from_pretrained(path)
    tok = WhisperTokenizerFast.from_pretrained(path)
    model = WhisperForConditionalGeneration.from_pretrained(path, torch_dtype=torch.float16).cuda().eval()
    norm = _normalizer()
    out = {}
    for name in sets:
        meta = [json.loads(l) for l in Path(f"/vol/heldout/{name}.jsonl").read_text().splitlines() if l.strip()]
        with np.load(f"/vol/heldout/{name}.npz") as z:
            audio = {k: z[k].astype(np.float32) / 32768 for k in z.files}
        e = n = 0
        for s in range(0, len(meta), 32):
            chunk = meta[s:s + 32]
            feats = fe([audio[m["id"]][: 30 * SR] for m in chunk], sampling_rate=SR, return_tensors="pt").input_features
            with torch.no_grad():
                ids = model.generate(feats.cuda().half(), max_new_tokens=200, num_beams=1)
            hyps = tok.batch_decode(ids, skip_special_tokens=True)
            for m, h in zip(chunk, hyps):
                r = norm(m["ref"]).split()
                e += _edits(r, norm(h).split())
                n += len(r)
        out[name] = round(e / max(1, n), 4)
    return out


@app.local_entrypoint()
def compare(models: str = "openai/whisper-base.en,ft-base-v1",
            sets: str = "bench_turns,bench_calls,bench_clean,digits,eleven_eval_phone,vox_german_phone,libri_clean"):
    names, set_list = models.split(","), sets.split(",")
    calls = {m: eval_gpu.spawn(m, set_list) for m in names}
    res = {m: c.get() for m, c in calls.items()}
    print("model".ljust(28) + "".join(s[:14].rjust(15) for s in set_list))
    for m, r in res.items():
        print(m.ljust(28) + "".join(f"{r[s]:15.3f}" for s in set_list))


@app.function(image=image, cpu=4, timeout=600)
def codec_test() -> dict:
    """Each mobile codec on 3 s of speech-like audio: available, runs, output level, time."""
    import sys
    import numpy as np
    sys.path.insert(0, "/root")
    import channel
    import phonecodecs as pc
    rng = np.random.default_rng(0)
    t = np.arange(24000) / 8000
    x = 0.3 * np.sin(2 * np.pi * 220 * t) * (1 + np.sin(2 * np.pi * 3 * t)) / 2 + 0.01 * rng.standard_normal(len(t))
    out = {"available": pc.available()}
    for name, fn in (("amr", pc.amr_nb), ("gsm", pc.gsm_fr), ("opus", pc.opus)):
        t0 = time.time()
        y = fn(x, rng, p_loss=0.03)
        corr = float(np.corrcoef(x[400:-400], y[400:-400])[0, 1]) if np.std(y) > 0 else 0.0
        out[name] = {"ms": round((time.time() - t0) * 1000, 1), "rms_in": round(float(np.std(x)), 4),
                     "rms_out": round(float(np.std(y)), 4), "corr": round(corr, 3), "len_ok": len(y) == len(x)}
    t0 = time.time()
    x16 = (0.3 * rng.standard_normal(48000)).astype("float32")
    for _ in range(20):
        channel.degrade(x16, rng, None, version=2)
    out["degrade_v2_ms"] = round((time.time() - t0) / 20 * 1000, 1)
    return out


@app.function(image=image, cpu=16, memory=32768, timeout=3600, volumes={"/vol": vol})
def dev_phone(variants: int = 2) -> dict:
    """Dev audio (/vol/dev/clean_*.npz) through the round-2 channel, `variants` random phone lines
    per utterance, seeded by id -> /vol/dev/dev_phone.{npz,jsonl}. Dev only: confusion hunting."""
    import sys
    from concurrent.futures import ProcessPoolExecutor

    import numpy as np
    sys.path.insert(0, "/root")
    vol.reload()
    meta, clean = [], {}
    for p in sorted(Path("/vol/dev").glob("clean_*.jsonl")):
        rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
        with np.load(p.with_suffix(".npz")) as z:
            for r in rows:
                clean[r["id"]] = z[r["id"]]
        meta += rows
    pool = [clean[k] for k in list(clean)[:200]]
    jobs = [(m, v) for m in meta for v in range(variants)]
    with ProcessPoolExecutor(14, initializer=_dev_init, initargs=(pool,)) as ex:
        outs = list(ex.map(_dev_one, [(clean[m["id"]], f"{m['id']}:{v}") for m, v in jobs], chunksize=8))
    arrays, out_meta = {}, []
    for (m, v), a in zip(jobs, outs):
        iid = f"{m['id']}_v{v}"
        arrays[iid] = (a * 32767).clip(-32768, 32767).astype("int16")
        out_meta.append({**m, "id": iid})
    np.savez_compressed("/vol/dev/dev_phone.npz", **arrays)
    Path("/vol/dev/dev_phone.jsonl").write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in out_meta))
    vol.commit()
    return {"items": len(out_meta)}


_DEV_POOL: list = []


def _dev_init(pool):
    global _DEV_POOL
    _DEV_POOL = pool


def _dev_one(args):
    import sys
    import zlib

    import numpy as np
    sys.path.insert(0, "/root")
    from channel import degrade
    x, key = args
    rng = np.random.default_rng(zlib.crc32(key.encode()))
    return degrade(x.astype("float32") / 32768, rng, _DEV_POOL, clean_prob=0.0, version=2)


@app.function(image=image, cpu=16, memory=32768, timeout=3600, volumes={"/vol": vol})
def mobile_sets(names: list[str]) -> dict:
    """Held-out clean sets (/vol/heldout/<name>.npz) through the round-2 mobile channel, one fixed
    draw per utterance (seeded by set and id, never tuned) -> /vol/heldout/<name>_mobile.{npz,jsonl}."""
    import sys
    from concurrent.futures import ProcessPoolExecutor

    import numpy as np
    sys.path.insert(0, "/root")
    vol.reload()
    out = {}
    for name in names:
        meta = [json.loads(l) for l in Path(f"/vol/heldout/{name}.jsonl").read_text().splitlines() if l.strip()]
        with np.load(f"/vol/heldout/{name}.npz") as z:
            clean = {m["id"]: z[m["id"]] for m in meta}
        pool = [clean[m["id"]] for m in meta[:150]]
        with ProcessPoolExecutor(14, initializer=_dev_init, initargs=(pool,)) as ex:
            outs = list(ex.map(_dev_one, [(clean[m["id"]], f"mobile:{name}:{m['id']}") for m in meta], chunksize=8))
        stem = name.removesuffix("_clean") if name.endswith("_clean") and name != "libri_clean" else name
        tgt = f"{stem}_mobile"
        np.savez_compressed(f"/vol/heldout/{tgt}.npz",
                            **{m["id"]: (a * 32767).clip(-32768, 32767).astype("int16") for m, a in zip(meta, outs)})
        Path(f"/vol/heldout/{tgt}.jsonl").write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in meta))
        out[tgt] = len(meta)
    vol.commit()
    return out


@app.local_entrypoint()
def make_mobile(names: str = "bench_clean,bench_calls_v2_clean,eleven_eval,libri_clean,vox_german"):
    print(mobile_sets.remote(names.split(",")))


@app.local_entrypoint()
def make_dev_phone():
    print(dev_phone.remote())


@app.local_entrypoint()
def test_codecs():
    print(json.dumps(codec_test.remote(), indent=1))


@app.function(image=phone_image, cpu=8, memory=32768, timeout=3600, volumes={"/vol": vol, "/hf": hf_vol})
def export_phone(run: str, base: str, coreml: bool = True) -> dict:
    """/vol/runs/<run>/best -> /vol/runs/<run>/phone/: ggml-<run>-{f16,q8_0,q5_0}.bin (whisper.cpp, iPhone +
    Android) and coreml-encoder-<run>.mlpackage (whisper.cpp's Core ML encoder for iPhone; compile it on a
    Mac with `xcrun coremlc compile`)."""
    import glob
    import shutil
    import subprocess
    from huggingface_hub import hf_hub_download, snapshot_download
    vol.reload()
    best, out = Path(f"/vol/runs/{run}/best"), Path(f"/vol/runs/{run}/phone")
    if run.startswith("stock") and not best.exists():  # stock reference: the base model, same export
        best = Path(snapshot_download(base, allow_patterns=["*.json", "*.safetensors", "*.txt"]))
    out.mkdir(parents=True, exist_ok=True)
    work = Path("/tmp/model")
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(best, work)
    for f in ("vocab.json", "added_tokens.json"):  # the converter reads the slow-tokenizer files
        if not (work / f).exists():
            shutil.copy(hf_hub_download(base, f), work / f)
    subprocess.run(["python", "/opt/whisper.cpp/models/convert-h5-to-ggml.py", str(work), "/opt/openai-whisper", "/tmp"],
                   check=True)
    f16 = out / f"ggml-{run}-f16.bin"
    shutil.move("/tmp/ggml-model.bin", f16)
    quant = "/opt/whisper.cpp/build/bin/whisper-quantize"  # not parakeet-quantize, which v1.9 also builds
    if not Path(quant).exists():
        quant = next(p for p in glob.glob("/opt/whisper.cpp/build/bin/*quantize*") if "parakeet" not in p)
    sizes = {"f16": f16.stat().st_size}
    for q in ("q8_0", "q5_0"):
        dst = out / f"ggml-{run}-{q}.bin"
        subprocess.run([quant, str(f16), str(dst), q], check=True, capture_output=True)
        sizes[q] = dst.stat().st_size
    if coreml:
        name = "small.en" if "small" in base else "base.en" if "base" in base else "tiny.en"
        subprocess.run(["python", "models/convert-h5-to-coreml.py", "--model-name", name, "--model-path", str(work),
                        "--encoder-only", "True", "--quantize", "True"], check=True, cwd="/opt/whisper.cpp")
        src = Path(f"/opt/whisper.cpp/models/coreml-encoder-{name}.mlpackage")
        dst = out / f"coreml-encoder-{run}.mlpackage"
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst)
        sizes["coreml_encoder"] = sum(p.stat().st_size for p in dst.rglob("*") if p.is_file())
    vol.commit()
    return {"run": run, "files": sorted(p.name for p in out.iterdir()), "bytes": sizes}


@app.local_entrypoint()
def phone_run(run: str = "ft-small-v1", base: str = "openai/whisper-small.en", coreml: bool = True):
    print(json.dumps(export_phone.remote(run, base, coreml), indent=1))


@app.local_entrypoint()
def convert_run(run: str = "ft-base-v1"):
    print(convert.remote(run))


def _group(rows: list[dict]):
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["shard"], []).append(r)
    return list(groups.items())


@app.local_entrypoint()
def train_run(base: str = "openai/whisper-base.en", run: str = "ft-base-v1", epochs: float = 3.0,
              lr: float = 2.5e-5, batch: int = 64, eleven_rep: int = 2, max_steps: int = 0,
              eval_every: int = 300, val_max: int = 700, warmup: int = 300, tts_clean: float = 0.12,
              real_clean: float = 0.12, channel_version: int = 1, say_dirs: str = "/vol/say",
              init_from: str = ""):
    res = train.remote(base=base, run=run, epochs=epochs, lr=lr, batch=batch, eleven_rep=eleven_rep,
                       max_steps=max_steps, eval_every=eval_every, val_max=val_max, warmup=warmup,
                       tts_clean=tts_clean, real_clean=real_clean, channel_version=channel_version,
                       say_dirs=say_dirs, init_from=init_from, phone_export=True)
    print(json.dumps(res, indent=1))
    out = HERE / "results" / f"train_{run}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1) + "\n")
