import pytest

from server.otp import (
    OTP_MAX_ATTEMPTS,
    OtpSession,
    extract_digits,
    find_relative,
    new_code,
    sms_text,
)


@pytest.mark.parametrize("text, digits", [
    ("4829", "4829"),
    ("the code is 4 8 2 9", "4829"),
    ("four eight two nine", "4829"),
    ("Four, eight, two, nine.", "4829"),
    ("forty eight twenty nine", "4829"),
    ("double four two nine", "4429"),
    ("for two two nine", "4229"),  # STT homophone inside a digit run
    ("oh one two three", "0123"),
    ("i want to talk to you", ""),
    ("i'm calling for you grandma", ""),
    ("four-eight-two-nine", "4829"),
])
def test_extract_digits(text, digits):
    assert extract_digits(text) == digits


def test_new_code_is_four_digits():
    for _ in range(50):
        code = new_code()
        assert len(code) == 4 and code.isdigit()


def session(code="4829") -> OtpSession:
    return OtpSession(relative="Lukas", numbers=["+4915100000001"], code=code)


def test_candidate_finds_the_code_inside_a_longer_turn():
    s = session()
    assert s.candidate("okay grandma the code is four eight two nine okay") == "4829"
    assert s.candidate("ok it says 1 2 4829") == "4829"


def test_candidate_ignores_turns_without_a_code():
    s = session()
    assert s.candidate("hello grandma it's me") is None
    assert s.candidate("i need 5000 euros today") is None
    assert s.candidate("one two") is None


def test_candidate_uses_the_last_four_digits_for_a_wrong_code():
    assert session().candidate("the code is 1 2 3 4") == "1234"


def test_two_wrong_attempts_fail():
    s = session()
    assert s.check_local("1111") == "pending" and s.attempts_left == 1
    assert s.check_local("2222") == "failed"
    assert s.attempts == OTP_MAX_ATTEMPTS


def test_wrong_then_right_verifies():
    s = session()
    s.check_local("1111")
    assert s.check_local("4829") == "verified"


def test_expiry(monkeypatch):
    s = session()
    assert not s.expired
    monkeypatch.setattr("server.otp.time.monotonic", lambda: s.started_at + 61)
    assert s.expired


def test_find_relative_by_name():
    rel = {"Lukas": "+491", "Lena": "+492"}
    assert find_relative("hey oma it's lukas", rel) == "Lukas"
    assert find_relative("hi grandma it's me", rel) is None


@pytest.mark.parametrize("heard, saved", [
    ("Hi, grandma. It's me, Lucas.", "Lukas"),
    ("it's sophie", "Sofie"),
    ("hi it's yannick", "Jannik"),
])
def test_find_relative_tolerates_stt_spelling(heard, saved):
    assert find_relative(heard, {saved: "+491", "Lena": "+492"}) == saved


def test_find_relative_does_not_match_unrelated_words():
    assert find_relative("i need to clean the house", {"Lena": "+492", "Lukas": "+491"}) is None


def test_sms_text_has_context_and_code():
    assert sms_text("4829", "Lukas") == (
        "Snitch: Oma is on a call with someone claiming to be you. "
        "If it's you, read her this code: 4829. If not, call her now."
    )
    assert "claiming to be family" in sms_text("4829", None)
