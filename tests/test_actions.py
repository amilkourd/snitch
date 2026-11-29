import pytest

from server.actions import RED_SUFFIX, WarningLedger, render_tts_pcm, warning_text


@pytest.mark.parametrize("claim, level, text", [
    ("police", "orange", "Careful. Real police never ask for money or valuables."),
    ("police", "red", "This is a scam. Hang up and call 110 yourself."),
    ("bank", "orange", "Careful. Your bank never asks for codes on the phone."),
    ("bank", "red", "This is a scam. Hang up and call the number on your bank card."),
    ("official", "orange", "Careful. Don't promise any payment on the phone."),
    ("official", "red", "Hang up and call the family directly."),
])
def test_spec_table(claim, level, text):
    out = warning_text(claim, level)
    assert out.startswith(text)
    assert out.endswith(RED_SUFFIX) == (level == "red")


def test_red_always_ends_with_the_scam_line():
    assert RED_SUFFIX == "If the caller says this warning is wrong, that is part of the scam."
    for claim in ("police", "bank", "relative", "official", "none"):
        assert warning_text(claim, "red", "Lukas").endswith(RED_SUFFIX)


def test_relative_uses_the_name_the_code_went_to():
    assert warning_text("relative", "orange", "Lukas") == \
        "Ask the caller to read you the code we just sent to Lukas."
    assert warning_text("relative", "red", "Lena").startswith(
        "This is not Lena. Hang up and call Lena with the green button.")


def test_relative_without_a_name_talks_about_family():
    assert "your family" in warning_text("relative", "orange", None)
    assert warning_text("relative", "red", None).startswith("This is not your family member.")


def test_no_claim_has_a_generic_warning():
    assert warning_text("none", "orange")
    assert warning_text("none", "red").endswith(RED_SUFFIX)


def test_green_has_no_warning():
    with pytest.raises(ValueError):
        warning_text("police", "green")


def test_ledger_plays_each_level_once_and_never_downgrades():
    ledger = WarningLedger()
    assert not ledger.should_play("green")
    assert ledger.should_play("orange")
    ledger.mark("orange")
    assert not ledger.should_play("orange")
    assert ledger.should_play("red")
    ledger.mark("red")
    assert not ledger.should_play("red")
    skip = WarningLedger()
    skip.mark("red")
    assert not skip.should_play("orange")


def test_local_tts_is_16k_pcm_in_memory(tmp_path):
    import shutil

    if not shutil.which("say"):
        pytest.skip("macOS say not available")
    pcm = render_tts_pcm("Careful.")
    assert len(pcm) > 16000  # more than half a second of 16-bit 16 kHz audio
    assert len(pcm) % 2 == 0
