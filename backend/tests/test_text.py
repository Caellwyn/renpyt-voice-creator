"""The text rules decide what counts as the same line, so they are pinned here."""
from voicecreator.renpy import text


def test_label_of():
    assert text.label_of("start_d36d1b28") == "start"
    assert text.label_of("my_long_label_0f275b39_2") == "my_long_label"
    assert text.label_of("odd") == "odd"


def test_display_text_strips_tags():
    assert text.display_text("Not a {i}literal{/i} push.") == "Not a literal push."
    assert text.display_text("{color=#f00}Red{/color} alert ") == "Red alert"
    assert text.display_text("Wait.{w} What?{p=0.5}Oh.") == "Wait. What? Oh."
    assert text.display_text("A literal {{brace} and [[bracket]") == "A literal {brace} and [bracket]"


def test_emphasis():
    assert text.emphasis("{i}one{/i} and {b}two{/b}") == ["one", "two"]
    assert text.emphasis("plain") == []


def test_flags():
    assert text.has_variable("Hey, [amimaster]!")
    assert not text.has_variable("An escaped [[bracket]")
    assert text.has_tags("{i}x{/i}")
    assert not text.has_tags("{{not a tag")


def test_skip_reason():
    assert text.skip_reason("......") == "no speakable words"
    assert text.skip_reason("57 65 6c 63 6f 6d 65") == "hex string"
    assert text.skip_reason(".....i?") == "word fragment"
    assert text.skip_reason("...sei?") == "word fragment"
    assert text.skip_reason("Hah...") is None


def test_spoken_text():
    assert text.spoken_text("death...with") == "death... with"
    assert text.spoken_text("Well.......") == "Well..."
    assert text.spoken_text("where I even live or-") == "where I even live or,"
    assert text.spoken_text("your life after all- and what") == "your life after all, and what"
    assert text.spoken_text("I’ve “been”") == "I've \"been\""
