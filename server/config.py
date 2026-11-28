"""Environment loading. All secrets come from `.env` (gitignored), never from code."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    # `.env.example` keeps inline comments after empty values; strip them.
    value = os.getenv(name, default) or default
    return value.split("  #")[0].strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name, "1" if default else "0").lower()
    return raw in {"1", "true", "yes", "on"}


def _parse_relatives(raw: str) -> dict[str, str]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        log.error("RELATIVES is not valid JSON; expected {\"Name\": \"+49...\"}")
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): str(v) for k, v in parsed.items() if "..." not in str(v)}


@dataclass(frozen=True)
class Settings:
    vonage_api_key: str = ""
    vonage_api_secret: str = ""
    vonage_application_id: str = ""
    vonage_private_key_path: str = "./private.key"
    vonage_signature_secret: str = ""
    vonage_number: str = ""
    oma_number: str = ""
    relatives: dict[str, str] = field(default_factory=dict)
    public_url: str = ""

    tagger: str = "rules"  # "rules" | "local"
    model_endpoint: str = "http://127.0.0.1:8001"
    model_name: str = "model"
    model_timeout_s: float = 2.0

    whisper_model: str = "base.en"
    whisper_compute_type: str = "int8"

    otp_mode: str = "messages"  # "messages" (option B) | "verify" (option A)
    sms_from: str = ""

    clickhouse_url: str = "http://127.0.0.1:8123"
    clickhouse_db: str = "snitch"
    clickhouse_user: str = "default"
    clickhouse_password: str = ""

    ui_token: str = ""
    enable_sim: bool = False

    @property
    def vonage_configured(self) -> bool:
        return bool(self.vonage_application_id and Path(self.private_key_file).exists())

    @property
    def private_key_file(self) -> Path:
        path = Path(self.vonage_private_key_path)
        return path if path.is_absolute() else REPO_ROOT / path

    @property
    def public_ws_url(self) -> str:
        base = self.public_url.rstrip("/")
        if base.startswith("https://"):
            return "wss://" + base[len("https://"):]
        if base.startswith("http://"):
            return "ws://" + base[len("http://"):]
        return base


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(REPO_ROOT / ".env")
    return Settings(
        vonage_api_key=_env("VONAGE_API_KEY"),
        vonage_api_secret=_env("VONAGE_API_SECRET"),
        vonage_application_id=_env("VONAGE_APPLICATION_ID"),
        vonage_private_key_path=_env("VONAGE_PRIVATE_KEY_PATH", "./private.key"),
        vonage_signature_secret=_env("VONAGE_SIGNATURE_SECRET"),
        vonage_number=_env("VONAGE_NUMBER"),
        oma_number=_env("OMA_NUMBER"),
        relatives=_parse_relatives(_env("RELATIVES")),
        public_url=_env("PUBLIC_URL"),
        tagger=_env("TAGGER", "rules").lower(),
        model_endpoint=_env("MODEL_ENDPOINT", "http://127.0.0.1:8001"),
        model_name=_env("MODEL_NAME", "model"),
        model_timeout_s=float(_env("MODEL_TIMEOUT_S", "2.0")),
        whisper_model=_env("WHISPER_MODEL", "base.en"),
        whisper_compute_type=_env("WHISPER_COMPUTE_TYPE", "int8"),
        otp_mode=_env("OTP_MODE", "messages").lower(),
        sms_from=_env("SMS_FROM"),
        clickhouse_url=_env("CLICKHOUSE_URL", "http://127.0.0.1:8123"),
        clickhouse_db=_env("CLICKHOUSE_DB", "snitch"),
        clickhouse_user=_env("CLICKHOUSE_USER", "default"),
        clickhouse_password=_env("CLICKHOUSE_PASSWORD"),
        ui_token=_env("UI_TOKEN"),
        enable_sim=_env_bool("ENABLE_SIM", False),
    )
