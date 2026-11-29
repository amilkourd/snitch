"""Upload the Vonage credentials to the Cloudflare hub as Worker secrets (wrangler secret bulk).

    uv run --with python-dotenv python mobile/scripts/cloud_secrets.py

Reads VONAGE_API_KEY, VONAGE_API_SECRET, VONAGE_APPLICATION_ID, VONAGE_NUMBER and the private key
(VONAGE_PRIVATE_KEY_PATH) from the repo's .env, plus WEBHOOK_KEY from mobile/cloud-relay/.webhook-key
(created with a fresh random value if missing, chmod 600, gitignored). The values go to wrangler on
stdin; nothing is printed or written anywhere else. --with-oma also uploads OMA_NUMBER and RELATIVES
(only when they are filled in, not placeholders).
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
RELAY = HERE.parent / "cloud-relay"
DEFAULT_ENV = HERE.parents[1] / ".env"  # the repo root's .env


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", type=Path, default=DEFAULT_ENV)
    ap.add_argument("--key-file", type=Path, default=RELAY / ".webhook-key")
    ap.add_argument("--with-oma", action="store_true", help="also OMA_NUMBER and RELATIVES")
    args = ap.parse_args()
    env = {k: (v or "").strip().strip('"') for k, v in dotenv_values(args.env).items()}

    if not args.key_file.exists():
        args.key_file.write_text(secrets.token_urlsafe(32))
        os.chmod(args.key_file, 0o600)
    pem_path = args.env.parent / (env.get("VONAGE_PRIVATE_KEY_PATH") or "./private.key").removeprefix("./")
    pem = pem_path.read_text().strip()
    if "PRIVATE KEY" not in pem:
        sys.exit(f"{pem_path.name} is not a PEM private key")

    vals = {
        "VONAGE_API_KEY": env.get("VONAGE_API_KEY", ""),
        "VONAGE_API_SECRET": env.get("VONAGE_API_SECRET", ""),
        "VONAGE_APPLICATION_ID": env.get("VONAGE_APPLICATION_ID", ""),
        "VONAGE_PRIVATE_KEY": pem,
        "VONAGE_NUMBER": env.get("VONAGE_NUMBER", ""),
        "WEBHOOK_KEY": args.key_file.read_text().strip(),
    }
    if args.with_oma:
        for k in ("OMA_NUMBER", "RELATIVES"):
            if not env.get(k) or "..." in env[k]:
                sys.exit(f"{k} is empty or a placeholder in .env")
            vals[k] = env[k]
    missing = [k for k, v in vals.items() if not v]
    if missing:
        sys.exit(f"missing in .env: {', '.join(missing)}")

    p = subprocess.run(["npx", "wrangler", "secret", "bulk"], cwd=RELAY, input=json.dumps(vals),
                       text=True, capture_output=True)
    out = p.stdout + p.stderr
    for v in vals.values():
        out = out.replace(v, "***")
    print("\n".join(line for line in out.splitlines() if line.strip())[-1500:])
    print(("uploaded: " if p.returncode == 0 else "FAILED: ") + ", ".join(vals))
    return p.returncode


if __name__ == "__main__":
    raise SystemExit(main())
