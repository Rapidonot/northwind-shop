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
