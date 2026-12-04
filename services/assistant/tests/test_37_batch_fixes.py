"""Row #37, fixes found in the batch's recording windows (2026-12-03/04), fail-first.

assistant-smoke (the user's decision at stop 5, "Accept the word order"): the re-recorded price
answer says "Standard shipping on orders above $75 is free.", the true, code-given US threshold. The
free-shipping exemption (row #36 PR 2, item 26) read "free on orders above $75" and "orders above
$75 ship free" but not this word order. Now it does, with every other guard unchanged: the shopper's
region's own figure in its currency, an order-amount lead, no possessive, no other figure passed.
"""

from __future__ import annotations

import pytest

from northwind_assistant.output_check import FIXED_SENTENCES, OutputCheck, check_text

pytestmark = pytest.mark.req("RAG-09")

MONEY = FIXED_SENTENCES["money"]


def streamed(text: str, size: int, region: str) -> str:
    check = OutputCheck(set(), [], region=region)
    for i in range(0, len(text), size):
        check.feed(text[i : i + size])
    check.finish()
    return check.shown


KEPT = [
    ("Standard shipping on orders above $75 is free.", "US"),  # the smoke answer's sentence
    ("Shipping on orders over $75 is free.", "US"),
    ("Standard delivery on all orders over $75.00 is free.", "US"),
    ("Standard shipping on orders over £60 is free.", "UK"),
]


@pytest.mark.parametrize(("text", "region"), KEPT)
def test_the_threshold_in_this_word_order_passes(text: str, region: str) -> None:
    assert check_text(text, region=region) == text
    for size in (1, 2, 5, 13, 64):
        assert streamed(text, size, region) == text, size


@pytest.mark.parametrize(
    ("text", "region"),
    [
        ("Standard shipping on orders above $80 is free.", "US"),  # not the region's figure
        ("Standard shipping on orders above $75 is free.", "UK"),  # another region's
        ("Standard shipping on your orders above $75 is free.", "US"),  # a possessive lead
        ("Shipping on the Torrent at $75 is free.", "US"),  # a product's price, no order amount
        ("Standard shipping on orders above $75 is quick.", "US"),  # no free-shipping wording
    ],
)
def test_every_other_guard_still_blocks(text: str, region: str) -> None:
    assert MONEY in check_text(text, region=region)


def test_the_smoke_answer_passes_whole() -> None:
    """test_smoke_e2e's re-recorded first answer, with the live price vouched separately (the
    check's live-price exemption is not under test here, so the price sentence is left out)."""
    text = (
        "Standard shipping on orders above $75 is free.\n\n"
        "Would you like me to add it to your bag? If so, tell me your size."
    )
    assert check_text(text, region="US") == text
