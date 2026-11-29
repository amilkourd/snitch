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


ANALYSIS_MODES = ("server", "phone", "auto")


def _analysis_mode(raw: str) -> str:
    mode = raw.lower() or "auto"
    if mode not in ANALYSIS_MODES:
        log.warning("ANALYSIS_MODE=%s is not one of %s; using auto", raw, "|".join(ANALYSIS_MODES))
        return "auto"
    return mode


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name, "1" if default else "0").lower()
    return raw in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        log.error("%s is not a number, using %s", name, default)
        return default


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


def _parse_list(raw: str) -> tuple[str, ...]:
    return tuple(item.strip().rstrip("/") for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    vonage_api_key: str = ""
    vonage_api_secret: str = ""
    vonage_application_id: str = ""
    vonage_private_key_path: str = "./private.key"
    vonage_signature_secret: str = ""
    vonage_api_base: str = "https://api.nexmo.com"
    vonage_number: str = ""
    oma_number: str = ""
    relatives: dict[str, str] = field(default_factory=dict)
    public_url: str = ""

    tagger: str = "rules"  # "rules" | "local"
    model_endpoint: str = "http://127.0.0.1:8001"
    model_name: str = "model"
    model_timeout_s: float = 2.0
    model_system_prompt_file: str = ""

    stt_enabled: bool = True
    whisper_model: str = "base.en"  # a faster-whisper name or a CTranslate2 model directory
    whisper_device: str = "cpu"  # "cpu" | "mps" (Mac GPU; falls back to cpu int8 on any error)
    whisper_compute_type: str = ""  # "" = int8 on cpu, float16 on mps

    otp_mode: str = "messages"  # "messages" (option B) | "verify" (option A)
    sms_from: str = ""
    otp_brand: str = "Snitch"

    warning_language: str = "en-GB"
    warning_style: int = 0
    local_tts_voice: str = ""

    clickhouse_url: str = "http://127.0.0.1:8123"
    clickhouse_db: str = "snitch"
    clickhouse_user: str = "default"
    clickhouse_password: str = ""
    clickhouse_enabled: bool = True

    ui_token: str = ""
    phone_token: str = ""  # the phone app's /phone websocket secret; never logged
    analysis_mode: str = "auto"  # "server" | "phone" | "auto" (docs/CONTRACT.md, Phone app)
    web_origins: tuple[str, ...] = ("http://localhost:3000", "http://127.0.0.1:3000")
    enable_sim: bool = False

    @property
    def vonage_configured(self) -> bool:
        return bool(self.vonage_application_id and self.private_key_file.exists())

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

    def missing_for_live_calls(self) -> list[str]:
        """Names of the env values a real call still needs (no values, just names)."""
        missing = []
        if not self.vonage_application_id:
            missing.append("VONAGE_APPLICATION_ID")
        if not self.private_key_file.exists():
            missing.append("VONAGE_PRIVATE_KEY_PATH (private.key file)")
        if not self.vonage_number:
            missing.append("VONAGE_NUMBER")
        if not self.oma_number:
            missing.append("OMA_NUMBER")
        if not self.public_url or "xxxx" in self.public_url:
            missing.append("PUBLIC_URL")
        if not self.relatives:
            missing.append("RELATIVES")
        return missing


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(REPO_ROOT / ".env")
    return Settings(
        vonage_api_key=_env("VONAGE_API_KEY"),
        vonage_api_secret=_env("VONAGE_API_SECRET"),
        vonage_application_id=_env("VONAGE_APPLICATION_ID"),
        vonage_private_key_path=_env("VONAGE_PRIVATE_KEY_PATH", "./private.key"),
        vonage_signature_secret=_env("VONAGE_SIGNATURE_SECRET"),
        vonage_api_base=_env("VONAGE_API_BASE", "https://api.nexmo.com").rstrip("/"),
        vonage_number=_env("VONAGE_NUMBER"),
        oma_number=_env("OMA_NUMBER"),
        relatives=_parse_relatives(_env("RELATIVES")),
        public_url=_env("PUBLIC_URL"),
        tagger=_env("TAGGER", "rules").lower(),
        model_endpoint=_env("MODEL_ENDPOINT", "http://127.0.0.1:8001"),
        model_name=_env("MODEL_NAME", "model"),
        model_timeout_s=_env_float("MODEL_TIMEOUT_S", 2.0),
        model_system_prompt_file=_env("MODEL_SYSTEM_PROMPT_FILE"),
        stt_enabled=_env_bool("STT_ENABLED", True),
        whisper_model=_env("WHISPER_MODEL", "base.en"),
        whisper_device=_env("WHISPER_DEVICE", "cpu").lower(),
        whisper_compute_type=_env("WHISPER_COMPUTE_TYPE"),
        otp_mode=_env("OTP_MODE", "messages").lower(),
        sms_from=_env("SMS_FROM"),
        otp_brand=_env("OTP_BRAND", "Snitch"),
        warning_language=_env("WARNING_LANGUAGE", "en-GB"),
        warning_style=int(_env_float("WARNING_STYLE", 0)),
        local_tts_voice=_env("LOCAL_TTS_VOICE"),
        clickhouse_url=_env("CLICKHOUSE_URL", "http://127.0.0.1:8123"),
        clickhouse_db=_env("CLICKHOUSE_DB", "snitch"),
        clickhouse_user=_env("CLICKHOUSE_USER", "default"),
        clickhouse_password=_env("CLICKHOUSE_PASSWORD"),
        clickhouse_enabled=_env_bool("CLICKHOUSE_ENABLED", True),
        ui_token=_env("UI_TOKEN"),
        phone_token=_env("PHONE_TOKEN"),
        analysis_mode=_analysis_mode(_env("ANALYSIS_MODE", "auto")),
        web_origins=_parse_list(_env("WEB_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")),
        enable_sim=_env_bool("ENABLE_SIM", False),
    )
