"""Tactic taggers. LABELS here is the single source of truth for the label set.

Live path: LocalModelTagger (the Distil model behind a local llama-server, OpenAI-compatible),
falling back to RulesTagger when the endpoint is down, slow or returns garbage. No cloud LLM in
this module; the Gemini baselines live in eval/ only.

Interface (docs/CONTRACT.md):
    tag(text)    -> tactics with p >= 0.5, ["none"] if empty
    scores(text) -> all 10 tactic keys, values 0..1
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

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
TACTICS: tuple[str, ...] = LABELS[:-1]  # the 10 model outputs, in contract order
_LABEL_SET = frozenset(LABELS)
ON_THRESHOLD = 0.5  # a tactic is "on" when p >= 0.5 (docs/CONTRACT.md)

# Only used if model/system_prompt.txt is missing. The model must get the prompt it was trained
# with, so a missing file is logged loudly.
FALLBACK_SYSTEM_PROMPT = (
    "You label one turn of what a CALLER says during a phone call to an older person. For each "
    "tactic, output 1 if this turn contains it, otherwise 0. Output only this JSON object, with "
    "every key in this order and nothing else:\n"
    + json.dumps({t: 0 for t in TACTICS})
)


class Tagger(Protocol):
    def tag(self, text: str) -> list[str]:
        """Tactics with p >= 0.5, ["none"] if empty."""
        ...

    def scores(self, text: str) -> dict[str, float]:
        """All 10 tactic keys, values 0..1."""
        ...


def normalize_stt(raw: str) -> str:
    """The tagger's input (docs/CONTRACT.md): whisper text lowercased, whitespace collapsed,
    punctuation and digits left as whisper wrote them. Exactly the benchmark's
    eval/stt_pipeline.py::normalize_stt, which every model was trained and scored on.
    Idempotent. Applied once per turn in server/calls.py::CallManager.process_turn."""
    return " ".join(raw.lower().split())


def normalize_tags(raw: list[str] | tuple[str, ...]) -> list[str]:
    """Keep known labels in LABELS order, dedupe, and apply the `none` rule."""
    found = {t.strip().lower() for t in raw if isinstance(t, str)} & _LABEL_SET
    if len(found) > 1:
        found.discard("none")
    if not found:
        return ["none"]
    return [label for label in LABELS if label in found]


def empty_scores() -> dict[str, float]:
    return {t: 0.0 for t in TACTICS}


def scores_from_tags(tags: list[str]) -> dict[str, float]:
    on = set(tags)
    return {t: 1.0 if t in on else 0.0 for t in TACTICS}


def tags_from_scores(scores: dict[str, float]) -> list[str]:
    return normalize_tags([t for t in TACTICS if scores.get(t, 0.0) >= ON_THRESHOLD])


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
        r"\bpolice (department|headquarters|officer|station|operation)\b",
        r"\b(from|at) the (\w+ )?police\b",
        r"\bofficer \w+ from\b",
        r"\bour officer\b",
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
        r"\b(so scared|need your help|help me|obstructing)\b",
    ],
    "urgency": [
        r"\b(today|immediately|urgent(ly)?|hurry|quickly|asap|deadline|tonight|right away)\b",
        r"\bthis (afternoon|evening|morning)\b",
        r"\btomorrow\b",
        r"\b(within|in) (the |an |a |one |\d+ |ten |twenty |thirty |fifteen |five )?(hour|hours|minutes?)\b",
        r"\b(time is running out|running out of time|before it'?s too late|on (his|her|their) way)\b",
        r"\b(paid|pay|do it|send it|act) (in cash )?now\b",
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
        t = normalize_stt(text)
        found = [label for label, pats in _COMPILED.items() if any(p.search(t) for p in pats)]
        if _NEGATED_ASK.search(t):
            found = [f for f in found if f not in {"credential_request", "money_request"}]
        return normalize_tags(found)

    def scores(self, text: str) -> dict[str, float]:
        return scores_from_tags(self.tag(text))


# --------------------------------------------------------------------------------------------
# LocalModelTagger: the Distil model served locally by llama-server (OpenAI-compatible).
# --------------------------------------------------------------------------------------------

_JSON_OBJ = re.compile(r"\{.*\}", re.DOTALL)
_JSON_LIST = re.compile(r"\[.*?\]", re.DOTALL)
_VALUE_RE = re.compile(r'"(' + "|".join(TACTICS) + r')"\s*:\s*"?([01])')


def parse_model_output(content: str) -> dict[str, int]:
    """0/1 per tactic from the model's reply.

    Accepts the contract object (every tactic as a key, 0/1), the object wrapped in prose or code
    fences, and the legacy {"tactics": [...]} / bare-list formats. Missing keys count as 0.
    Raises ValueError when no tactic value can be read at all.
    """
    content = (content or "").strip()
    match = _JSON_OBJ.search(content)
    if match:
        try:
            parsed: Any = json.loads(match.group(0))
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict) and "tactics" in parsed and isinstance(parsed["tactics"], list):
            on = set(normalize_tags([str(x) for x in parsed["tactics"]]))
            return {t: int(t in on) for t in TACTICS}
        if isinstance(parsed, dict) and set(parsed) & set(TACTICS):
            return {t: int(parsed.get(t) in (1, "1", True)) for t in TACTICS}
    # Truncated or slightly broken JSON: read the "label": 0/1 pairs directly.
    pairs = {m.group(1): int(m.group(2)) for m in _VALUE_RE.finditer(content)}
    if pairs:
        return {t: pairs.get(t, 0) for t in TACTICS}
    match = _JSON_LIST.search(content)
    if match:
        try:
            items = json.loads(match.group(0))
        except json.JSONDecodeError:
            items = None
        if isinstance(items, list):
            on = set(normalize_tags([str(x) for x in items]))
            return {t: int(t in on) for t in TACTICS}
    raise ValueError("model output has no tactic values")


def _p_one(top_logprobs: list[dict[str, Any]]) -> float:
    """Probability of the token "1" (with or without a leading space) among the top-k."""
    total = 0.0
    for alt in top_logprobs or []:
        if str(alt.get("token", "")).strip() == "1":
            total += math.exp(float(alt.get("logprob", -math.inf)))
    return min(1.0, total)


def scores_from_logprobs(content: str, logprobs: list[dict[str, Any]] | None) -> dict[str, float]:
    """Per-tactic probability from llama-server logprobs (docs/CONTRACT.md "Probabilities").

    For each tactic we find the token that carries its 0/1 value and take p("1") from that
    token's top_logprobs; "1" outside the top 5 means 0.0. Tactics whose value token can't be
    located (no logprobs, odd tokenization) fall back to the parsed 0/1 value.
    """
    values = parse_model_output(content)
    scores = {t: float(v) for t, v in values.items()}
    if not logprobs:
        return scores

    spans: list[tuple[int, int, dict[str, Any]]] = []
    pos = 0
    pieces: list[str] = []
    for entry in logprobs:
        tok = str(entry.get("token", ""))
        spans.append((pos, pos + len(tok), entry))
        pieces.append(tok)
        pos += len(tok)
    text = "".join(pieces)

    for m in _VALUE_RE.finditer(text):
        label, idx = m.group(1), m.start(2)
        for start, end, entry in spans:
            if start <= idx < end:
                if str(entry.get("token", "")).strip() in {"0", "1"}:
                    scores[label] = _p_one(entry.get("top_logprobs") or [])
                break
    return scores


DEFAULT_PROMPT_FILE = Path(__file__).resolve().parent.parent / "model" / "system_prompt.txt"


def load_system_prompt(path: str | None = None) -> str:
    """The frozen prompt the model was trained with (docs/CONTRACT.md: model/system_prompt.txt)."""
    p = Path(path) if path else DEFAULT_PROMPT_FILE
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    log.error("system prompt file %s not found, using the built-in fallback prompt", p)
    return FALLBACK_SYSTEM_PROMPT


class LocalModelTagger:
    name = "local"

    def __init__(
        self,
        endpoint: str,
        model: str = "model",
        timeout_s: float = 2.0,
        system_prompt: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = endpoint.rstrip("/") + "/v1/chat/completions"
        self._model = model
        self._system = system_prompt if system_prompt is not None else load_system_prompt()
        self._client = httpx.Client(timeout=timeout_s, transport=transport)

    def scores(self, text: str) -> dict[str, float]:
        resp = self._client.post(
            self._url,
            json={
                "model": self._model,
                "messages": [
                    {"role": "system", "content": self._system},
                    {"role": "user", "content": text},
                ],
                "temperature": 0,
                "max_tokens": 160,
                "logprobs": True,
                "top_logprobs": 5,
            },
            headers={"Authorization": "Bearer EMPTY"},
        )
        resp.raise_for_status()
        choice = resp.json()["choices"][0]
        content = (choice.get("message") or {}).get("content") or ""
        logprobs = (choice.get("logprobs") or {}).get("content")
        return scores_from_logprobs(content, logprobs)

    def tag(self, text: str) -> list[str]:
        return tags_from_scores(self.scores(text))


@dataclass(frozen=True)
class TagResult:
    scores: dict[str, float]
    tags: list[str]
    latency_ms: float
    source: str  # "local" | "rules"


class FallbackTagger:
    """Primary tagger with RulesTagger as the safety net. Each result says which one answered."""

    def __init__(self, primary: Tagger | None, fallback: Tagger | None = None) -> None:
        self.primary = primary
        self.fallback: Tagger = fallback or RulesTagger()

    @property
    def kind(self) -> str:
        return getattr(self.primary, "name", "primary") if self.primary else "rules"

    def analyze(self, text: str) -> TagResult:
        start = time.perf_counter()
        if self.primary is not None:
            try:
                scores = self.primary.scores(text)
                return TagResult(
                    scores, tags_from_scores(scores), (time.perf_counter() - start) * 1000.0,
                    getattr(self.primary, "name", "primary"),
                )
            except Exception as exc:  # fail soft: the call must never lose its tagger
                log.warning("primary tagger failed (%s), using rules", type(exc).__name__)
        scores = self.fallback.scores(text)
        return TagResult(
            scores, tags_from_scores(scores), (time.perf_counter() - start) * 1000.0,
            getattr(self.fallback, "name", "rules"),
        )

    def scores(self, text: str) -> dict[str, float]:
        return self.analyze(text).scores

    def tag(self, text: str) -> list[str]:
        return self.analyze(text).tags


def build_tagger(
    kind: str, endpoint: str, model: str, timeout_s: float, prompt_file: str | None = None
) -> FallbackTagger:
    if kind == "local":
        primary = LocalModelTagger(endpoint, model, timeout_s, load_system_prompt(prompt_file or None))
        return FallbackTagger(primary)
    if kind != "rules":
        log.error("unknown TAGGER=%r, using rules", kind)
    return FallbackTagger(None)
