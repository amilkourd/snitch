"""Turn the app's benchmark files (Documents/bench/run-*.json) into the RESULTS.md tables.

Pull them first (iPhone):
    xcrun devicectl device copy from --device <udid> --domain-type appDataContainer \
        --domain-identifier com.snitchdemo.phone.bbh26 --source Documents/bench --destination /tmp/bench
Android:
    adb exec-out run-as com.snitchphone tar c files/bench | tar x -C /tmp/bench

    python3 mobile/scripts/device_results.py /tmp/bench/run-*.json

The files hold timings, tags, probabilities and memory only (no audio, no transcript text).
"""

import json
import statistics
import sys

TACTICS = ["claims_relative", "claims_police", "claims_bank", "claims_official", "shock", "urgency",
           "secrecy", "money_request", "credential_request", "pickup"]


def pct(xs, q):
    s = sorted(xs)
    if not s:
        return 0.0
    pos = q / 100 * (len(s) - 1)
    lo, hi = int(pos), min(int(pos) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def main(paths):
    docs = [json.load(open(p)) for p in paths]
    doc = max(docs, key=lambda d: len(d.get("runs", [])))
    dev = doc["device"]
    print(f"Device: {dev['model']} ({dev['deviceId']}), {dev['system']}, {dev['totalMemoryMb']:.0f} MB RAM, "
          f"emulator={dev['emulator']}")
    tg, wh = doc.get("tagger", {}), doc.get("whisper", {})
    print(f"Tagger: {tg.get('label', '?')} ({tg.get('info', '')}); whisper: {wh.get('label', '?')} "
          f"({wh.get('info', '')}); prompt sha1 {doc['promptSha1'][:12]}")
    print(f"Bundled: {doc['models']}")
    print(f"Load: whisper {doc['engine']['stt']['detail']}; tagger {doc['engine']['tagger']['detail']}\n")

    print("| call | pass | turns | audio s/turn | STT p50 / p95 ms | tagger p50 / p95 ms | turn end to scores p50 / max ms | memory before / peak MB |")
    print("|---|---|---|---|---|---|---|---|")
    warm = {"stt": [], "tag": [], "tot": []}
    for r in doc["runs"]:
        t = r["turns"]
        s = r["summary"]
        audio = statistics.mean(x["audio_s"] for x in t) if t else 0
        print(f"| {r['fixture']} | {r['pass']} | {s['turns']} | {audio:.1f} | {s['stt_p50']:.0f} / {s['stt_p95']:.0f} | "
              f"{s['tagger_p50']:.0f} / {s['tagger_p95']:.0f} | {s['total_p50']:.0f} / {s['total_max']:.0f} | "
              f"{s['mem_before_mb']:.0f} / {s['mem_peak_mb']:.0f} |")
        if r["pass"] > 1:
            warm["stt"] += [x["stt_ms"] for x in t]
            warm["tag"] += [x["tagger_ms"] for x in t if x["scores"]]
            warm["tot"] += [x["total_ms"] for x in t]
    if warm["tot"]:
        print(f"\nWarm (pass 2, all turns, n={len(warm['tot'])}): STT p50 {pct(warm['stt'], 50):.0f} / p95 "
              f"{pct(warm['stt'], 95):.0f} ms; tagger p50 {pct(warm['tag'], 50):.0f} / p95 {pct(warm['tag'], 95):.0f} ms; "
              f"turn end to scores p50 {pct(warm['tot'], 50):.0f} / p95 {pct(warm['tot'], 95):.0f} / max "
              f"{max(warm['tot']):.0f} ms")

    # Tag agreement with the script labels (STT path) and with llama-server (parity path)
    agree = total = 0
    for r in doc["runs"]:
        for x in r["turns"]:
            if x["scores"] and x["expected"] is not None:
                on = {k for k in TACTICS if x["scores"][k] >= 0.5}
                agree += on == set(x["expected"])
                total += 1
    if total:
        print(f"\nExact tag match with the call script (through on-device STT): {agree}/{total} turns")
    if doc.get("parity"):
        print("\nParity rows (p per tactic, contract order):")
        for p in doc["parity"]:
            print(f"[device-parity] {p['fixture']} turn={p['turn']} ms={p['ms']:.0f} p=" +
                  ",".join(f"{v:.4f}" for v in p["p"]))


if __name__ == "__main__":
    main(sys.argv[1:])
