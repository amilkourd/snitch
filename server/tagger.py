"""Tactic taggers. LABELS here is the single source of truth for the label set.

Live path: LocalModelTagger (the Distil model behind a local llama-server / vLLM endpoint),
falling back to RulesTagger when the endpoint is down or slow. No cloud LLM in this module's
live path; the Gemini baselines live in eval/ only.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Protocol

import httpx

log = logging.getLogger(__name__)

LABELS: tuple[str, ...] = (
    "claims_relative",
    "claims_police",
    "claims_bank",
    "claims_official",
    "shock",
    "urgency",
    "secrecy",
    "money_request",
    "credential_request",
    "pickup",
    "none",
)
_LABEL_SET = frozenset(LABELS)

# The exact task description pasted into Distil (docs/SPEC.md section 5). The local model must
# get the same system prompt it was trained with; override with MODEL_SYSTEM_PROMPT_FILE if the
# final Distil job description differs.
TASK_DESCRIPTION = (
    "You label what a caller says during a phone call to an older person. For each caller turn, "
    "output the manipulation tactics it contains, as a JSON list of labels. Label the claim, not "
    "whether it's true: \"this is your bank\" is claims_bank even if the bank really is calling. "
    "Output none when there's no tactic. Transcripts come from speech-to-text and can be "
    "lowercase, unpunctuated and contain filler words or errors.\n\n"
    "Labels: claims_relative, claims_police, claims_bank, claims_official, shock, urgency, "
    "secrecy, money_request, credential_request, pickup, none.\n"
    "Output format: {\"tactics\": [\"label\", ...]}"
)


class Tagger(Protocol):
    def tag(self, text: str) -> list[str]:
        """Labels from LABELS, never empty ("none" if nothing)."""
        ...


def normalize_tags(raw: list[str] | tuple[str, ...]) -> list[str]:
    """Keep known labels in LABELS order, dedupe, and apply the `none` rule."""
    found = {t.strip().lower() for t in raw if isinstance(t, str)} & _LABEL_SET
    if len(found) > 1:
        found.discard("none")
    if not found:
        return ["none"]
    return [label for label in LABELS if label in found]


# --------------------------------------------------------------------------------------------
# RulesTagger: keyword fallback. Deliberately simple; it exists so the demo never goes silent.
# --------------------------------------------------------------------------------------------

_RULES: dict[str, list[str]] = {
    "claims_relative": [
        r"(?<!your )\b(grandma|grandpa|granny|grandmother|grandfather|oma|opa|nana)\b",
        r"^(?:(?:uh|um|hi|hey|hello|so|oh)\s+)*(mum|mom|mama|mummy|mommy|dad|daddy|papa|auntie|aunt|uncle)\b",
        r"\b(it'?s|its) me\b",
        r"\bguess who\b",
        r"\bthis is your (grand)?(son|daughter|child|nephew|niece)\b",
    ],
    "claims_police": [
        r"\b(detective|inspector|prosecutor'?s?|europol|interpol|criminal police|kripo)\b",
        r"\bthis is (the )?police\b",
        r"\bpolice (department|headquarters|officer)\b",
        r"\b(from|at) the (\w+ )?police\b",
        r"\bofficer \w+ from\b",
    ],
    "claims_bank": [
        r"\b(sparkasse|commerzbank|volksbank|postbank|deutsche bank|n26|dkb)\b",
        r"\b(this is|calling from|i'?m from) (the |your )?(\w+ )?bank\b",
        r"\b(department|team|service) of your bank\b",
        r"\b(bank security|card issuer|fraud department)\b",
    ],
    "claims_official": [
        r"\b(hospital|clinic|charit[eé]|emergency department|pharmacy|doctor|dr)\b",
        r"\b(insurance|tax office|finanzamt|government|ministry|town hall|pension office)\b",
        r"\b(microsoft|apple support|tech support|technical support|support team)\b",
        r"\b(utility|electricity company|gas company|water company|stadtwerke)\b",
    ],
    "shock": [
        r"\b(accident|arrest(ed)?|custody|jail|prison|injur(ed|y)|hurt|fell|fall|fatal)\b",
        r"\b(critical condition|died|dead|danger|at risk|virus|hacked|stolen|robbed)\b",
        r"\b(suspicious transactions?|gang|criminals|burglar\w*|in (big |a bit of |real )?trouble)\b",
        r"\b(so scared|need your help|help me)\b",
    ],
    "urgency": [
        r"\b(today|immediately|urgent(ly)?|hurry|quickly|asap|deadline|tonight|right away)\b",
        r"\bthis (afternoon|evening|morning)\b",
        r"\btomorrow\b",
        r"\b(within|in) (the |an |a |one |\d+ |ten |twenty |thirty |fifteen |five )?(hour|hours|minutes?)\b",
        r"\b(time is running out|running out of time|before it'?s too late)\b",
        r"\b(paid|pay|do it|send it|act) (in cash )?now\b",
        r"\bhang up now\b",
    ],
    "secrecy": [
        r"\b(don'?t|do not|dont|never) (tell|speak|talk|call|mention)\b",
        r"\b(don'?t|do not|dont) hang up\b",
        r"\bnot even your\b",
        r"\b(nobody|no one|no-one) (can|must|should|may) know\b",
        r"\b(stay|hold|remain) on the line\b",
        r"\bi('ll| will) (stay|hold)( on)?( the line)?\b",
        r"\bhold the line\b",
        r"\b(keep (this|it) (secret|between us|to yourself)|between us)\b",
        r"\bif you (hang up|call anyone|tell anyone)\b",
        r"\bline is (being )?monitored\b",
        r"\bcould be involved\b",
    ],
    "money_request": [
        r"\b(cash|money|euros?|bail|deposit|gold|jewel(le)?ry|valuables|savings)\b",
        r"€|\b\d[\d.,]*\s*(k|thousand|hundred)?\s*(euro|eur)\b",
        r"\b(safe|protected|secure) account\b",
        r"\b(withdraw|transfer|borrow|lend|wire|bitcoin|gift cards?|invoice|penalty|fee)\b",
        r"\b(put it in an envelope|send it|pay (it|the|for))\b",
    ],
    "credential_request": [
        r"\b(pin|tan|cvv|cvc|password|passcode|passwords)\b",
        r"\b(sms|verification|security|confirmation) code\b",
        r"\bcode (you just|you have|you got|you received)\b",
        r"\bread me the\b",
        r"\b(card details|card number|three digits|six digit|text message)\b",
        r"\b(remote access|teamviewer|anydesk|install (this|the|a|an) (program|app|software|tool))\b",
        r"\b(online banking|log ?in) (details|data)\b",
    ],
    "pickup": [
        r"\bcollect(ing|ed)?\b",
        r"\bpick (it|them|the money|the envelope|the cash) up\b",
        r"\bpick up the (money|envelope|cash|gold|valuables|jewel(le)?ry)\b",
        r"\b(come|coming|stop) (by|round|over|to) (your|the) (house|home|door|place|flat)\b",
        r"\b(courier|messenger|ring your doorbell|hand over|hand (it|them) over)\b",
        r"\bwill come by\b",
    ],
}

_NEGATED_ASK = re.compile(r"\b(never|won'?t|will not|do not|don'?t) (ever )?ask\b")
_COMPILED = {label: [re.compile(p) for p in pats] for label, pats in _RULES.items()}


class RulesTagger:
    """Keyword fallback. Used until the Distil model is ready and whenever it fails."""

    name = "rules"

    def tag(self, text: str) -> list[str]:
        t = " ".join(text.lower().split())
        found = [label for label, pats in _COMPILED.items() if any(p.search(t) for p in pats)]
        if _NEGATED_ASK.search(t):
            found = [f for f in found if f not in {"credential_request", "money_request"}]
        return normalize_tags(found)


# --------------------------------------------------------------------------------------------
# LocalModelTagger: the Distil model served locally (llama-server / vLLM, OpenAI-compatible).
# --------------------------------------------------------------------------------------------

_JSON_OBJ = re.compile(r"\{.*\}", re.DOTALL)
_JSON_LIST = re.compile(r"\[.*?\]", re.DOTALL)


def parse_model_output(content: str) -> list[str]:
    """Accept {"tactics": [...]}, a bare list, or either wrapped in prose/code fences."""
    content = content.strip()
    for pattern in (_JSON_OBJ, _JSON_LIST):
        match = pattern.search(content)
        if not match:
            continue
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and "tactics" not in parsed:
            # docs/CONTRACT.md format: every tactic as a key with 0/1.
            on = [k for k, v in parsed.items() if v in (1, "1", True)]
            return normalize_tags(on)
        if isinstance(parsed, dict):
            parsed = parsed.get("tactics", [])
        if isinstance(parsed, list):
            return normalize_tags([str(x) for x in parsed])
    raise ValueError("model output has no tactics list")


DEFAULT_PROMPT_FILE = Path(__file__).resolve().parent.parent / "model" / "system_prompt.txt"


def load_system_prompt(path: str | None = None) -> str:
    """The frozen prompt the model was trained with (docs/CONTRACT.md: model/system_prompt.txt)."""
    p = Path(path) if path else DEFAULT_PROMPT_FILE
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    log.warning("system prompt file %s not found, using built-in task description", p)
    return TASK_DESCRIPTION


class LocalModelTagger:
    name = "local"

    def __init__(
        self,
        endpoint: str,
        model: str = "model",
        timeout_s: float = 2.0,
        system_prompt: str = TASK_DESCRIPTION,
    ) -> None:
        self._url = endpoint.rstrip("/") + "/v1/chat/completions"
        self._model = model
        self._system = system_prompt
        self._client = httpx.Client(timeout=timeout_s)

    def tag(self, text: str) -> list[str]:
        resp = self._client.post(
            self._url,
            json={
                "model": self._model,
                "messages": [
                    {"role": "system", "content": self._system},
                    {"role": "user", "content": text},
                ],
                "temperature": 0,
                "max_tokens": 64,
            },
            headers={"Authorization": "Bearer EMPTY"},
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"] or ""
        return parse_model_output(content)


class FallbackTagger:
    """Primary tagger with RulesTagger as the safety net. Records which one answered."""

    def __init__(self, primary: Tagger | None, fallback: Tagger | None = None) -> None:
        self.primary = primary
        self.fallback = fallback or RulesTagger()
        self.last_source = "rules"

    def tag(self, text: str) -> list[str]:
        if self.primary is not None:
            try:
                tags = self.primary.tag(text)
                self.last_source = getattr(self.primary, "name", "primary")
                return tags
            except Exception as exc:  # fail soft: the call must never lose its tagger
                log.warning("primary tagger failed (%s), using rules", type(exc).__name__)
        self.last_source = getattr(self.fallback, "name", "rules")
        return self.fallback.tag(text)

    def tag_timed(self, text: str) -> tuple[list[str], float, str]:
        start = time.perf_counter()
        tags = self.tag(text)
        return tags, (time.perf_counter() - start) * 1000.0, self.last_source


def build_tagger(kind: str, endpoint: str, model: str, timeout_s: float, prompt_file: str | None) -> FallbackTagger:
    if kind == "local":
        primary = LocalModelTagger(endpoint, model, timeout_s, load_system_prompt(prompt_file))
        return FallbackTagger(primary)
    return FallbackTagger(None)
