"""Record your own voice reading 30 caller lines on the laptop mic (eval fixture, step e).

    VIRTUAL_ENV=stt/.venv uv pip install sounddevice==0.5.1
    stt/.venv/bin/python stt/record.py --speaker amil        # Enter = start, Enter = stop, r = redo
    stt/.venv/bin/python stt/record.py --build                # -> stt/data/eval/user_rec{,_phone}.npz

Recordings are our own synthetic eval fixtures, so they may live in stt/data/user_rec/ (gitignored).
They are never used for training. `--build` makes two eval sets: the clean mic audio, and the same
audio through the benchmark's phone channel (bench_channel.py) so it is scored like the benchmark.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

STT = Path(__file__).resolve().parent
REC = STT / "data" / "user_rec"
SR = 16000

LINES = [
    "good evening wagner speaking from the hamburg police headquarters",
    "your grandson was in an accident and he needs your help right now",
    "the bail is twenty thousand euros and it has to be paid today",
    "you must not mention this to anybody not even your daughter",
    "a colleague comes by at six this evening for the envelope",
    "hello this is the security team of the sparkasse we blocked a suspicious transfer",
    "please read me the tan that you just received by text message",
    "the code is four eight two nine",
    "it says seven three zero one five six",
    "the number is nine nine one four",
    "hi oma it's lukas this is my new mobile",
    "i crashed the car and i need three thousand five hundred euros",
    "this is europol your identity was used for money laundering",
    "please download anydesk then our engineer can look at your laptop",
    "the charité calling your husband had a fall but he is doing fine",
    "you can visit him tomorrow after two o'clock",
    "hi grandma how are you did you sleep well",
    "the weather is lovely today we are going for a walk",
    "this is dhl i have a parcel for your neighbour",
    "your prescription is ready at the pharmacy",
    "how much cash do you keep at home",
    "pack the gold and jewellery into a bag and put it in front of the door",
    "stay on the line and do not hang up",
    "this is commerzbank we will never ask for your pin on the phone",
    "the fine is four hundred and fifty euros",
    "my pin is one two three four but i will not tell you",
    "the officer will show you his badge number six one eight",
    "hello can you hear me the line is very bad",
    "i will call you back in ten minutes",
    "goodbye and take care",
]


def record_session(speaker: str) -> None:
    import sounddevice as sd
    out = REC / speaker
    out.mkdir(parents=True, exist_ok=True)
    for i, line in enumerate(LINES):
        path = out / f"{i:02d}.wav"
        if path.exists():
            continue
        while True:
            print(f"\n[{i + 1}/{len(LINES)}] Read naturally, like a caller on the phone:\n   >>> {line}")
            input("   Enter to start...")
            chunks: list[np.ndarray] = []
            stream = sd.InputStream(samplerate=SR, channels=1, dtype="int16",
                                    callback=lambda d, f, t, s: chunks.append(d.copy()))
            with stream:
                input("   recording... Enter to stop")
            audio = np.concatenate(chunks)[:, 0] if chunks else np.zeros(0, dtype=np.int16)
            if input(f"   {len(audio) / SR:.1f} s. Keep? [Enter = yes, r = redo] ").strip().lower() != "r":
                break
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(audio.astype("<i2").tobytes())
    print(f"\nDone: {out}")


def build() -> None:
    import bench_channel as bc
    from scipy import signal
    eval_dir = STT / "data" / "eval"
    clean, phone, meta = {}, {}, []
    for spk_dir in sorted(p for p in REC.iterdir() if p.is_dir()):
        for wav in sorted(spk_dir.glob("*.wav")):
            i = int(wav.stem)
            with wave.open(str(wav)) as w:
                a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768
            key = f"u_{spk_dir.name}_{i:02d}"
            clean[key] = a
            x8 = signal.resample_poly(a, 1, 2)
            rng = random.Random(f"{bc.SEED}:{key}")
            snr = round(rng.uniform(*bc.SNR_DB), 1)
            phone[key] = bc.phone_line(x8, snr, np.random.default_rng(rng.randrange(2**31)))
            meta.append({"id": key, "ref": LINES[i], "kind": "user", "voice": spk_dir.name, "snr_db": snr})
    for name, arrays in (("user_rec", clean), ("user_rec_phone", phone)):
        np.savez_compressed(eval_dir / f"{name}.npz",
                            **{k: (v * 32767).clip(-32768, 32767).astype(np.int16) for k, v in arrays.items()})
        (eval_dir / f"{name}.jsonl").write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in meta))
    print(f"built user_rec and user_rec_phone: {len(meta)} lines")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--speaker", default="me")
    ap.add_argument("--build", action="store_true")
    args = ap.parse_args()
    if args.build:
        build()
    else:
        record_session(args.speaker)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
