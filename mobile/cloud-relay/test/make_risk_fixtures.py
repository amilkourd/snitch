"""Fixtures for test/risk.test.ts: random calls scored by the laptop's server/risk.py.

    uv run --with numpy python test/make_risk_fixtures.py /path/to/functions-worktree > test/risk_fixtures.json
"""
import json
import random
import sys

sys.path.insert(0, sys.argv[1])
from server.risk import TACTICS, RiskTracker  # noqa: E402

rng = random.Random(20261129)
cases = []
for c in range(400):
    tr = RiskTracker()
    steps = []
    for _ in range(rng.randint(1, 9)):
        r = rng.random()
        if r < 0.06:
            st = tr.mark_verified(rng.random() < 0.5)
            steps.append({"verify": st.verified_relative, "state": st.to_ui() | {"score_raw": st.score}})
            continue
        # mostly near-0/near-1 like the tagger, sometimes hedged
        scores = {}
        for t in TACTICS:
            x = rng.random()
            scores[t] = rng.choice([0.0, 0.0001, 0.003, 0.02]) if x < 0.7 else rng.choice([1.0, 0.9999, 0.97, rng.random()])
        if rng.random() < 0.1:
            scores = [t for t in TACTICS if rng.random() < 0.2]  # a tag list
        st = tr.update(scores)
        steps.append({"scores": scores, "state": st.to_ui() | {"score_raw": st.score}})
    cases.append(steps)
json.dump(cases, sys.stdout)
