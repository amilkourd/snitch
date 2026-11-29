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

    for l in doc.get("loads", []):
        print(f"load whisper={l['whisper']} tagger={l['tagger']}: {l['stt']} | {l['taggerInfo']} | mem {l['memMb']:.0f} MB")
    print()
    print("| whisper | tagger | call | pass | turns | audio s/turn | STT p50 / p95 ms | tagger p50 / p95 ms | turn end to scores p50 / max ms | memory before / peak MB |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    warm = {}
    for r in doc["runs"]:
        t = r["turns"]
        s = r["summary"]
        audio = statistics.mean(x["audio_s"] for x in t) if t else 0
        print(f"| {r.get('whisper', '?')} | {r.get('tagger', '?')} | {r['fixture']} | {r['pass']} | {s['turns']} | {audio:.1f} | {s['stt_p50']:.0f} / {s['stt_p95']:.0f} | "
              f"{s['tagger_p50']:.0f} / {s['tagger_p95']:.0f} | {s['total_p50']:.0f} / {s['total_max']:.0f} | "
              f"{s['mem_before_mb']:.0f} / {s['mem_peak_mb']:.0f} |")
        if r["pass"] > 1:
            w = warm.setdefault((r.get("whisper", "?"), r.get("tagger", "?")), {"stt": [], "tag": [], "tot": [], "mem": []})
            w["stt"] += [x["stt_ms"] for x in t]
            w["tag"] += [x["tagger_ms"] for x in t if x["scores"]]
            w["tot"] += [x["total_ms"] for x in t]
            w["mem"].append(s["mem_peak_mb"])
    if warm:
        print("\nWarm runs (pass 2, both calls, all turns):\n")
        print("| whisper | tagger | turns | STT p50 / p95 ms | tagger p50 / p95 ms | turn end to scores p50 / p95 / max ms | peak memory MB |")
        print("|---|---|---|---|---|---|---|")
        for (wh, tg), w in warm.items():
            print(f"| {wh} | {tg} | {len(w['tot'])} | {pct(w['stt'], 50):.0f} / {pct(w['stt'], 95):.0f} | "
                  f"{pct(w['tag'], 50):.0f} / {pct(w['tag'], 95):.0f} | {pct(w['tot'], 50):.0f} / {pct(w['tot'], 95):.0f} / "
                  f"{max(w['tot']):.0f} | {max(w['mem']):.0f} |")

    # Tag agreement with the script labels (through on-device STT), per model pair
    agree = {}
    for r in doc["runs"]:
        key = (r.get("whisper", "?"), r.get("tagger", "?"))
        for x in r["turns"]:
            if x["scores"] and x["expected"] is not None:
                on = {k for k in TACTICS if x["scores"][k] >= 0.5}
                a = agree.setdefault(key, [0, 0])
                a[0] += on == set(x["expected"])
                a[1] += 1
    for (wh, tg), (ok, n) in agree.items():
        print(f"Exact tag match with the call script, whisper {wh} + tagger {tg}: {ok}/{n} turns")
    if doc.get("parity"):
        gaps = [p.get("max_gap_vs_full") for p in doc["parity"] if p.get("max_gap_vs_full") is not None]
        if gaps:
            for tg in sorted({p.get("tagger") for p in doc["parity"]}):
                rows = [p for p in doc["parity"] if p.get("tagger") == tg]
                g = max(p["max_gap_vs_full"] for p in rows)
                agree = sum(all((a >= 0.5) == (b >= 0.5) for a, b in zip(p["p"], p["p_full"])) for p in rows)
                print(f"\nSkeleton vs full generation on the phone, tagger {tg}: max |dp| {g:.4f}, "
                      f"turns with identical tags {agree}/{len(rows)}, skeleton ms p50 "
                      f"{pct([p['ms'] for p in rows], 50):.0f} vs full {pct([p['ms_full'] for p in rows], 50):.0f}")
        print("\nParity rows (p per tactic, contract order):")
        for p in doc["parity"]:
            print(f"[device-parity] {p.get('tagger', '?')} {p['fixture']} turn={p['turn']} ms={p['ms']:.0f} p=" +
                  ",".join(f"{v:.4f}" for v in p["p"]))


if __name__ == "__main__":
    main(sys.argv[1:])
