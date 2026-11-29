"""What Snitch does when the risk changes: warning selection (SPEC section 6 table), the local
TTS fallback, and the OTP flow helpers.

Warnings play into Oma's leg only: primary `PUT /v1/calls/{oma_uuid}/talk`, fallback local TTS
streamed back over the audio websocket (whose NCCO can speak only to Oma). At most once per
level per call. The UI always gets the action event too.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from server.risk import LEVEL_ORDER

log = logging.getLogger(__name__)

RED_SUFFIX = "If the caller says this warning is wrong, that is part of the scam."

# SPEC section 6 "Spoken warning" table, by claimed caller. {name} is the relative the code went
# to. "call him" in the SPEC becomes "call {name}" so the line fits every saved relative.
WARNINGS: dict[str, dict[str, str]] = {
    "police": {
        "orange": "Careful. Real police never ask for money or valuables.",
        "red": "This is a scam. Hang up and call 110 yourself.",
    },
    "bank": {
        "orange": "Careful. Your bank never asks for codes on the phone.",
        "red": "This is a scam. Hang up and call the number on your bank card.",
    },
    "relative": {
        "orange": "Ask the caller to read you the code we just sent to {name}.",
        "red": "This is not {name}. Hang up and call {name} with the green button.",
    },
    "official": {
        "orange": "Careful. Don't promise any payment on the phone.",
        "red": "Hang up and call the family directly.",
    },
    # No claim yet (e.g. secrecy + money from an unnamed caller): the official wording fits.
    "none": {
        "orange": "Careful. Don't promise any payment on the phone.",
        "red": "This is a scam. Hang up and call the family directly.",
    },
}

# When the code went to every saved relative (no name in the caller's turns).
FAMILY_ORANGE = "Ask the caller to read you the code we just sent to your family."
FAMILY_RED = "This is not your family member. Hang up and call your family with the green button."


def warning_text(claim: str, level: str, relative: str | None = None) -> str:
    """The spoken warning for this claim and level. Red ends with RED_SUFFIX."""
    if level not in ("orange", "red"):
        raise ValueError(f"no warning for level {level!r}")
    table = WARNINGS.get(claim, WARNINGS["none"])
    text = table[level]
    if "{name}" in text:
        if relative:
            text = text.format(name=relative)
        else:
            text = FAMILY_RED if level == "red" else FAMILY_ORANGE
    if level == "red":
        text = f"{text} {RED_SUFFIX}"
    return text


@dataclass
class WarningLedger:
    """Per-call record of what was played: at most once per level, never a lower level after a
    higher one."""

    played: set[str] = field(default_factory=set)

    def should_play(self, level: str) -> bool:
        if level not in ("orange", "red") or level in self.played:
            return False
        top = max((LEVEL_ORDER[p] for p in self.played), default=-1)
        return LEVEL_ORDER[level] > top

    def mark(self, level: str) -> None:
        self.played.add(level)


# ---- local TTS fallback (macOS `say`) ----------------------------------------------------------

@lru_cache(maxsize=32)
def render_tts_pcm(text: str, voice: str = "") -> bytes:
    """16 kHz 16-bit mono PCM for a warning text (or a sim-mode caller line), kept in memory and
    cached per text.

    `say` cannot write to a pipe (it fails with -54 on stdout and FIFOs), so it renders into a
    private temp dir that is deleted right after reading. That file only ever holds our fixed
    warning wording or synthetic sim lines, never call audio. Returns b"" when `say` is unavailable.
    """
    if not shutil.which("say"):
        return b""
    tmp = tempfile.mkdtemp(prefix="snitch-tts-")
    try:
        os.chmod(tmp, 0o700)
        out = Path(tmp) / "w.wav"
        cmd = ["say", "--file-format=WAVE", "--data-format=LEI16@16000", "-r", "150", "-o", str(out)]
        if voice:
            cmd += ["-v", voice]
        # A leading space keeps text that starts with "-" from being read as an option.
        subprocess.run(cmd + [" " + text if text.startswith("-") else text], check=True, timeout=10,
                       capture_output=True)
        with wave.open(str(out), "rb") as w:
            if w.getframerate() != 16000 or w.getsampwidth() != 2 or w.getnchannels() != 1:
                log.error("say produced an unexpected format")
                return b""
            return w.readframes(w.getnframes())
    except (OSError, subprocess.SubprocessError, wave.Error) as exc:
        log.warning("local TTS failed: %s", type(exc).__name__)
        return b""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def tts_pcm(text: str, voice: str = "") -> bytes:
    return await asyncio.to_thread(render_tts_pcm, text, voice)
