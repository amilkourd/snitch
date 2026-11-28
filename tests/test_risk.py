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
