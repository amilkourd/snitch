"""Reference probabilities from the laptop's llama-server for the fixture scripts' caller turns.

Sends exactly what server/tagger.py LocalModelTagger sends (frozen prompt, temperature 0,
max_tokens 160, logprobs, top_logprobs 5) and prints p("1") per tactic in contract order, in the
same format as the app's [snitch-parity] log lines, so the two can be diffed.

    python3 mobile/scripts/parity_check.py --port 8003 scam_police_bail
"""
import argparse, json, math, re, subprocess, urllib.request
from pathlib import Path

TACTICS = ["claims_relative", "claims_police", "claims_bank", "claims_official", "shock", "urgency",
           "secrecy", "money_request", "credential_request", "pickup"]
VALUE_RE = re.compile(r'"(' + "|".join(TACTICS) + r')"\s*:\s*"?([01])')
MOBILE = Path(__file__).resolve().parent.parent


def prompt() -> str:
    src = (MOBILE / "src/generated/systemPrompt.ts").read_text()
    return json.loads(re.search(r"export const SYSTEM_PROMPT = (\".*\");", src).group(1))


def scores(port: int, sys_prompt: str, text: str) -> list[float]:
    body = {"messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": text}],
            "temperature": 0, "max_tokens": 160, "logprobs": True, "top_logprobs": 5}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    out = json.load(urllib.request.urlopen(req, timeout=30))["choices"][0]
    content = out["message"]["content"]
    toks = out["logprobs"]["content"]
    spans, pos, text_all = [], 0, ""
    for e in toks:
        spans.append((pos, pos + len(e["token"]), e)); text_all += e["token"]; pos += len(e["token"])
    p = {t: 0.0 for t in TACTICS}
    for m in VALUE_RE.finditer(text_all):
        idx = m.start(2)
        for s, e_, ent in spans:
            if s <= idx < e_:
                p[m.group(1)] = min(1.0, sum(math.exp(a["logprob"]) for a in ent["top_logprobs"] if a["token"].strip() == "1"))
                break
    return [p[t] for t in TACTICS]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8003)
    ap.add_argument("calls", nargs="+")
    a = ap.parse_args()
    sp = prompt()
    for cid in a.calls:
        call = json.loads(subprocess.run(["git", "show", f"benchmark:data/calls/{cid}.json"],
                                         capture_output=True, text=True, check=True, cwd=MOBILE).stdout)
        turns = [t["text"] for t in call["turns"] if t["speaker"] == "caller"]
        for i, t in enumerate(turns):
            print(f"[server-parity] {cid} turn={i} p=" + ",".join(f"{v:.4f}" for v in scores(a.port, sp, t)))


if __name__ == "__main__":
    main()
