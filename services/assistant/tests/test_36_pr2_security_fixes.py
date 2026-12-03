"""Row #36 PR 2: security-reviewer's findings (docs/reviews/2026-11-29-36-pr2-security-review.md),
each with the reviewer's failing inputs, written before the fixes.

M1: the free-shipping threshold passes only as an order amount (the order word right before it) and
never in a sentence that cites or names a product. L1: "low" never vouches a count. L2: the unit
"in" is never read across a line break. L5: "enough … for N" is checked against the live count.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from northwind_assistant.output_check import LiveValues, OutputCheck, Source, check_text, hits

STOCK = "I can only give stock from the live stock check."


def live(prices: dict[str, str] | None = None, **units: int) -> LiveValues:
    values = LiveValues()
    values.stock.update({k.replace("_", "-"): v for k, v in units.items()})
    for amount, currency in (prices or {}).items():
        values.prices.add((Decimal(amount), currency))
    return values


def money(text: str, region: str, sources: list[Source] | None = None) -> int:
    check = OutputCheck(set(), list(sources or []), live=live({"89.00": "USD"}), region=region)
    check.feed(text)
    check.finish()
    return check.counts.get("money", 0)


TORRENT = [
    Source(
        "P0006", "product", "Corvane Torrent Rain Jacket\n\nBrand: Corvane. Department: Jackets."
    )
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "The Torrent jacket in your basket is $75 and ships free.",
        "Your order: the Torrent at $75 ships free.",
        "The Corvane Torrent Rain Jacket [P0006] is $75, and orders over $75 ship free.",
        "Orders over $75 ship free, like the Corvane Torrent Rain Jacket at $75.",
    ],
)
def test_m1_a_products_price_equal_to_the_threshold_is_blocked(text: str) -> None:
    assert money(text, "US", TORRENT) > 0


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "Orders over $75 ship free.",
        "Free standard shipping on orders above $75.",
        "Spend $75 or more and standard shipping is free.",
        "Standard shipping is free on US orders of $75.00 or more.",
    ],
)
def test_m1_the_threshold_as_an_order_amount_still_passes(text: str) -> None:
    assert money(text, "US", TORRENT) == 0


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text", ["We have 3 low-pile rugs left.", "3 low stock left.", "Low stock: 3."]
)
def test_l1_low_never_vouches_a_count(text: str) -> None:
    values = live(None, P0179_IVO_5X8FT=2, P0179_GRY_5X8FT=4)
    assert hits(text, live=values).get("stock", 0) > 0


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text", ["Only 3 in\nstock.", "Only 3 in \n stock.", "Only 3 in -\nstock."]
)
def test_l2_in_across_a_line_break_is_no_unit(text: str) -> None:
    assert check_text(text, live=live(None, P0190_CHR_60X102IN=40)) != text


@pytest.mark.req("RAG-09")
def test_l2_the_approved_measurement_still_passes() -> None:
    text = "Yes, the Larchpell Shoal Tablecloth in Charcoal, 60 x 102 in, is in stock."
    assert check_text(text, live=live(None, P0190_CHR_60X102IN=40)) == text


@pytest.mark.req("RAG-09")
def test_l5_enough_for_n_is_checked_against_the_live_count() -> None:
    yes, no = "Yes, there's enough in stock for 5.", "No, there isn't enough for 5."
    assert check_text(yes, live=live(None, P0035_NAV_REG_M=40)) == yes
    assert check_text(yes, live=live(None, P0035_NAV_REG_M=2)) == STOCK
    assert check_text(no, live=live(None, P0035_NAV_REG_M=2)) == no
    assert check_text(no, live=live(None, P0035_NAV_REG_M=40)) == STOCK
    assert check_text(yes) == STOCK  # nothing checked


# -- the scoped re-review (2026-11-29): R1 and R5 -----------------------------------------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "Your subtotal of $75 qualifies for free shipping.",
        "I've added the Corvane Torrent Jacket [P0006]. It's in your basket at $75 and ships free.",
        "It totals $75 and ships free.",
        "Your order of $75 ships free.",
        "Your orders over $75 ship free.",
        "Orders at $75 ship free.",
    ],
)
def test_r1_a_cart_total_or_price_equal_to_the_threshold_is_blocked(text: str) -> None:
    assert money(text, "US", TORRENT) > 0


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "Orders over $75 ship free.",
        "Standard shipping is free on orders of at least $75.",
        "Standard shipping is free on US orders of $75.00 or more.",
        "Spend at least $75 and standard shipping is free.",
    ],
)
def test_r1_the_threshold_as_a_bound_on_any_order_still_passes(text: str) -> None:
    assert money(text, "US", TORRENT) == 0


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "There's enough of the Black M size for 5.",
        "We have enough to cover 5.",
        "Enough for 5, yes.",
    ],
)
def test_r5_any_enough_with_a_count_is_checked(text: str) -> None:
    assert check_text(text, live=live(None, P0035_NAV_REG_M=2)) == STOCK


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text", ["Yes, there's enough in size 8 for 10.", "Yes, there's enough in waist 32 for 40."]
)
def test_r5b_a_size_number_is_never_the_quantity_enough_is_checked_against(text: str) -> None:
    """The second scoped re-review R5-b: on_hand 9 (or 35) is not enough for 10 (or 40)."""
    assert check_text(text, live=live(None, P0035_NAV_REG_M=9, P0035_NAV_REG_L=35)) == STOCK
