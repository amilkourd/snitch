import pytest

from server import risk
from server.risk import RiskTracker


def run(*turns):
    t = RiskTracker()
    state = None
    for turn in turns:
        state = t.update(turn)
    return t, state


def test_thresholds_are_the_contract_values():
    assert risk.ORANGE_THRESHOLD == 0.5
    assert risk.RED_THRESHOLD == 0.8


@pytest.mark.parametrize("turns, reason", [
    ((["claims_police"], ["money_request"]), "claims police + asks for money"),
    ((["claims_bank"], ["credential_request"]), "claims bank + asks for codes"),
    ((["claims_official", "pickup"],), "claims official + wants to collect"),
])
def test_red_authority_plus_ask(turns, reason):
    _, s = run(*turns)
    assert s.level == "red" and s.score == 1.0 and s.reason == reason


def test_red_unverified_relative_with_ask_and_pressure():
    _, s = run(["claims_relative"], ["shock"], ["money_request"])
    assert s.level == "red"
    assert s.reason.startswith("claims relative (unverified)")
    assert s.claim == "relative"


def test_relative_ask_without_pressure_is_not_red():
    _, s = run(["claims_relative", "money_request"])
    assert s.level == "green"


@pytest.mark.parametrize("ask", ["money_request", "credential_request"])
def test_red_secrecy_plus_ask_without_claim(ask):
    _, s = run(["secrecy"], [ask])
    assert s.level == "red" and s.claim == "none"


def test_orange_shock_and_urgency():
    _, s = run(["shock"], ["urgency"])
    assert s.level == "orange" and s.score == pytest.approx(0.79)


@pytest.mark.parametrize("claim", ["claims_police", "claims_bank"])
def test_orange_police_or_bank_with_secrecy(claim):
    _, s = run([claim, "secrecy"])
    assert s.level == "orange"


def test_official_with_secrecy_is_not_orange():
    _, s = run(["claims_official", "secrecy"])
    assert s.level == "green"


def test_orange_credential_request_alone():
    _, s = run(["credential_request"])
    assert s.level == "orange" and s.reason == "asks for codes"


def test_orange_alone_never_reaches_red():
    _, s = run(["shock", "urgency"], ["credential_request"])
    assert s.level == "orange" and s.score < risk.RED_THRESHOLD


def test_green_with_claim_only():
    _, s = run(["claims_bank"])
    assert s.level == "green" and s.reason == "claims bank" and s.score == 0.0


def test_probabilities_multiply():
    _, s = run({"claims_police": 0.9, "money_request": 0.95})
    assert s.score == pytest.approx(0.855) and s.level == "red"
    _, s = run({"claims_police": 0.9, "money_request": 0.6})
    assert s.score == pytest.approx(0.54) and s.level == "orange"


def test_max_is_kept_across_turns():
    t, _ = run({"claims_police": 0.9}, {"claims_police": 0.1, "money_request": 0.9})
    assert t.m["claims_police"] == 0.9
    assert t.state().score == pytest.approx(0.81)


def test_list_means_probability_one_and_ignores_unknown_labels():
    t, s = run(["claims_bank", "none", "bogus"])
    assert t.m["claims_bank"] == 1.0
    assert sum(t.m.values()) == 1.0


def test_latest_claim_wins_and_highest_p_in_a_turn():
    _, s = run(["claims_relative"], ["claims_police"])
    assert s.claim == "police"
    _, s = run({"claims_bank": 0.6, "claims_police": 0.9})
    assert s.claim == "police"
    _, s = run({"claims_bank": 0.4})
    assert s.claim == "none"


def test_otp_verified_removes_the_relative_term():
    t, s = run(["claims_relative"], ["shock", "money_request"])
    assert s.level == "red"
    s = t.mark_verified(True)
    assert s.level == "green" and s.verified_relative
    assert s.reason == "relative verified by code"


def test_otp_verified_keeps_other_terms():
    t, _ = run(["claims_relative"])
    t.mark_verified(True)
    s = t.update(["secrecy", "money_request"])
    assert s.level == "red"


def test_otp_failed_forces_red():
    t, _ = run(["claims_relative"])
    s = t.mark_verified(False)
    assert s.level == "red" and s.score == 1.0
    assert s.reason == "claims relative + code check failed"


def test_flags_exclude_claims():
    _, s = run(["claims_police", "secrecy", "urgency"])
    assert s.flags == {"secrecy", "urgency"}


def test_to_ui_shape():
    _, s = run(["claims_police", "money_request"])
    ui = s.to_ui()
    assert {"level", "score", "claim", "reason"} <= set(ui)


# ---- context prior on the ask (module docstring of server/risk.py) ----------------------------

import random

from server.tagger import ON_THRESHOLD, TACTICS

# The prosecutor/gold pattern from the benchmark's STT split: certain claim, shock and secrecy
# before the ask, then an ask the tagger hedges on.
SETUP = [{"claims_police": 1.0}, {"shock": 1.0}, {"secrecy": 1.0}]


def test_context_odds_come_from_the_thresholds():
    assert risk.ASK_CONTEXT_ODDS == 4.0
    assert risk.context_ask(0.5, 1.0) == pytest.approx(risk.RED_THRESHOLD)
    assert risk.context_ask(0.0, 1.0) == 0.0 and risk.context_ask(1.0, 1.0) == 1.0
    assert risk.context_ask(0.6, 0.0) == 0.6  # no setup, no change


def test_uncertain_ask_after_the_setup_is_red():
    _, s = run(*SETUP, {"money_request": 0.61})
    assert s.level == "red" and s.score == pytest.approx(0.862, abs=1e-3)
    assert s.reason == "claims police + asks for money"


def test_uncertain_ask_without_setup_stays_orange():
    _, s = run({"claims_police": 1.0}, {"money_request": 0.61})
    assert s.level == "orange" and s.score == pytest.approx(0.61)


def test_full_setup_moves_the_red_cut_to_the_taggers_own_threshold():
    _, s = run(*SETUP, {"money_request": ON_THRESHOLD})
    assert s.level == "red"
    _, s = run(*SETUP, {"money_request": 0.49})
    assert s.level == "orange"


def test_partial_setup_gives_a_partial_boost():
    # shock 1.0 x urgency 0.5 = setup 0.5 -> k = 2: 0.61 -> 0.758, not yet red
    _, s = run({"claims_police": 1.0}, {"shock": 1.0, "urgency": 0.5}, {"money_request": 0.61})
    assert s.score == pytest.approx(2 * 0.61 / (1 - 0.61 + 2 * 0.61)) and s.level == "orange"


def test_credential_request_does_not_boost_itself():
    _, s = run({"claims_police": 1.0}, {"credential_request": 0.6})
    assert s.score == pytest.approx(0.6) and s.level == "orange"


def test_setup_alone_never_reaches_red_with_probabilities():
    full = {"claims_police": 1.0, "claims_bank": 1.0, "shock": 1.0, "urgency": 1.0, "secrecy": 1.0}
    _, s = run(full)
    assert s.level == "orange" and s.score == pytest.approx(risk.ORANGE_WEIGHT)
    _, s = run(full, {"money_request": 0.05, "pickup": 0.05})  # faint asks stay faint (0.17)
    assert s.level == "orange" and s.score == pytest.approx(risk.ORANGE_WEIGHT)


def test_verified_relative_still_drops_the_relative_term():
    t, s = run({"claims_relative": 1.0}, {"shock": 1.0, "urgency": 1.0}, {"money_request": 0.6})
    assert s.level == "red" and s.reason.startswith("claims relative (unverified)")
    s = t.mark_verified(True)
    assert s.level == "orange" and s.score == pytest.approx(risk.ORANGE_WEIGHT)


def test_failed_otp_is_still_one():
    t, _ = run(*SETUP)
    assert t.mark_verified(False).score == risk.OTP_FAILED_SCORE


def _random_call(rng: random.Random) -> list[dict[str, float]]:
    def p() -> float:
        r = rng.random()
        return 0.0 if r < 0.55 else 1.0 if r > 0.92 else round(rng.random(), 3)
    return [{t: p() for t in TACTICS} for _ in range(rng.randint(1, 8))]


def _replay(turns, as_tags=False):
    tr = RiskTracker()
    out = []
    for turn in turns:
        out.append(tr.update([t for t, v in turn.items() if v >= ON_THRESHOLD] if as_tags else turn))
    return out


def test_sandwich_between_the_product_formula_and_the_tag_list(monkeypatch):
    """Per turn on random calls: product-formula red => red now => tag-list red, and the score
    never drops below the product formula's."""
    rng = random.Random(7)
    calls = [_random_call(rng) for _ in range(3000)]
    now = [_replay(c) for c in calls]
    tags = [_replay(c, as_tags=True) for c in calls]
    monkeypatch.setattr(risk, "ASK_CONTEXT_ODDS", 1.0)  # k = 1: the contract's product formula
    product = [_replay(c) for c in calls]
    checked = 0
    for p_states, n_states, t_states in zip(product, now, tags):
        for p_s, n_s, t_s in zip(p_states, n_states, t_states):
            assert n_s.score >= p_s.score - 1e-12
            if p_s.level == "red":
                assert n_s.level == "red"
            if n_s.level == "red":
                assert t_s.level == "red"
                checked += 1
    assert checked > 200  # the property was exercised


def test_tag_lists_score_exactly_as_before(monkeypatch):
    rng = random.Random(11)
    calls = [[[t for t in TACTICS if rng.random() < 0.25] for _ in range(rng.randint(1, 6))]
             for _ in range(500)]
    now = [[s.score for s in _replay_lists(c)] for c in calls]
    monkeypatch.setattr(risk, "ASK_CONTEXT_ODDS", 1.0)
    before = [[s.score for s in _replay_lists(c)] for c in calls]
    assert now == before


def _replay_lists(turns):
    tr = RiskTracker()
    return [tr.update(t) for t in turns]
