#!/usr/bin/env python3
"""Run a scripted call as text turns through the live pipeline (no audio, no Vonage).

Needs the server with ENABLE_SIM=1:
    ENABLE_SIM=1 uvicorn server.main:app --port 8000
    python scripts/sim_call.py --scenario fake_police
    python scripts/sim_call.py --file data/calls/some_call.json --delay 2

Prints one line per turn: level, score, tags, tagger latency.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sim_scenarios import SCENARIOS, load_lines, spoken_digits, wrong_code  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", default="fake_police", choices=sorted(SCENARIOS))
    ap.add_argument("--file", help="JSON call script instead of a built-in scenario")
    ap.add_argument("--base-url", default=os.getenv("SNITCH_URL", "http://127.0.0.1:8000"))
    ap.add_argument("--token", default=os.getenv("UI_TOKEN", ""), help="UI_TOKEN if the server needs one")
    ap.add_argument("--delay", type=float, default=1.5, help="seconds between turns")
    ap.add_argument("--keep", action="store_true", help="don't end the sim call at the end")
    args = ap.parse_args()

    headers = {"x-ui-token": args.token} if args.token else {}
    lines = load_lines(None if args.file else args.scenario, args.file)
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=10.0) as http:
        call_id = http.post("/sim/call", json={"from_number": "sim-text"}).raise_for_status().json()["call_id"]
        print(f"sim call {call_id}: {len(lines)} turns")
        for i, line in enumerate(lines, 1):
            if "{code}" in line or "{wrong_code}" in line:
                otp = http.get(f"/sim/calls/{call_id}/otp").raise_for_status().json()
                code = otp.get("code")
                line = line.replace("{code}", spoken_digits(code or "0000"))
                line = line.replace("{wrong_code}", spoken_digits(wrong_code(code)))
            r = http.post("/sim/turn", json={"call_id": call_id, "text": line}).raise_for_status().json()
            turn = r["turn"]
            risk = turn["risk"]
            print(f"{i:>2} {risk['level']:<6} {risk['score']:.2f}  {','.join(turn['tags']):<45} "
                  f"{turn['tagger']} {turn['latency_ms']:.0f}ms  | {line}")
            time.sleep(args.delay)
        if not args.keep:
            time.sleep(1.0)
            http.post("/sim/end", json={"call_id": call_id})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
