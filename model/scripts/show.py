"""Print Distil rows compactly: index, labels that are 1, the caller turn."""
from __future__ import annotations

import json
import sys

SHORT = {"claims_relative": "REL", "claims_police": "POL", "claims_bank": "BANK", "claims_official": "OFF",
         "shock": "shock", "urgency": "urg", "secrecy": "secr", "money_request": "money",
         "credential_request": "cred", "pickup": "pick"}

for i, line in enumerate(open(sys.argv[1])):
    row = json.loads(line)
    msgs = row["messages"]
    user = next(m["content"] for m in msgs if m["role"] == "user")
    answer = msgs[-1]["content"]
    try:
        tags = [SHORT[k] for k, v in json.loads(answer).items() if v == 1]
    except Exception:
        tags = [f"UNPARSEABLE {answer!r}"]
    print(f"{i:3d} [{','.join(tags) or '-'}] {user}")
