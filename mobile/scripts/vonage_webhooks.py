"""Point the Snitch Vonage application's voice answer/event URLs at the Cloudflare hub, and back.

    python mobile/scripts/vonage_webhooks.py show
    python mobile/scripts/vonage_webhooks.py point --base https://snitch-relay.<account>.workers.dev \
        --key-file <file with WEBHOOK_KEY> --backup <backup.json>
    python mobile/scripts/vonage_webhooks.py restore --backup <backup.json>

`point` saves the application's current capabilities to --backup first (no secrets in it: URLs,
methods and flags), then changes only voice.webhooks.answer_url / event_url and keeps everything
else (messages webhooks, signed_callbacks, region...). `restore` puts the saved capabilities back.
Reads VONAGE_API_KEY / VONAGE_API_SECRET / VONAGE_APPLICATION_ID / VONAGE_NUMBER from the repo's
.env (or --env). Never prints secrets; webhook keys in URLs are shown as key=***.

Run with: uv run --with httpx --with python-dotenv python mobile/scripts/vonage_webhooks.py ...
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

APPS = "https://api.nexmo.com/v2/applications"
NUMBERS = "https://rest.nexmo.com/account/numbers"
DEFAULT_ENV = Path(__file__).resolve().parents[2] / ".env"  # the repo root's .env


def mask(url: str) -> str:
    return re.sub(r"(key=)[^&]+", r"\1***", url or "")


def env_of(path: Path) -> dict[str, str]:
    return {k: (v or "").strip().strip('"') for k, v in dotenv_values(path).items()}


def get_app(client: httpx.Client, app_id: str) -> dict:
    r = client.get(f"{APPS}/{app_id}")
    if r.status_code >= 300:
        sys.exit(f"could not read the application ({r.status_code})")
    return r.json()


def put_app(client: httpx.Client, app_id: str, app: dict, capabilities: dict) -> None:
    body = {"name": app["name"], "keys": {"public_key": app["keys"]["public_key"]}, "capabilities": capabilities}
    if "privacy" in app:
        body["privacy"] = app["privacy"]
    r = client.put(f"{APPS}/{app_id}", json=body)
    if r.status_code >= 300:
        sys.exit(f"Vonage refused the update ({r.status_code}): {r.text[:300]}")


def describe(app: dict) -> list[str]:
    voice = app.get("capabilities", {}).get("voice", {})
    hooks = voice.get("webhooks", {})
    lines = [f"application: {app.get('name')} ({app.get('id')})"]
    for name in ("answer_url", "fallback_answer_url", "event_url"):
        h = hooks.get(name)
        if h:
            lines.append(f"  voice {name:20s} {h.get('http_method', ''):5s} {mask(h.get('address', ''))}")
    lines.append(f"  voice signed_callbacks     {voice.get('signed_callbacks')}")
    for cap, val in app.get("capabilities", {}).items():
        if cap != "voice":
            for name, h in (val.get("webhooks") or {}).items():
                lines.append(f"  {cap} {name:20s} {h.get('http_method', ''):5s} {mask(h.get('address', ''))}")
    return lines


def number_link(client: httpx.Client, env: dict[str, str]) -> str:
    digits = re.sub(r"\D", "", env.get("VONAGE_NUMBER", ""))
    if not digits:
        return "VONAGE_NUMBER not set"
    r = client.get(NUMBERS, params={"pattern": digits, "search_pattern": 0})
    if r.status_code == 401:
        r = httpx.get(NUMBERS, params={"api_key": env["VONAGE_API_KEY"], "api_secret": env["VONAGE_API_SECRET"],
                                       "pattern": digits, "search_pattern": 0}, timeout=15)
    if r.status_code >= 300:
        return f"number lookup failed ({r.status_code})"
    nums = r.json().get("numbers") or []
    if not nums:
        return "VONAGE_NUMBER is not on this account"
    n = nums[0]
    linked = n.get("app_id") == env.get("VONAGE_APPLICATION_ID")
    return f"number ({n.get('country')}, {','.join(n.get('features', []))}) linked to this application: {linked}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["show", "point", "restore"])
    ap.add_argument("--env", type=Path, default=DEFAULT_ENV)
    ap.add_argument("--base", help="https://<worker host>")
    ap.add_argument("--key-file", type=Path, help="file holding the hub's WEBHOOK_KEY (added as ?key=)")
    ap.add_argument("--backup", type=Path)
    args = ap.parse_args()
    env = env_of(args.env)
    app_id = env.get("VONAGE_APPLICATION_ID", "")
    if not (env.get("VONAGE_API_KEY") and env.get("VONAGE_API_SECRET") and app_id):
        sys.exit("need VONAGE_API_KEY, VONAGE_API_SECRET and VONAGE_APPLICATION_ID in .env")
    with httpx.Client(auth=(env["VONAGE_API_KEY"], env["VONAGE_API_SECRET"]), timeout=15.0) as client:
        app = get_app(client, app_id)
        if args.cmd == "show":
            print("\n".join(describe(app)))
            print(number_link(client, env))
            return 0
        if not args.backup:
            sys.exit("--backup is required")
        if args.cmd == "point":
            if not args.base:
                sys.exit("--base is required")
            if args.backup.exists():
                sys.exit(f"{args.backup} exists already; not overwriting the saved original")
            args.backup.write_text(json.dumps({"application_id": app_id, "capabilities": app["capabilities"]}, indent=2))
            caps = copy.deepcopy(app["capabilities"])
            hooks = caps.setdefault("voice", {}).setdefault("webhooks", {})
            base = args.base.rstrip("/")
            q = f"?key={args.key_file.read_text().strip()}" if args.key_file else ""
            hooks["answer_url"] = {**hooks.get("answer_url", {}), "address": f"{base}/answer{q}", "http_method": "GET"}
            hooks["event_url"] = {**hooks.get("event_url", {}), "address": f"{base}/event{q}", "http_method": "POST"}
            put_app(client, app_id, app, caps)
        else:
            saved = json.loads(args.backup.read_text())
            if saved.get("application_id") != app_id:
                sys.exit("the backup is for another application")
            put_app(client, app_id, app, saved["capabilities"])
        print("\n".join(describe(get_app(client, app_id))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
