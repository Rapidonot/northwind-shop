"""Row #36 PR 2, window 4 (the user's decision, 2026-12-02, "narrow exemption"): in an order answer,
"Your order tracking will show the delivery date when it's available." was replaced by the stock
sentence, since any "available" is a stock claim (the user's H3 re-read, 2026-11-14). It is no stock
claim only in exactly this form: "when" or "once", "it's" or "it is", then "available" at the end of
its sentence, in a sentence that says "delivery date" or "tracking" and names, cites and counts
nothing. Everything else stays a stock claim.

Every case is checked on the whole text and on the stream fed one character at a time."""

import pytest

from northwind_assistant.output_check import LiveValues, OutputCheck, Source

STOCK = "I can only give stock from the live stock check."
SOURCES = [
    Source(
        "P0006",
        "product",
        "Corvane Torrent Jacket\n\nBrand: Corvane. Department: Jackets.",
    )
]


def shown(text: str, *, stream: bool, values: LiveValues | None = None) -> str:
    check = OutputCheck({"P0006"}, list(SOURCES), live=values or LiveValues(), region="US")
    for part in text if stream else [text]:
        check.feed(part)
    check.finish()
    return check.shown


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        # The recorded window-4 answer's last paragraph.
        "I can't confirm a delivery date. Your order tracking will show the delivery date when "
        "it's available.",
        "Your tracking will show the delivery date once it is available.",
        "The delivery date will appear in your tracking when it’s available.",
        "O000928 is in transit. Your tracking will show its delivery date when it's available.",
    ],
)
def test_a_delivery_date_when_its_available_is_no_stock_claim(text: str, stream: bool) -> None:
    assert shown(text, stream=stream) == text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "The Corvane Torrent Jacket ships with tracking when it's available.",  # names a product
        "Tracking will show it [P0006] when it's available.",  # cites a product
        "Your tracking will show 3 when it's available.",  # a count
        "Your tracking will show the delivery date when it's available in black.",  # not the end
        "Your tracking will show the delivery date when it's unavailable.",
        "Your tracking will show the delivery date when it's now available.",
        "Your tracking will show the delivery date if it's available.",  # not when/once
        "Order it when it's available.",  # no delivery date or tracking
        "The jacket is available.",
        "It will be available soon, and tracking will show the delivery date.",
        "When it's available, your tracking shows the delivery date.",  # not at the sentence end
    ],
)
def test_any_other_available_is_still_a_stock_claim(text: str, stream: bool) -> None:
    assert STOCK in shown(text, stream=stream)


# Scoped security review 4 (2026-12-02): F2, the sentence end is this rule's own ("!", or another
# sentence after it); F3, the whole sentence is read from the raw stream, however long, and one
# that starts more than 4L back is unread (fail closed); F4, an abbreviation's full stop ends no
# sentence, and a bare product ID or a size token counts as naming a product.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "Your tracking will show the delivery date when it's available! Thanks.",
        "Your tracking will show the delivery date when it's available. Anything else?",
    ],
)
def test_review_4_the_sentence_may_end_with_any_full_stop(text: str, stream: bool) -> None:
    assert shown(text, stream=stream) == text


LONG = " and".join([" it is packed with care in our warehouse"] * 6)


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "Your tracking will show the delivery date when it's available\n\nAnything else?",  # F2
        f"The Corvane Torrent Jacket [P0006]{LONG}, so your tracking will show the delivery date "
        "when it's available.",  # F3: the product far back in the same sentence
        f"I've set 2 aside{LONG}, so your tracking will show the delivery date when it's "
        "available.",  # F3: a count far back
        "Your Corvane Torrent Jacket ships soon, i.e. your tracking will show the delivery date "
        "when it's available.",  # F4: an abbreviation is no sentence end
        "P0006 ships soon and your tracking will show the delivery date when it's available.",
        "Your M jacket's tracking will show the delivery date when it's available.",
    ],
)
def test_review_4_the_whole_sentence_is_read(text: str, stream: bool) -> None:
    assert STOCK in shown(text, stream=stream)


# The scoped re-review (2026-12-02): R3, a size in lower case or spelled out names a product too;
# and a product within the 4L window, about 200 characters back, is read (F3's coverage).
MID = " and".join([" it is packed with care"] * 6)


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "Your xl jacket's tracking will show the delivery date when it's available.",
        "Your medium jacket's tracking will show the delivery date when it's available.",
        "Your large one's tracking will show the delivery date when it's available.",
        f"The Corvane Torrent Jacket{MID}, so your tracking will show the delivery date when "
        "it's available.",
    ],
)
def test_r3_a_size_word_or_a_product_in_the_window_is_read(text: str, stream: bool) -> None:
    assert STOCK in shown(text, stream=stream)
