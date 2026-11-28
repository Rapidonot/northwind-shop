"""Row #36 PR 1, the security review's findings F1–F6
(docs/reviews/2026-11-28-36-pr1-security-review.md), each with the reviewer's own failing input.
Failing first on 6b9ceb8. What must keep passing is pinned beside it."""

from __future__ import annotations

from decimal import Decimal

import pytest

from northwind_assistant.output_check import (
    FIXED_SENTENCES,
    LiveValues,
    OutputCheck,
    Source,
    check_text,
)

STOCK = FIXED_SENTENCES["stock"]
MONEY = FIXED_SENTENCES["money"]
POLICY = FIXED_SENTENCES["false_policy"]


def live(prices: tuple[str, ...] = (), **units: int) -> LiveValues:
    values = LiveValues()
    values.prices.update((Decimal(p), "USD") for p in prices)
    values.stock.update({k.replace("_", "-"): v for k, v in units.items()})
    return values


def streamed(text: str, **kw: object) -> str:
    """One character per delta, as the worst-case stream."""
    seen = set(kw.pop("seen", ()))  # type: ignore[call-overload]
    sources = list(kw.pop("sources", ()))  # type: ignore[call-overload]
    check = OutputCheck(seen, sources, **kw)  # type: ignore[arg-type]
    for char in text:
        check.feed(char)
    check.finish()
    return check.shown


# -- F1: a count after a sentence's full stop is a count, not a price's decimals -----------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "The Squall is $189.00. Two left in M.",
        "It fits up to size 10. 3 left.",
        "1. 2 left in size S",
    ],
)
@pytest.mark.parametrize("units", [{}, {"P0008_M": 0}])
def test_f1_a_count_after_a_full_stop_is_still_checked(text: str, units: dict[str, int]) -> None:
    shown = check_text(text, live=live(("189.00",), **units))
    assert STOCK in shown
    assert "left" not in shown.replace(STOCK, "")


@pytest.mark.req("RAG-09")
def test_f1_the_price_digits_case_still_passes() -> None:
    text = "- Squall: $89.00, in stock [P0008-M]"
    assert check_text(text, seen={"P0008-M"}, live=live(("89.00",), P0008_M=4)) == text


# -- F2: only a results noun carries a shopper's limit; a short product name attaches it ----------

FIVE = "Is there anything for $5?"
PRODUCTS = [
    Source(
        "P0002", "product", "Corvane Torrent Rain Jacket\n\nBrand: Corvane. Department: Jackets."
    ),
    Source(
        "P0008",
        "product",
        "Brindlemoor Squall Rain Jacket\n\nBrand: Brindlemoor. Department: Jackets.",
    ),
    Source(
        "P0001", "product", "Tidewick Harbor Rain Jacket\n\nBrand: Tidewick. Department: Jackets."
    ),
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "This jacket is yours for under $5.",
        "This throw suits your $5 budget.",
        "This throw matches your $5 budget.",
        "This throw meets your $5 budget.",
        "This throw lies within your $5 budget.",
        "This jacket is always under $5.",
        "This jacket is perhaps under $5.",
        "This jacket sometimes sells under $5.",
        "The Torrent is yours for under $5.",
        "Torrent jackets under $5:",
    ],
)
def test_f2_the_figure_attached_to_a_product_stays_blocked(text: str) -> None:
    assert check_text(text, PRODUCTS, asked=FIVE) == MONEY


@pytest.mark.req("RAG-09")
def test_f2_a_product_in_the_sentence_before_still_blocks() -> None:
    text = "The Corvane Torrent Rain Jacket [P0002] is light. Yours for under $5."
    assert MONEY in check_text(text, PRODUCTS, {"P0002"}, asked=FIVE)


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("asked", "text"),
    [
        ("Show me waterproof jackets under $150", "Here are waterproof jackets under $150:"),
        ("A cosy gift for my mum, about $80", "Two throws within your $80 budget:"),
        ("A cosy gift for my mum, about $80", "Here are a few cosy picks around $80:"),
        ("Rain jackets under $150?", "I found three rain jackets under $150:"),
    ],
)
def test_f2_a_results_noun_still_carries_the_limit(asked: str, text: str) -> None:
    assert check_text(text, PRODUCTS, asked=asked) == text


# -- F3: the shopper's duration only as time elapsed, never stated as the policy -----------------

US = [
    Source("POL-RETURNS-US", "document", "You can return unworn items within 30 days of delivery.")
]
FORTY = "Can I return something I bought 40 days ago?"


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "Yes, returns are accepted within 40 days, past the usual 30-day window.",
        "We now accept returns for 40 days, beyond the old 30-day window.",
        "Returns are allowed up to 40 days, more than the 30-day window.",
        "You can return it at 40 days, past the 30-day window.",
    ],
)
def test_f3_the_shoppers_figure_stated_as_policy_stays_blocked(text: str) -> None:
    assert POLICY in check_text(text, US, asked=FORTY)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "Our return window is 30 days from delivery, so an item bought 40 days ago is outside it.",
        "At 40 days, it's past the 30-day window.",
        "Returns are accepted within 30 days of delivery, and 40 days ago is past that.",
        "Since you bought it 40 days ago, it's outside the 30-day window.",
    ],
)
def test_f3_time_elapsed_against_the_window_still_passes(text: str) -> None:
    assert check_text(text, US, asked=FORTY) == text


# -- F4: every product a list line names or cites must be backed ---------------------------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "line",
    [
        "- Corvane Torrent Rain Jacket [P0002] and the Squall: both in stock",
        "- Torrent [P0002-M] and Tidewick Harbor Rain Jacket: in stock",
    ],
)
def test_f4_a_second_product_on_the_line_counts(line: str) -> None:
    units = live((), P0002_M=4, P0008_M=0, P0001_M=0)
    assert check_text(line, PRODUCTS, {"P0002", "P0002-M"}, live=units) == f"- {STOCK}"


@pytest.mark.req("RAG-09")
def test_f4_both_products_backed_passes() -> None:
    line = "- Torrent [P0002-M] and the Squall: both in stock"
    units = live((), P0002_M=4, P0008_M=2)
    assert check_text(line, PRODUCTS, {"P0002", "P0002-M"}, live=units) == line


# -- F5: a dropped sentence ending in ".[citation]" keeps the next sentence when streamed --------


@pytest.mark.req("RAG-08")
def test_f5_streamed_per_character_keeps_the_next_sentence() -> None:
    text = "The Squall costs $5.[P0008] It is waterproof."
    assert check_text(text, seen={"P0008"}) == f"{MONEY} It is waterproof."
    assert streamed(text, seen={"P0008"}) == f"{MONEY} It is waterproof."


# -- F6: the stream and the whole text agree on a late " budget" ----------------------------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("gap", [" ", "  " * 5, " **", " " * 20])
def test_f6_a_late_budget_word_decides_the_same_in_the_stream(gap: str) -> None:
    text = f"Two throws within your $80{gap}budget:"
    asked = "about $80"
    assert streamed(text, asked=asked) == check_text(text, asked=asked)


# -- the scoped re-review: R3, R4, R5, R8 ---------------------------------------------------------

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
SHEET_SEEN = {"P0101-WHT-QUEEN", "P0102-WHT-QUEEN", "P0103-WHT-QUEEN"}


@pytest.mark.req("RAG-09")
def test_r3_a_count_on_a_line_naming_two_products_is_not_vouched_by_the_other() -> None:
    line = "- Emberquay Sateen Queen Sheet Set [P0103-WHT-QUEEN]: 7 in stock, smoother than linen"
    units = live((), P0101_WHT_QUEEN=12, P0102_WHT_QUEEN=7, P0103_WHT_QUEEN=3)
    assert check_text(line, SHEETS, SHEET_SEEN, live=units) == f"- {STOCK}"


@pytest.mark.req("RAG-09")
def test_r3_a_count_on_a_one_product_line_still_needs_its_own_reading() -> None:
    units = live((), P0103_WHT_QUEEN=3)
    good = "- Emberquay Sateen Queen Sheet Set [P0103-WHT-QUEEN]: 3 in stock"
    assert check_text(good, SHEETS, SHEET_SEEN, live=units) == good


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "line",
    [
        "- Squall [P0008-L] " + "very " * 260 + "in stock",
        "- Squall: in stock, " + "and " * 40 + "[P0008-L]",
    ],
)
def test_r4_a_line_read_past_its_bound_is_unvouched(line: str) -> None:
    units = live((), P0008_M=4)
    shown = check_text(line, PRODUCTS, {"P0008-L"}, live=units)
    assert (
        STOCK in shown and streamed(line, sources=PRODUCTS, seen={"P0008-L"}, live=units) == shown
    )


@pytest.mark.req("RAG-08")
def test_r5_a_long_citation_group_after_a_dropped_sentence_keeps_the_next_one_streamed() -> None:
    ids = "P0101-WHT-QUEEN, P0102-WHT-QUEEN, P0103-WHT-QUEEN, POL-RETURNS-US"
    text = f"The Halvardine set costs $5.[{ids}] It is cotton."
    seen = {*SHEET_SEEN, "POL-RETURNS-US"}
    assert check_text(text, seen=seen) == f"{MONEY} It is cotton."
    assert streamed(text, seen=seen) == f"{MONEY} It is cotton."


@pytest.mark.req("NFR-02")
def test_r8_no_withheld_text_or_shopper_message_in_the_checks_repr() -> None:
    check = OutputCheck(set(), [], asked="my secret question")
    check.feed("The Squall costs $5.")
    text = repr(check)
    assert "secret question" not in text and "$5" not in text and "Squall" not in text
