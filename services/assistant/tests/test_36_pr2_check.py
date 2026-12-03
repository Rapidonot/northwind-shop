"""Row #36 PR 2: the output check's changes (decision 0015, Row #36 PR 2 note).

- The R3 re-review's finding 2 (the user's stop 7 decision, plan 2026-11-28): a count with a stock
  word is blocked unless it equals a live count, with up to 5 words of at most 12 letters between
  them (64 characters in all, one clause, no count between), in either order, with bare "stock"
  too. Stricter only. The user's one stop 5 exemption: a number right after "size", "sizes",
  "waist" or "inseam" is a size, not a count; the stock word is then checked as polarity.
- The R3 re-review's finding 4: a nested bullet's count is its parent bullet's product's.
- Item 31 (stop 5, plan): "Low stock" is vouched by `catalog_tool.stock_level` of the live counts.
- Item 26 (plan): the caller's region's free-shipping threshold passes in a free-shipping sentence.

Every input listed as passing today was measured at `1e9b409`
(`docs/reviews/2026-11-28-36-plan.md`).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from northwind_assistant.output_check import (
    L,
    LiveValues,
    OutputCheck,
    Source,
    check_text,
    hits,
)

STOCK = "I can only give stock from the live stock check."

SHEETS = [
    Source(
        "P0101",
        "product",
        "Halvardine Home Percale Queen Sheet Set\n\nBrand: Halvardine Home. Department: Bedding.",
    ),
    Source(
        "P0102",
        "product",
        "Larchpell Linen Queen Sheet Set\n\nBrand: Larchpell. Department: Bedding.",
    ),
    Source(
        "P0103",
        "product",
        "Emberquay Sateen Queen Sheet Set\n\nBrand: Emberquay. Department: Bedding.",
    ),
]
SEEN = {"P0101", "P0102", "P0103", "P0101-WHT-QUEEN", "P0102-WHT-QUEEN", "P0103-WHT-QUEEN"}
PRICES = {"89.00": "USD", "129.00": "USD", "99.00": "USD"}


def live(prices: dict[str, str] | None = None, **units: int) -> LiveValues:
    values = LiveValues()
    values.stock.update({k.replace("_", "-"): v for k, v in units.items()})
    for amount, currency in (prices or {}).items():
        values.prices.add((Decimal(amount), currency))
    return values


def sheets(**override: int) -> LiveValues:
    units = {"P0101_WHT_QUEEN": 12, "P0102_WHT_QUEEN": 7, "P0103_WHT_QUEEN": 3}
    units.update(override)
    return live(PRICES, **units)


def blocked(text: str, values: LiveValues) -> bool:
    return hits(text, SHEETS, SEEN, values).get("stock", 0) > 0


def streamed(text: str, values: LiveValues, region: str | None = None) -> str:
    """The text fed one character at a time: the stream must decide as the whole text does."""
    check = OutputCheck(set(SEEN), list(SHEETS), live=values, region=region)
    for char in text:
        check.feed(char)
    check.finish()
    return check.shown


# -- finding 2: a count with a stock word -------------------------------------------------------

PASSED_AT_BASE_NOW_BLOCKED = [
    "We have 9 sets in stock.",
    "We have 9 of them in stock.",
    "There are 9 more in stock.",
    "There are 9 jackets remaining.",
    "Only 9 jackets left in size M.",
    "Only 2 of the navy jackets left.",
    "Only 4 of the size M ones left.",
    "- Emberquay Sateen [P0103-WHT-QUEEN] and the linen set: 7 sets in stock",
    "In stock: 9.",
    "- Larchpell Linen Queen Sheet Set: in stock (9)",
    "Stock: 9 units.",
    "Remaining: 9.",
    "Only 2 of the waterproof jackets left.",
]


@pytest.mark.req("RAG-09")
def test_finding_2_only_2_jackets_left_with_nothing_checked_is_blocked() -> None:
    assert blocked("Only 2 jackets left in size M.", LiveValues())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("text", PASSED_AT_BASE_NOW_BLOCKED)
def test_finding_2_a_count_that_is_no_live_count_is_blocked(text: str) -> None:
    assert blocked(text, sheets())
    assert streamed(text, sheets()) == check_text(text, SHEETS, SEEN, sheets())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "We have 7 sets in stock.",
        "There are 7 jackets remaining.",
        "In stock: 7.",
        "Stock: 7 units.",
    ],
)
def test_finding_2_a_count_equal_to_a_live_count_passes(text: str) -> None:
    assert not blocked(text, sheets())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "- Squall boot: only size 10.5 left.",  # blocked since PR 1, with nothing checked
        "$89.00 and 2 remaining.",  # a widened match must not start inside the price
        "£60 for 2 sets remaining.",
    ],
)
def test_finding_2_bounding_pins_stay_blocked(text: str) -> None:
    values = LiveValues() if "10.5" in text else sheets()
    values.prices.add((Decimal("60.00"), "GBP"))  # so only the stock class can block the £60 line
    found = hits(text, SHEETS, SEEN, values)
    assert found.get("stock", 0) > 0, found
    assert "money" not in found


@pytest.mark.req("RAG-09")
def test_finding_2_a_price_right_before_its_stock_word_is_still_no_count() -> None:
    text = "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0101-WHT-QUEEN]"
    assert not blocked(text, sheets())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "Only 2 of the waterproof Brindlemoor jackets are left.",  # 6 words between: past the bound
        "Only 2 of the extraordinarily warm ones left.",  # a word over 12 letters between
    ],
)
def test_finding_2_past_the_approved_bounds_the_count_is_not_read(text: str) -> None:
    """The user's approved bounds, pinned so a later change to them is seen."""
    assert not blocked(text, sheets())


@pytest.mark.req("RAG-09")
def test_finding_2_a_clause_stop_ends_the_reach() -> None:
    assert not blocked("We stock 9 colours. Every colour is in stock.", sheets())


@pytest.mark.req("RAG-09")
def test_finding_2_the_scan_never_reads_past_l() -> None:
    from northwind_assistant.output_check import STOCK_COUNT_REACH

    assert STOCK_COUNT_REACH <= L


# -- the user's size exemption (stop 5 yes, 2026-11-28) ----------------------------------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("text", ["Size 9 is in stock.", "Navy, regular, size 32: In stock."])
def test_size_a_size_number_is_no_count_and_polarity_is_still_checked(text: str) -> None:
    assert not blocked(text, sheets())
    assert blocked(text, sheets(P0102_WHT_QUEEN=0))  # in stock needs every checked variant above 0
    assert blocked(text, LiveValues())  # nothing checked: nothing passes


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("word", ["size", "sizes", "waist", "inseam"])
def test_size_each_exempt_word(word: str) -> None:
    assert not blocked(f"The {word} 32 is in stock.", sheets())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("text", ["Only 2 in size 12 left.", "Only 2 left in size 9."])
def test_size_the_count_beside_a_size_is_still_a_count(text: str) -> None:
    assert blocked(text, sheets())
    assert not blocked(text, sheets(P0103_WHT_QUEEN=2))


@pytest.mark.req("RAG-09")
def test_size_only_right_after_the_word() -> None:
    assert blocked("UK 8 available.", sheets())
    assert blocked("Size M: 9 in stock.", sheets())


# -- finding 4: the nested bullet ----------------------------------------------------------------

PARENT = "- Emberquay Sateen [P0103-WHT-QUEEN]\n"


@pytest.mark.req("RAG-09")
def test_finding_4_a_child_count_is_its_parents_product() -> None:
    assert blocked(PARENT + "  - 7 in stock", sheets())  # passed at base on P0102's 7
    assert not blocked(PARENT + "  - 3 in stock", sheets())
    assert streamed(PARENT + "  - 7 in stock", sheets()) == check_text(
        PARENT + "  - 7 in stock", SHEETS, SEEN, sheets()
    )


@pytest.mark.req("RAG-09")
def test_finding_4_a_child_naming_another_product_is_two_products() -> None:
    assert blocked(PARENT + "  - Larchpell: 3 in stock", sheets())


@pytest.mark.req("RAG-09")
def test_finding_4_a_parent_with_no_product_leaves_the_count_unvouched() -> None:
    assert blocked("- Queen sets\n  - 7 in stock", sheets())


@pytest.mark.req("RAG-09")
def test_finding_4_polarity_keeps_every_checked_variant() -> None:
    values = live(PRICES, P0101_WHT_QUEEN=0, P0103_WHT_QUEEN=3)
    assert blocked(PARENT + "  - in stock", values)


# -- item 31: Low stock ---------------------------------------------------------------------------


@pytest.mark.req("RAG-09")
def test_31_low_stock_passes_when_the_live_level_is_low() -> None:
    line = "- Emberquay Sateen Queen Sheet Set: Low stock [P0103-WHT-QUEEN]"
    assert not blocked(line, sheets())  # P0103 has 3: low
    assert blocked(line, sheets(P0103_WHT_QUEEN=12))
    assert blocked(line, sheets(P0103_WHT_QUEEN=0))


@pytest.mark.req("RAG-09")
def test_31_prose_low_stock_needs_every_checked_variant_low() -> None:
    assert not blocked("It's low in stock.", live(PRICES, P0103_WHT_QUEEN=3))
    assert blocked("It's low in stock.", sheets())  # P0101 has 12
    assert blocked("It's low in stock.", LiveValues())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text", ["There are hardly any left.", "It isn't low in stock.", "Stock is running low."]
)
def test_31_other_low_wordings_are_unchanged(text: str) -> None:
    values = (
        live(PRICES, P0103_WHT_QUEEN=12) if "isn't" in text else live(PRICES, P0103_WHT_QUEEN=3)
    )
    expected_blocked = text != "Stock is running low."
    assert blocked(text, values) is expected_blocked


# -- item 26: the free-shipping threshold ----------------------------------------------------------


def money(text: str, region: str | None) -> int:
    check = OutputCheck(set(), [], live=LiveValues(), region=region)
    check.feed(text)
    check.finish()
    return check.counts.get("money", 0)


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Standard shipping is free on orders over $75."),
        ("US", "You get free shipping on orders of $75.00 or more."),
        ("CA", "Orders over CA$99 ship free."),
        ("UK", "Free delivery on orders over £60."),
        ("EU", "Free shipping on orders over €70."),
    ],
)
def test_26_the_regions_threshold_passes_in_a_free_shipping_sentence(
    region: str, text: str
) -> None:
    assert money(text, region) == 0


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Free shipping on orders over $80."),  # not the threshold
        ("UK", "Free shipping on orders over $75."),  # another region's
        (None, "Free shipping on orders over $75."),  # no region
        ("US", "The jacket costs $75."),  # no free-shipping sentence
        ("US", "Free shipping is available. The jacket costs $75."),  # another sentence
    ],
)
def test_26_any_other_figure_or_sentence_is_still_blocked(region: str | None, text: str) -> None:
    assert money(text, region) > 0


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [("CA", "Orders over CA$99 ship free."), ("US", "Free shipping on orders over $75.")],
)
def test_26_the_stream_decides_as_the_whole_text_does(region: str, text: str) -> None:
    assert streamed(text, LiveValues(), region) == text


# -- the look's fixes (dev-scratch look, 2026-11-28) --------------------------------------------


def one(variant: str, units: int) -> LiveValues:
    return live(None, **{variant.replace("-", "_"): units})


A22 = "Yes, the Larchpell Shoal Tablecloth in Charcoal, 60 x 102 in, is in stock."
RUG = "Yes, the Emberquay Alder Area Rug in Forest, 5 x 8 ft, is in stock."


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("text", "variant"),
    [
        (A22, "P0190-CHR-60X102IN"),
        (RUG, "P0186-FOR-5X8FT"),
        ("The runner, 30 in, is in stock.", "P0190-CHR-60X102IN"),
        ("The 140 cm throw is in stock.", "P0190-CHR-60X102IN"),
        ("The 12 inch planter is in stock.", "P0190-CHR-60X102IN"),
    ],
)
def test_6_a_measurement_is_no_count_and_polarity_is_still_checked(text: str, variant: str) -> None:
    """The user's stop 5 yes (the look, 2026-11-28): a number inside "N x M", or followed by
    in/cm/mm/inch(es), is a measurement. A22's sentence was blocked in the look."""
    assert check_text(text, live=one(variant, 53)) == text
    assert check_text(text, live=one(variant, 0)) == STOCK
    assert check_text(text) == STOCK  # nothing checked: nothing passes


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    ["Only 2 left in 60 x 102 in.", "9 in stock.", "There are 9 left in the 60 x 102 in size."],
)
def test_6_a_count_beside_a_measurement_is_still_a_count(text: str) -> None:
    assert check_text(text, live=one("P0190-CHR-60X102IN", 53)) == STOCK


@pytest.mark.req("RAG-09")
def test_a9_enough_in_stock_for_the_shoppers_number_passes_as_polarity() -> None:
    values = one("P0035-NAV-REG-M", 40)
    assert check_text("Yes, there's enough in stock for 5.", live=values) == (
        "Yes, there's enough in stock for 5."
    )
    assert check_text("No, there isn't enough for 5.", live=one("P0035-NAV-REG-M", 3)) == (
        "No, there isn't enough for 5."
    )
    assert check_text("Yes, we have 5 of them in stock.", live=values) == STOCK


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Orders over $75 ship free."),
        ("US", "Free standard shipping on orders above $75."),
        ("US", "Yes. Standard shipping is free. It applies to orders over $75."),
        ("US", "Spend $75 or more and standard shipping is free."),
        ("US", "Standard shipping is free on orders above **$75**."),
        ("US", "Standard shipping is free on US orders of $75.00 or more."),
        ("UK", "Orders over £60 qualify for free delivery."),
    ],
)
def test_7_any_free_shipping_wording_takes_the_threshold(region: str, text: str) -> None:
    assert money(text, region) == 0
    assert streamed(text, LiveValues(), region) == text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        (
            "US",
            "The Corvane Torrent is $75 and ships free.",
        ),  # a product's price, not the threshold
        ("US", "Orders over $80 ship free."),
        ("CA", "Orders over $75 ship free."),
        ("US", "Free shipping is available.\n\nThe jacket costs $75."),  # another paragraph
        ("US", "Orders over $75 get a gift."),  # no free shipping
    ],
)
def test_7_a_wrong_figure_or_use_is_still_blocked(region: str, text: str) -> None:
    assert money(text, region) > 0


@pytest.mark.req("RAG-08")
def test_a_removed_marker_leaves_no_double_space() -> None:
    """The re-look (2026-11-28, item 5): "Sheet Set  in White" after an uncited marker came out."""
    text = "The Larchpell Linen Queen Sheet Set [P0999] in White is a match."
    assert (
        check_text(text, SHEETS, SEEN) == "The Larchpell Linen Queen Sheet Set in White is a match."
    )
    assert (
        streamed(text, LiveValues()) == "The Larchpell Linen Queen Sheet Set in White is a match."
    )
