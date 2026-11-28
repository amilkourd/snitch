"""Create (or update) the Snitch Vonage application with Voice + Messages.

The RSA key pair is generated locally: only the public key goes to Vonage, the private key is
written to ./private.key (gitignored, chmod 600). The new application id is written into .env.

    python scripts/vonage_setup.py            # create the app (once)
    python scripts/vonage_setup.py --urls     # point the webhooks at PUBLIC_URL (after the tunnel is up)

Reads VONAGE_API_KEY / VONAGE_API_SECRET from .env. Never prints secrets.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
API = "https://api.nexmo.com/v2/applications"
APP_NAME = "Snitch"
PLACEHOLDER = "https://example.com"


def _env() -> dict[str, str]:
    return {k: (v or "") for k, v in dotenv_values(ENV_FILE).items()}


def _set_env(key: str, value: str) -> None:
    text = ENV_FILE.read_text(encoding="utf-8")
    line = f"{key}={value}"
    if re.search(rf"^{key}=.*$", text, flags=re.M):
        text = re.sub(rf"^{key}=.*$", line, text, flags=re.M)
    else:
        text = text.rstrip("\n") + f"\n{line}\n"
    ENV_FILE.write_text(text, encoding="utf-8")


def _capabilities(base: str) -> dict:
    base = base.rstrip("/")
    return {
        "voice": {
            "webhooks": {
                "answer_url": {"address": f"{base}/answer", "http_method": "GET"},
                "event_url": {"address": f"{base}/event", "http_method": "POST"},
            }
        },
        "messages": {
            "version": "v1",
            "webhooks": {
                "inbound_url": {"address": f"{base}/messages/inbound", "http_method": "POST"},
                "status_url": {"address": f"{base}/messages/status", "http_method": "POST"},
            },
        },
    }


def _new_keypair(private_path: Path) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    private_path.write_bytes(private_pem)
    os.chmod(private_path, 0o600)
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()


def create(env: dict[str, str], client: httpx.Client) -> None:
    if env.get("VONAGE_APPLICATION_ID"):
        sys.exit(f"VONAGE_APPLICATION_ID is already set in .env; not creating a second app.")
    private_path = ROOT / (env.get("VONAGE_PRIVATE_KEY_PATH") or "./private.key").removeprefix("./")
    if private_path.exists():
        sys.exit(f"{private_path.name} already exists; move it away before creating a new app.")
    public_pem = _new_keypair(private_path)
    resp = client.post(
        API,
        json={
            "name": APP_NAME,
            "keys": {"public_key": public_pem},
            "capabilities": _capabilities(env.get("PUBLIC_URL") or PLACEHOLDER),
        },
    )
    if resp.status_code >= 300:
        private_path.unlink(missing_ok=True)
        sys.exit(f"Vonage refused the app ({resp.status_code}): {resp.text[:300]}")
    app_id = resp.json()["id"]
    _set_env("VONAGE_APPLICATION_ID", app_id)
    print(f"Created application '{APP_NAME}' {app_id}; private key at {private_path.name}; .env updated.")


def update_urls(env: dict[str, str], client: httpx.Client) -> None:
    app_id, base = env.get("VONAGE_APPLICATION_ID"), env.get("PUBLIC_URL")
    if not app_id or not base:
        sys.exit("Need VONAGE_APPLICATION_ID and PUBLIC_URL in .env.")
    current = client.get(f"{API}/{app_id}")
    current.raise_for_status()
    body = current.json()
    resp = client.put(
        f"{API}/{app_id}",
        json={"name": body.get("name", APP_NAME), "keys": {"public_key": body["keys"]["public_key"]},
              "capabilities": _capabilities(base)},
    )
    if resp.status_code >= 300:
        sys.exit(f"Vonage refused the update ({resp.status_code}): {resp.text[:300]}")
    print(f"Webhooks now point at {base.rstrip('/')}/answer, /event, /messages/*.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--urls", action="store_true", help="update the webhooks to PUBLIC_URL")
    args = parser.parse_args()
    env = _env()
    key, secret = env.get("VONAGE_API_KEY"), env.get("VONAGE_API_SECRET")
    if not key or not secret:
        sys.exit("Set VONAGE_API_KEY and VONAGE_API_SECRET in .env first.")
    with httpx.Client(auth=(key, secret), timeout=15.0) as client:
        (update_urls if args.urls else create)(env, client)


if __name__ == "__main__":
    main()
