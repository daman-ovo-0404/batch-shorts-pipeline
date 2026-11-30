import pytest
from batch_shorts_pipeline.subtitle import align, clean, norm, split_text, timestamp


def test_original_script_survives_recognition_error():
    text = "Blue light. Doors open."
    parts = split_text(text, True, 20)
    words = [
        {"word": "blue", "start": 0.25, "end": 0.55},
        {"word": "right", "start": 0.55, "end": 1.0},
        {"word": "doors open", "start": 1.4, "end": 2.2},
    ]
    cues, stats = align(text, parts, words)
    assert [cue["text"] for cue in cues] == ["Blue light.", "Doors open."]
    assert cues[0]["start"] == 0.21
    assert cues[0]["end"] <= cues[1]["start"]
    assert cues[1]["start"] == 1.36
    assert 0.8 < stats["match_ratio"] < 1


@pytest.mark.parametrize("token", ["2.75", "Q-4.2/A_B", "R7/12"])
def test_punctuation_preserves_internal_tokens(token):
    text = f"展品，{token}！"
    assert clean(text, False) == f"展品 {token}"
    assert split_text(text, False, 20) == ["展品", token]


def test_wrap_english_at_spaces_and_keep_model_whole():
    text = "These lights use the AX-4.2 model."
    parts = split_text(text, False, 7)
    assert norm("".join(parts)) == norm(text)
    assert len(parts) > 1 and any("AX-4.2" in part for part in parts)


def test_low_match_and_short_duration_reported():
    parts = ["ABC", "DEFGHIJ"]
    cues, quality = align("ABCDEFGHIJ", parts, [{"word": "ADC", "start": 0, "end": 0.15}])
    assert quality["flags"] == ["low_match"]
    assert set(cues[1]["flags"]) == {"short_duration", "low_match"}
    assert cues[0]["end"] <= cues[1]["start"] < cues[1]["end"]
    assert timestamp(62.34) == "0:01:02.34"


@pytest.mark.parametrize(
    "words",
    [
        [{"word": "z", "start": 0, "end": 1}],
        [{"word": "a", "start": 0.5, "end": 0.7}, {"word": "b", "start": 0.1, "end": 0.2}],
        [{"word": "a", "start": 0, "end": float("nan")}],
    ],
)
def test_unusable_timing_rejected(words):
    with pytest.raises(ValueError):
        align("abc", ["abc"], words)


def test_keep_closing_quotes_with_the_spoken_sentence():
    text = "“Doors open!” Lights on."
    assert split_text(text, True, 20) == ["“Doors open!”", "Lights on."]


def test_leading_decimal_and_leading_punctuation():
    assert clean(" .5 seconds!", False) == ".5 seconds"
    assert split_text("!Ready?", True, 20) == ["!Ready?"]
