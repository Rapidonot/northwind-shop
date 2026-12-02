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
