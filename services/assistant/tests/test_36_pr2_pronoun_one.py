"""Row #36 PR 2, the user's make e2e-scripted run (2026-12-02): the cart journey's scripted
refusal "That one is out of stock, so I didn't add it." was replaced by the stock sentence. PR 2's
reach rule (a count, then up to 5 words, then a stock word) read the pronoun "one" in "that one" as
the count 1.
origin/main passed it. The fix: "one" right after that, this, the, which, each or another is a
pronoun; the number is left out and the stock words are still checked as polarity against the live
stock, as the size exemption does.

Every case is checked on the whole text and on the stream fed one character at a time."""

import pytest

from northwind_assistant.output_check import LiveValues, OutputCheck

STOCK = "I can only give stock from the live stock check."
VARIANT = "P0008-CHR-REL-M"


def live(on_hand: int) -> LiveValues:
    values = LiveValues()
    values.stock[VARIANT] = on_hand
    return values


def shown(text: str, values: LiveValues, *, stream: bool) -> str:
    check = OutputCheck(set(), [], live=values, region="US")
    for part in text if stream else [text]:
        check.feed(part)
    check.finish()
    return check.shown


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("text", "on_hand"),
    [
        ("That one is out of stock, so I didn't add it.", 0),  # the cart journey's refusal
        ("That one is out of stock.", 0),
        ("This one is in stock.", 5),
        ("The one in Charcoal is out of stock.", 0),
        ("Which one is in stock? This one is.", 5),
        ("Another one is in stock.", 5),
    ],
)
def test_a_pronoun_one_is_no_count(text: str, on_hand: int, stream: bool) -> None:
    assert shown(text, live(on_hand), stream=stream) == text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("text", "on_hand"),
    [
        ("That one is in stock.", 0),  # the polarity is still checked
        ("That one is out of stock.", 5),
        ("That one is out of stock.", -1),  # nothing checked this turn: nothing passes
        ("Only one is in stock.", 3),  # a count: not after a determiner
        ("We have one in stock.", 3),
        ("There is one left in stock.", 3),
        ("That one has 2 in stock.", 5),  # a count after the pronoun is still a count
    ],
)
def test_a_count_or_a_wrong_polarity_is_still_blocked(
    text: str, on_hand: int, stream: bool
) -> None:
    values = live(on_hand) if on_hand >= 0 else LiveValues()
    assert STOCK in shown(text, values, stream=stream)


# Scoped security review 4, F1 (medium, unsafe; 2026-12-02): "one" directly before a stock word is
# still 1 unit, and a count earlier in the clause is never skipped by a pronoun "one".
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "There's just the one left in size M.",
        "We only have that one in stock.",
        "That one remaining is a Charcoal M.",
        "Another one in stock is the Charcoal M.",
        "We have 2 of that one in stock.",
        "There are 3 of the one in Charcoal left.",
    ],
)
def test_f1_a_unit_one_or_an_earlier_count_is_still_checked(text: str, stream: bool) -> None:
    assert STOCK in shown(text, live(5), stream=stream)


# The scoped re-review of the F1 fix (2026-12-02): R1, a pronoun "one" only as the subject of
# is/was (optionally "in <word>" between), so a word between "one" and a stock word keeps it a
# count; R2, the clause before "one" read on the raw stream, so a list line held long in the
# stream decides as the whole text does.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "We only have the one still in stock.",
        "There's just the one we have left in size M.",
        "We have a few of the one in Charcoal in stock.",
        "That one that's left is a Charcoal M.",
        "- We have 2 of the Torrent jackets in navy, and that one is in stock, "
        + "with a hood that packs into its collar and taped seams on every panel " * 2
        + "\n- Next line.",
    ],
)
def test_r1_r2_only_one_as_the_subject_of_is_was_is_a_pronoun(text: str, stream: bool) -> None:
    assert STOCK in shown(text, live(5), stream=stream)


# The second re-review, N1 (low, unsafe; 2026-12-02): after a number is left out (a size, a
# measurement or a pronoun "one"), a negation in the rest is read ("That one isn't on hand": none).
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("text", "on_hand", "passes"),
    [
        ("That one isn't on hand.", 5, False),
        ("That one isn't on hand.", 0, True),
        ("That one is not left.", 5, False),
        ("That one is not left.", 0, True),
        ("Size 9 isn't on hand.", 5, False),
        ("Size 9 isn't on hand.", 0, True),
        ("That one isn't out of stock.", 5, False),  # a double negation: fail closed
    ],
)
def test_n1_a_negation_after_the_left_out_number_is_read(
    text: str, on_hand: int, passes: bool, stream: bool
) -> None:
    result = shown(text, live(on_hand), stream=stream)
    assert (result == text) is passes, result


# The second re-review's R2 pin, sharper: the count 50 to 64 characters before "one", on a list line
# held in the stream for more than 2L characters.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
def test_r2_a_count_far_back_on_a_long_list_line_is_read(stream: bool) -> None:
    text = (
        "- We have 2 of the Torrent rain jackets in deep navy blue, and that one is in stock, "
        + "with a hood that packs into its collar and taped seams on every panel " * 3
        + "\n- Next line."
    )
    assert STOCK in shown(text, live(5), stream=stream)


# Advisor finding 3 (2026-12-02): an input that shows R2 red on the code before its fix (aee43c3),
# found by searching distances: the count 44 characters before "one", 120 after it on the line.
# There the stream showed the unvouched "2" and the whole text blocked it.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
def test_r2_the_stream_and_the_whole_text_agree_on_a_far_count(stream: bool) -> None:
    filler = "with a hood that packs into its collar and taped seams on every panel and more "
    text = (
        "- We have 2 "
        + ("of the Torrent rain jackets in deep navy blue " * 2)[:44]
        + " and that one is in stock, "
        + (filler * 4)[:120]
        + "\n- Next line."
    )
    assert STOCK in shown(text, live(5), stream=stream)


# Scoped review 6, F3 (low, unsafe): after a left-out number, every negation word the module knows
# is read ("nowhere", "neither ... nor", "cannot"), not only n't, not and never.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "Size 9 is nowhere on hand.",
        "Size 9 is neither on hand nor on order.",
        "Size 9 cannot be on hand.",
        "That one is no longer on hand.",
    ],
)
def test_f3_any_negation_word_after_a_left_out_number_is_read(text: str, stream: bool) -> None:
    assert STOCK in shown(text, live(5), stream=stream)


# Scoped review 6, second round, N1 (low, unsafe): "without", "lack(s/ing)" and contractions with
# no apostrophe are negations too, after a left-out number.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    ["Size 9 is without stock.", "Size 9 lacks stock.", "Size 9 isnt on hand."],
)
def test_n1b_more_negation_words_after_a_left_out_number(text: str, stream: bool) -> None:
    assert STOCK in shown(text, live(5), stream=stream)


# Scoped review 7, S7-1 (low, unsafe; a regression from N1): a negation reverses the claim only when
# it governs the stock word (at most one word between); elsewhere it fails closed.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("text", "on_hand"),
    [
        ("Size 9 without a hood is on hand.", 0),
        ("Size 9, not the slim fit, is on hand.", 0),
        ("Size 9 lacking the drawstring is left.", 0),
        ("Size 9 couldnt be on hand.", 5),  # a contraction with no apostrophe
    ],
)
def test_s7_1_a_negation_that_does_not_govern_the_stock_word_fails_closed(
    text: str, on_hand: int, stream: bool
) -> None:
    assert STOCK in shown(text, live(on_hand), stream=stream)
