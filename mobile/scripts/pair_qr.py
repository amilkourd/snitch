"""Pair the phone app with a server without typing on the phone.

Shows a QR code for snitchphone://connect?url=<server>&token=<PHONE_TOKEN>. Scan it with the
iPhone's Camera app: iOS offers to open Snitch, the app asks "Connect Snitch?" and stores the URL
and token in the keychain.

    uv run --with "qrcode[pil]" python mobile/scripts/pair_qr.py --url wss://xxxx.trycloudflare.com
    uv run --with "qrcode[pil]" python mobile/scripts/pair_qr.py --url 10.6.67.135:8010 --token-file /path/to/token

The token comes from --token-file, else $PHONE_TOKEN, else PHONE_TOKEN in the repo's .env. It is
never printed; the PNG goes to a private temp file (delete it after pairing: it holds the token).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # the repo root's .env


def token_from_env_file(path: Path) -> str:
    if not path.exists():
        return ""
    for line in path.read_text().splitlines():
        if line.startswith("PHONE_TOKEN="):
            return line.split("=", 1)[1].split("#", 1)[0].strip().strip('"').strip("'")
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True, help="server: wss://PUBLIC_URL, or host:port on the LAN")
    ap.add_argument("--token-file", help="file holding the token (default: $PHONE_TOKEN or .env)")
    ap.add_argument("--out", help="PNG path (default: a private temp file)")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    if args.token_file:
        token = Path(args.token_file).read_text().strip()
    else:
        token = os.environ.get("PHONE_TOKEN", "") or token_from_env_file(ENV_FILE)
    if not token:
        print("no token: pass --token-file, set PHONE_TOKEN, or put PHONE_TOKEN in .env", file=sys.stderr)

    link = f"snitchphone://connect?url={quote(args.url, safe='')}&token={quote(token, safe='')}"
    import qrcode  # uv run --with "qrcode[pil]"

    out = Path(args.out) if args.out else Path(tempfile.mkstemp(prefix="snitch-pair-", suffix=".png")[1])
    qrcode.make(link, box_size=12, border=3).save(out)
    os.chmod(out, 0o600)
    print(f"QR for server {args.url} (token {'set' if token else 'EMPTY'}): {out}")
    print("Scan it with the iPhone Camera app, open in Snitch, tap Connect. Delete the PNG afterwards.")
    if not args.no_open:
        subprocess.run(["open", str(out)], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
