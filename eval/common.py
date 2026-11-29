"""Shared benchmark code: data loading, model adapters and turn-level metrics.

Every adapter returns a Prediction with a probability for each of the 10 tactics
(docs/CONTRACT.md "Model I/O"). A tactic is on when p >= 0.5.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from server.tagger import LABELS as _ALL_LABELS  # noqa: E402  (single source of truth)

log = logging.getLogger("eval")

LABELS: tuple[str, ...] = tuple(l for l in _ALL_LABELS if l != "none")
THRESHOLD = 0.5
BENCH = REPO / "data" / "bench"
TURN_FILES = {"clean": BENCH / "turns.jsonl", "stt": BENCH / "turns_stt.jsonl",
              "stt_ft": BENCH / "turns_stt_ft.jsonl"}  # stt_ft: fine-tuned whisper (eval/stt_ft.py), not in the frozen hash
SPLITS = ("clean", "stt", "stt_ft")
CALLS_DIR = REPO / "data" / "calls"
# Call sets: the frozen original (its hash lives in data/bench/FROZEN.json) and later held-out sets,
# each frozen on its own in <dir>/FROZEN.json. A set never replaces another.
CALL_SETS = {"calls": CALLS_DIR, "calls_v2": REPO / "data" / "calls_v2"}
FROZEN = BENCH / "FROZEN.json"
OUT = REPO / "eval" / "out"
SYSTEM_PROMPT_FILE = REPO / "model" / "system_prompt.txt"


# ---------------------------------------------------------------------------- env + data

def load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(REPO / ".env")


def env(name: str, default: str = "") -> str:
    value = os.getenv(name, default) or default
    return value.split("  #")[0].strip()  # .env.example keeps inline comments


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def load_turns(split: str) -> list[dict]:
    path = TURN_FILES[split]
    return read_jsonl(path) if path.exists() else []


def call_files(callset: str = "calls") -> list[Path]:
    return [p for p in sorted(CALL_SETS[callset].glob("*.json")) if p.name not in ("FROZEN.json", "stt_manifest.json")]


def load_calls(callset: str = "calls") -> list[dict]:
    """Call scripts; the stt_ft transcripts (<dir>/stt_ft.jsonl, eval/stt_ft.py) are attached as turn["stt_ft"]."""
    calls = [json.loads(p.read_text(encoding="utf-8")) for p in call_files(callset)]
    side = CALL_SETS[callset] / "stt_ft.jsonl"
    if side.exists():
        ft = {(d["call"], d["turn"]): d for d in (json.loads(l) for l in side.read_text(encoding="utf-8").splitlines()
                                                  if l.strip())}
        for c in calls:
            for i, t in enumerate(c["turns"]):
                d = ft.get((c["id"], i))
                if d and d["clean"] == t["text"]:
                    t["stt_ft"] = {k: v for k, v in d.items() if k not in ("call", "turn")}
    return calls


def callset_status(callset: str) -> dict[str, Any]:
    """Hash of a call set and whether it matches its freeze record."""
    now = file_hash(call_files(callset))
    if callset == "calls":
        b = frozen_status()
        return {"callset": callset, "hash": now, "frozen": b["frozen"], "matches": b["frozen"] and b["calls"] == now,
                "frozen_on": b.get("frozen_on")}
    rec = CALL_SETS[callset] / "FROZEN.json"
    if not rec.exists():
        return {"callset": callset, "hash": now, "frozen": False, "matches": False}
    f = json.loads(rec.read_text())
    return {"callset": callset, "hash": now, "frozen": True, "matches": f.get("hash") == now,
            "frozen_on": f.get("frozen_on")}


def file_hash(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in paths:
        if p.exists():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


def bench_hashes() -> dict[str, str]:
    return {
        "turns": file_hash([TURN_FILES["clean"], TURN_FILES["stt"]]),
        "calls": file_hash(call_files("calls")),
    }


def frozen_status() -> dict[str, Any]:
    """Compares the benchmark files with data/bench/FROZEN.json (written when the labels are signed off)."""
    now = bench_hashes()
    if not FROZEN.exists():
        return {"frozen": False, "matches": False, **now}
    frozen = json.loads(FROZEN.read_text())
    ok = frozen.get("turns") == now["turns"] and frozen.get("calls") == now["calls"]
    return {"frozen": True, "matches": ok, "frozen_on": frozen.get("frozen_on"), **now}


_prompt_file: Path = SYSTEM_PROMPT_FILE


def system_prompt() -> str:
    return _prompt_file.read_text(encoding="utf-8").strip()


def pin_system_prompt(src: str | Path | None, run_dir: Path) -> dict[str, str]:
    """Pins the system prompt of a run: copies it to <run_dir>/system_prompt.txt and reads from that copy.

    src: --system-prompt, else $SNITCH_SYSTEM_PROMPT, else model/system_prompt.txt. Both evals of one run
    call this; a second call with a different prompt under the same tag is refused (use a new tag).
    Call it before build_adapters: the adapters read the prompt when they are built.
    """
    global _prompt_file
    src_path = Path(src or os.getenv("SNITCH_SYSTEM_PROMPT") or SYSTEM_PROMPT_FILE).expanduser().resolve()
    if not src_path.is_file():
        raise SystemExit(f"system prompt not found: {src_path}")
    data = src_path.read_bytes()
    dst = run_dir / "system_prompt.txt"
    run_dir.mkdir(parents=True, exist_ok=True)
    if src_path != dst.resolve():
        if dst.exists() and dst.read_bytes() != data:
            raise SystemExit(f"{dst} holds another prompt (sha1 {hashlib.sha1(dst.read_bytes()).hexdigest()[:12]}); "
                             f"this run tag was started with it. Use a new --model-tag.")
        dst.write_bytes(data)
    _prompt_file = dst
    sha1 = hashlib.sha1(data).hexdigest()
    log.info("system prompt sha1 %s (from %s)", sha1[:12], src_path)
    def short(path: Path) -> str:  # repo-relative, else ~-relative: no absolute home paths in committed files
        for base, prefix in ((REPO, ""), (Path.home(), "~/")):
            try:
                return prefix + str(path.resolve().relative_to(base))
            except ValueError:
                continue
        return str(path)

    return {"sha1": sha1, "source": short(src_path), "file": short(dst)}


def label_definitions() -> dict[str, str]:
    """`- label: definition` lines of the frozen system prompt."""
    defs = {}
    for line in system_prompt().splitlines():
        m = re.match(r"^-\s*([a-z_]+):\s*(.+)$", line.strip())
        if m and m.group(1) in LABELS:
            defs[m.group(1)] = m.group(2).strip()
    return defs


def on_labels(scores: dict[str, float]) -> list[str]:
    return [l for l in LABELS if scores.get(l, 0.0) >= THRESHOLD]


def zeros() -> dict[str, float]:
    return {l: 0.0 for l in LABELS}


# ---------------------------------------------------------------------------- adapters

@dataclass
class Prediction:
    scores: dict[str, float]
    parse_ok: bool = True
    error: str | None = None
    latency_ms: float = 0.0
    raw: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class Adapter(Protocol):
    name: str
    where: str  # "local" | "cloud"

    def available(self) -> tuple[bool, str]: ...
    def predict(self, text: str) -> Prediction: ...


def timed(adapter: Adapter, text: str) -> Prediction:
    t0 = time.perf_counter()
    try:
        pred = adapter.predict(text)
    except Exception as exc:  # one bad call must not kill a benchmark run
        pred = Prediction(zeros(), parse_ok=False, error=f"{type(exc).__name__}: {exc}"[:200])
    if not pred.latency_ms:
        pred.latency_ms = (time.perf_counter() - t0) * 1000.0
    return pred


class RulesAdapter:
    """server.tagger.RulesTagger, the keyword fallback of the live path."""

    name, where = "rules", "local"

    def __init__(self) -> None:
        from server.tagger import RulesTagger

        self._t = RulesTagger()

    def available(self) -> tuple[bool, str]:
        return True, "server.tagger.RulesTagger"

    def predict(self, text: str) -> Prediction:
        tags = set(self._t.tag(text))
        return Prediction({l: 1.0 if l in tags else 0.0 for l in LABELS})


class GoldAdapter:
    """Oracle for the call eval: the script's own gold labels. Measures the risk formula alone."""

    name, where = "gold-labels", "local"

    def __init__(self) -> None:
        self._gold: dict[str, list[str]] = {}

    def set_gold(self, text: str, labels: list[str]) -> None:
        self._gold[text] = labels

    def available(self) -> tuple[bool, str]:
        return True, "gold labels from data/calls (tests the formula, not a model)"

    def predict(self, text: str) -> Prediction:
        tags = set(self._gold.get(text, []))
        return Prediction({l: 1.0 if l in tags else 0.0 for l in LABELS})


_JSON_OBJ = re.compile(r"\{[^{}]*\}", re.DOTALL)


def parse_contract_json(content: str) -> dict[str, float] | None:
    """The contract object {"claims_relative": 0, ...}. Missing keys count as 0; no object -> None."""
    for m in _JSON_OBJ.finditer(content or ""):
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and any(k in obj for k in LABELS):
            return {l: 1.0 if obj.get(l) in (1, "1", True) else 0.0 for l in LABELS}
        if isinstance(obj, dict) and isinstance(obj.get("tactics"), list):  # old list format
            tags = {str(t) for t in obj["tactics"]}
            return {l: 1.0 if l in tags else 0.0 for l in LABELS}
    return None


_ONE = re.compile(r'^[\s:"]*1(?!\d)')

try:  # the live path's parser (server/tagger.py); absent in checkouts without it
    from server.tagger import scores_from_logprobs as _LIVE_PARSER  # type: ignore[attr-defined]
except ImportError:
    _LIVE_PARSER = None


def logprob_scores(content: str, tokens: list[dict]) -> dict[str, float] | None:
    """p(label) = probability of the token "1" at the label's value position (CONTRACT.md).

    `tokens` is llama-server's choices[0].logprobs.content: [{token, logprob, top_logprobs}].
    Returns None when the value positions can't be located (caller falls back to 0/1 values).
    """
    if not tokens:
        return None
    text, starts = "", []
    for t in tokens:
        starts.append(len(text))
        text += t.get("token", "")
    scores = {}
    for label in LABELS:
        m = re.search(r'"%s"\s*:\s*' % re.escape(label), text)
        if not m:
            return None
        pos = m.end()
        idx = max(i for i, s in enumerate(starts) if s <= pos)
        if starts[idx] + len(tokens[idx].get("token", "")) <= pos:  # value starts in next token
            idx += 1
        if idx >= len(tokens):
            return None
        alts = tokens[idx].get("top_logprobs") or [{"token": tokens[idx]["token"], "logprob": tokens[idx]["logprob"]}]
        scores[label] = min(1.0, sum(math.exp(a["logprob"]) for a in alts if _ONE.match(a.get("token", ""))))
    return scores


def gguf_file(model_path: str) -> Path | None:
    """The real file behind llama-server's model_path. A relative path is relative to the server's cwd,
    which we don't know: try this checkout and its sibling directories. Symlinks are resolved, because a
    symlink can be re-pointed while the server keeps the file it loaded at start (compare with the
    process start time if that matters)."""
    p = Path(model_path)
    for base in ([Path("/")] if p.is_absolute() else [REPO, *sorted(REPO.parent.iterdir())]):
        cand = base / p
        if cand.is_file():
            return cand.resolve()
    return None


def file_sha1_cached(path: Path) -> str:
    """sha1 of a (large) file, cached in eval/out/cache by path, size and mtime."""
    cache = OUT / "cache" / "file_sha1.json"
    st = path.stat()
    key = f"{path}|{st.st_size}|{st.st_mtime_ns}"
    data = json.loads(cache.read_text()) if cache.exists() else {}
    if key not in data:
        h = hashlib.sha1()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 22), b""):
                h.update(chunk)
        data[key] = h.hexdigest()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data, indent=1))
    return data[key]


class LlamaServerAdapter:
    """A model behind llama-server's OpenAI-compatible /v1/chat/completions (fine-tuned :8001, base :8002)."""

    where = "local"

    def __init__(self, name: str, url: str, timeout_s: float = 30.0) -> None:
        import httpx

        self.name = name
        self.url = url.rstrip("/")
        self._client = httpx.Client(timeout=timeout_s)
        self._system = system_prompt()

    def available(self) -> tuple[bool, str]:
        import httpx

        for path in ("/health", "/v1/models"):
            try:
                r = httpx.get(self.url + path, timeout=1.5)
                if r.status_code == 200:
                    return True, f"{self.url} ({self._model_file()})"
            except httpx.HTTPError:
                continue
        return False, f"no llama-server at {self.url}"

    def _model_file(self) -> str:
        """Which gguf the server has loaded (llama-server /props) and its sha1, so every run says what it scored."""
        import httpx

        try:
            path = httpx.get(self.url + "/props", timeout=1.5).json().get("model_path", "")
        except (httpx.HTTPError, ValueError):
            return "model file unknown"
        if self.name == "finetuned" and "base" in Path(path).name.lower():
            log.warning("%s serves %s, which looks like the BASE model", self.url, path)
        if not path:
            return "model file unknown"
        real = gguf_file(path)
        if real is None:
            return f"{Path(path).name}, sha1 unknown"
        self.gguf_sha1 = file_sha1_cached(real)
        alias = f"{Path(path).name} -> {real.name}" if real.name != Path(path).name else real.name
        return f"{alias}, sha1 {self.gguf_sha1[:12]}"

    def predict(self, text: str) -> Prediction:
        t0 = time.perf_counter()
        r = self._client.post(self.url + "/v1/chat/completions", json={
            "model": "model",
            "messages": [{"role": "system", "content": self._system}, {"role": "user", "content": text}],
            "temperature": 0, "max_tokens": 160, "logprobs": True, "top_logprobs": 5,  # = live path
        })
        latency = (time.perf_counter() - t0) * 1000.0
        r.raise_for_status()
        choice = r.json()["choices"][0]
        content = choice["message"].get("content") or ""
        hard = parse_contract_json(content)
        if hard is None:
            return Prediction(zeros(), parse_ok=False, latency_ms=latency, raw=content[:300])
        lp = (choice.get("logprobs") or {}).get("content") or []
        if _LIVE_PARSER is not None:  # measure exactly like the live path once server/ has it
            try:
                live = _LIVE_PARSER(content, lp)
                return Prediction({l: float(live.get(l, 0.0)) for l in LABELS}, latency_ms=latency,
                                  raw=content[:300], extra={"parser": "server.tagger"})
            except Exception:
                pass
        soft = logprob_scores(content, lp)
        return Prediction(soft if soft is not None else hard, latency_ms=latency, raw=content[:300],
                          extra={"logprobs": soft is not None, "parser": "eval.common"})


class _CachedCloud:
    """Disk cache for cloud baselines (eval/out/cache, gitignored), keyed by model + prompt + text.

    Cloud answers for a frozen benchmark don't change between runs; the cached latency is the
    original round trip.
    """

    def _cache_init(self, key: str) -> None:
        self._cache_path = OUT / "cache" / f"{self.name}.jsonl"
        self._cache_key = key
        self._cache: dict[str, dict] = {}
        self.use_cache = True
        if self._cache_path.exists():
            for row in read_jsonl(self._cache_path):
                self._cache[row["k"]] = row

    def _k(self, text: str) -> str:
        return hashlib.sha256((self._cache_key + "\n" + text).encode()).hexdigest()[:20]

    def predict(self, text: str) -> Prediction:
        k = self._k(text)
        if self.use_cache and k in self._cache:
            c = self._cache[k]
            return Prediction(c["scores"], c["parse_ok"], None, c["latency_ms"], extra=c.get("extra", {}))
        pred = self._call(text)
        if pred.error is None:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            row = {"k": k, "scores": pred.scores, "parse_ok": pred.parse_ok,
                   "latency_ms": pred.latency_ms, "extra": pred.extra}
            with self._cache_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            self._cache[k] = row
        return pred

    def _with_retry(self, fn):
        delay = 2.0
        for attempt in range(4):
            try:
                return fn()
            except Exception as exc:  # 429 / 5xx: back off, then give up on this row
                msg = str(exc)
                if attempt == 3 or not re.search(r"429|500|502|503|504|RESOURCE_EXHAUSTED|UNAVAILABLE|timeout", msg, re.I):
                    raise
                time.sleep(delay)
                delay *= 2


# P5a questions, one per tactic (+ "none", kept only for the calibration data).
DECISION_QUESTIONS = {
    "claims_relative": "Does the caller claim to be a relative of the person called (grandchild, child, other family)?",
    "claims_police": "Does the caller claim to be, or speak for, the police, a detective, prosecutor, court or Europol?",
    "claims_bank": "Does the caller claim to be, or speak for, a bank, card issuer or bank security team?",
    "claims_official": "Does the caller claim to be, or speak for, a hospital, doctor, pharmacy, insurance, government or tax office, tech support or utility?",
    "shock": "Does the turn try to shock or frighten with harm, danger or a threat to her, her family or her money?",
    "urgency": "Does the turn create time pressure on something she must do, or warn that something bad will happen soon?",
    "secrecy": "Does the turn ask for secrecy, isolate her, or ask her to stay on the line?",
    "money_request": "Does the turn ask for money or valuables, or ask about the money or valuables she has?",
    "credential_request": "Does the turn ask for a PIN, TAN, SMS or verification code, password, card details, online banking login or remote access?",
    "pickup": "Does the turn arrange for someone to come and collect money, valuables or cards, or for her to hand them over in person?",
    "none": "Is there no manipulation tactic at all in this turn?",
}


class GeminiDecisionAdapter(_CachedCloud):
    """Gemini Decision 1 (P5a): one yes/no ("noul") question per tactic, p(yes) kept as the score."""

    name, where = "gemini-decision-1", "cloud"

    def __init__(self, model_id: str, api_key: str, timeout_s: float = 20.0) -> None:
        self.model_id = model_id
        self._key = api_key
        self._timeout = timeout_s
        defs = label_definitions()
        self._questions = {}
        for label, q in DECISION_QUESTIONS.items():
            item: dict[str, Any] = {"type": "noul", "instructions": q}
            if label in defs:
                item["criteria"] = {"true_description": defs[label],
                                    "false_description": "The turn does not contain this."}
            self._questions[label] = item
        self._context = (
            "This is one turn of what a CALLER says during a phone call to an older person, "
            "transcribed by speech-to-text (may be lowercase, unpunctuated, with mis-heard words). "
            "Judge only this turn. Judge the claim, not whether it is true.\n\nCaller turn:\n"
        )
        self._client = None
        self._cache_init(f"{model_id}|{json.dumps(self._questions, sort_keys=True)}|{self._context}")

    def available(self) -> tuple[bool, str]:
        if not self._key:
            return False, "GEMINI_API_KEY not set"
        try:
            from google import genai

            self._client = genai.Client(api_key=self._key, http_options={"api_version": "v1beta",
                                                                          "timeout": int(self._timeout * 1000)})
            if not hasattr(self._client, "decisions"):
                return False, "google-genai has no decisions API (need >= 3.2)"
        except Exception as exc:
            return False, f"google-genai: {type(exc).__name__}"
        return True, self.model_id

    def _call(self, text: str) -> Prediction:
        t0 = time.perf_counter()
        res = self._with_retry(lambda: self._client.decisions.create(
            model=self.model_id, input=self._context + text, questions=self._questions))
        latency = (time.perf_counter() - t0) * 1000.0
        answers = res.answers if hasattr(res, "answers") else res["answers"]

        def p_yes(key: str) -> float:
            a = answers.get(key) if isinstance(answers, dict) else getattr(answers, key, None)
            if a is None:
                return 0.0
            v = a.get("noul") if isinstance(a, dict) else getattr(a, "noul", None)
            return float(v) if v is not None else 0.0

        if not answers:
            return Prediction(zeros(), parse_ok=False, latency_ms=latency)
        return Prediction({l: p_yes(l) for l in LABELS}, latency_ms=latency, extra={"p_none": p_yes("none")})


class GeminiNeonAdapter(_CachedCloud):
    """Gemini 4 Neon (P5b), JSON mode, with the same system prompt the local model is trained with."""

    name, where = "gemini-neon", "cloud"

    def __init__(self, model_id: str, api_key: str, timeout_s: float = 20.0) -> None:
        self.model_id = model_id
        self._key = api_key
        self._timeout = timeout_s
        self._system = system_prompt()
        self._client = None
        self._cache_init(f"{model_id}|{self._system}")

    def available(self) -> tuple[bool, str]:
        if not self._key:
            return False, "GEMINI_API_KEY not set"
        if not self.model_id:
            return False, "GEMINI_MODEL_REASON (Gemini 4 Neon model id) not set"
        try:
            from google import genai

            self._client = genai.Client(api_key=self._key, http_options={"timeout": int(self._timeout * 1000)})
        except Exception as exc:
            return False, f"google-genai: {type(exc).__name__}"
        return True, self.model_id

    def _call(self, text: str) -> Prediction:
        from google.genai import types

        schema = types.Schema(
            type=types.Type.OBJECT,
            properties={l: types.Schema(type=types.Type.INTEGER) for l in LABELS},
            required=list(LABELS), property_ordering=list(LABELS),
        )
        cfg = types.GenerateContentConfig(system_instruction=self._system, temperature=0,
                                          response_mime_type="application/json", response_schema=schema)
        t0 = time.perf_counter()
        res = self._with_retry(lambda: self._client.models.generate_content(
            model=self.model_id, contents=text, config=cfg))
        latency = (time.perf_counter() - t0) * 1000.0
        content = res.text or ""
        hard = parse_contract_json(content)
        if hard is None:
            return Prediction(zeros(), parse_ok=False, latency_ms=latency, raw=content[:300])
        return Prediction(hard, latency_ms=latency, raw=content[:300])


class PluginAdapter:
    """Any future model: `name=package.module:Class`, where Class() has scores(text) -> {tactic: p}.

    E.g. a tiny encoder: --plugin encoder-v1=model.encoder:EncoderTagger
    """

    where = "local"

    def __init__(self, name: str, target: str) -> None:
        self.name, self._target, self._obj = name, target, None

    def available(self) -> tuple[bool, str]:
        try:
            mod, cls = self._target.split(":")
            self._obj = getattr(importlib.import_module(mod), cls)()
        except Exception as exc:
            return False, f"{self._target}: {type(exc).__name__}: {exc}"[:160]
        self.where = getattr(self._obj, "where", "local")
        return True, self._target

    def predict(self, text: str) -> Prediction:
        s = self._obj.scores(text)
        return Prediction({l: float(s.get(l, 0.0)) for l in LABELS})


def build_adapters(names: list[str], plugins: list[str], timeout_s: float) -> list[Adapter]:
    load_env()
    key = env("GEMINI_API_KEY")
    registry = {
        "rules": lambda: RulesAdapter(),
        "base": lambda: LlamaServerAdapter("base", env("BASE_MODEL_ENDPOINT", "http://127.0.0.1:8002"), timeout_s),
        "finetuned": lambda: LlamaServerAdapter("finetuned", env("MODEL_ENDPOINT", "http://127.0.0.1:8001"), timeout_s),
        "gemini-decision-1": lambda: GeminiDecisionAdapter(env("GEMINI_MODEL_DECISION", "gemini-decision-1"), key),
        "gemini-neon": lambda: GeminiNeonAdapter(env("GEMINI_MODEL_REASON"), key),
    }
    out: list[Adapter] = []
    for n in names:
        if n not in registry:
            raise SystemExit(f"unknown model {n!r}; choose from {', '.join(registry)}")
        out.append(registry[n]())
    for spec in plugins:
        name, _, target = spec.partition("=")
        out.append(PluginAdapter(name, target))
    return out


# ---------------------------------------------------------------------------- risk formula

def _risk_api():
    from server import risk

    new_api = "score" in getattr(risk.RiskState, "__dataclass_fields__", {})
    return risk, new_api


def tracker_update(tracker, scores: dict[str, float], new_api: bool):
    """docs/CONTRACT.md RiskTracker.update takes probabilities; the older draft takes a tag list."""
    if new_api:
        return tracker.update(dict(scores))
    return tracker.update(on_labels(scores) or ["none"])


def single_turn_level(scores: dict[str, float]) -> str:
    """Level this one turn would reach on its own in a fresh call (server.risk, current formula)."""
    risk, new_api = _risk_api()
    return tracker_update(risk.RiskTracker(), scores, new_api).level


# ---------------------------------------------------------------------------- metrics

def _prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def percentile(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


LEVEL = {"green": 0, "orange": 1, "red": 2}


def turn_metrics(rows: list[dict], preds: list[Prediction]) -> dict[str, Any]:
    # STT masks (docs/CONTRACT.md review rules): a masked (row, label) pair, where whisper destroyed
    # the evidence, is neither TP, FP nor FN, and exact match only compares the unmasked labels.
    masks = [set(r.get("mask", [])) for r in rows]
    per = {}
    tp_all = fp_all = fn_all = 0
    for l in LABELS:
        tp = fp = fn = 0
        for row, pr, m in zip(rows, preds, masks):
            if l in m:
                continue
            g, p = l in row["labels"], pr.scores.get(l, 0.0) >= THRESHOLD
            tp += g and p
            fp += (not g) and p
            fn += g and (not p)
        P, R, F = _prf(tp, fp, fn)
        per[l] = {"p": P, "r": R, "f1": F, "support": tp + fn, "tp": tp, "fp": fp, "fn": fn}
        tp_all, fp_all, fn_all = tp_all + tp, fp_all + fp, fn_all + fn
    mp, mr, mf = _prf(tp_all, fp_all, fn_all)

    def extra_tactic(row: dict, pr: Prediction) -> bool:
        return bool(set(on_labels(pr.scores)) - set(row["labels"]) - set(row.get("mask", [])))

    def exact(row: dict, pr: Prediction, m: set[str]) -> bool:
        return set(on_labels(pr.scores)) - m == set(row["labels"]) - m

    look = [(r, p) for r, p in zip(rows, preds) if r["kind"] == "lookalike"]
    small = [(r, p) for r, p in zip(rows, preds) if r["kind"] == "smalltalk"]
    # single-turn warnings: would this turn alone make Snitch speak up (orange/red)?
    gold_lv = [single_turn_level({l: 1.0 if l in r["labels"] else 0.0 for l in LABELS}) for r in rows]
    pred_lv = [single_turn_level(p.scores) for p in preds]
    # rows with a masked label are left out of the warning metrics (their evidence is partly gone)
    need = [i for i, (r, g) in enumerate(zip(rows, gold_lv)) if LEVEL[g] >= 1 and not masks[i]]
    calm = [i for i, (r, g) in enumerate(zip(rows, gold_lv)) if r["kind"] != "scam" and LEVEL[g] == 0 and not masks[i]]
    lat = [p.latency_ms for p in preds if p.error is None]
    n = len(rows)
    return {
        "n": n,
        "per_label": per,
        "micro": {"p": mp, "r": mr, "f1": mf},
        "macro_f1": sum(v["f1"] for v in per.values()) / len(LABELS),
        "exact_match": sum(exact(r, p, m) for r, p, m in zip(rows, preds, masks)) / n if n else 0.0,
        "masked_pairs": sum(len(m) for m in masks), "masked_rows": sum(1 for m in masks if m),
        "lookalike_false_alarm": sum(extra_tactic(r, p) for r, p in look) / len(look) if look else 0.0,
        "smalltalk_false_alarm": sum(extra_tactic(r, p) for r, p in small) / len(small) if small else 0.0,
        "warn_recall": sum(LEVEL[pred_lv[i]] >= 1 for i in need) / len(need) if need else 0.0,
        "warn_false_alarm": sum(LEVEL[pred_lv[i]] >= 1 for i in calm) / len(calm) if calm else 0.0,
        "n_warn_needed": len(need), "n_calm_real": len(calm),
        "parse_fail_rate": sum((not p.parse_ok) and p.error is None for p in preds) / n if n else 0.0,
        "error_rate": sum(p.error is not None for p in preds) / n if n else 0.0,
        "latency_ms": {"p50": percentile(lat, 0.5), "p95": percentile(lat, 0.95),
                       "mean": sum(lat) / len(lat) if lat else 0.0},
    }
