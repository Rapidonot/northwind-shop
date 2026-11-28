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


# -- F2 and F3: moot. Item 8's and item 9's exemptions left the check (the user's decision A,
# 2026-11-28, after the re-review's R1 and R2); test_36_check_followups.py pins the restored rule.
# The products below are F4's and R4's.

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


# -- F6: moot. The budget hold went with item 8's exemption (the user's decision A, 2026-11-28).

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
def test_r8_no_withheld_text_in_the_checks_repr() -> None:
    check = OutputCheck(set(), [])
    check.feed("The Squall costs $5.")
    text = repr(check)
    assert "$5" not in text and "Squall" not in text


# -- F7 / R7: the line read is bounded in raw characters too (the advisor's finding 3) ------------


@pytest.mark.req("RAG-09")
def test_f7_r7_a_line_padded_with_invisible_characters_is_unvouched() -> None:
    """Zero-width characters have no view width, so a view-only bound read the whole line: the
    cited variant's reading vouched a claim 5,000 raw characters on. Read so far back only."""
    line = "- Squall [P0008-M] " + "\u200b" * 5000 + "in stock"
    units = live((), P0008_M=4)
    assert check_text(line, PRODUCTS, {"P0008-M"}, live=units) == f"- {STOCK}"


# -- the scoped re-review of R3 (2026-11-28): its findings 1, 3 and 6 --------------------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "line",
    [
        "- Squall boot: only size 10.5 left.",
        "Size 8.5 available.",
        "- Halvardine set: 1.200 remaining",
    ],
)
def test_r3rr_1_digits_after_a_decimal_point_with_no_currency_are_a_count(line: str) -> None:
    """The approved price-digit rule is for a price's digits only: a currency sign or code must
    stand before the number."""
    assert STOCK in check_text(line, live=live(()))


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "line",
    [
        "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock",
        "- Halvardine Home Percale Queen Sheet Set: CA$89.00, in stock",
        "- Halvardine Home Percale Queen Sheet Set: USD 89.00, in stock",
    ],
)
def test_r3rr_1_a_prices_digits_still_are_no_count(line: str) -> None:
    units = live(("89.00",), P0101_WHT_QUEEN=12)
    units.prices.add((Decimal("89.00"), "CAD"))
    assert check_text(line, SHEETS, SHEET_SEEN, live=units) == line


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "line",
    [
        "- Emberquay sheets, crisper than linen: 7 in stock",
        "- Emberquay Sateen Queen Sheet Set [P0103-WHT-QUEEN]: in stock; Larchpell: 3 in stock",
    ],
)
def test_r3rr_3_a_brand_mention_counts_as_another_product_for_a_count(line: str) -> None:
    units = live((), P0101_WHT_QUEEN=12, P0102_WHT_QUEEN=7, P0103_WHT_QUEEN=3)
    assert STOCK in check_text(line, SHEETS, SHEET_SEEN, live=units)


@pytest.mark.req("RAG-09")
def test_r3rr_6_a_line_padded_with_invisible_characters_after_the_claim_is_unvouched() -> None:
    line = "- Squall [P0008-M] in stock" + "\u200b" * 5000 + " and more"
    units = live((), P0008_M=4)
    assert check_text(line, PRODUCTS, {"P0008-M"}, live=units) == f"- {STOCK}"


# -- the advisor's scoped pass, finding 3: the product-ID end boundary, and R6's search bound --


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("cited", ["P0008x", "P00081"])
def test_id_boundary_a_suffixed_id_is_no_product_on_a_list_line(cited: str) -> None:
    """test-writer finding 5 in the check: "P0008x" or "P00081" is not product P0008, so the line
    names no product and keeps D3 (every checked variant): blocked here, with P0001-M at 0."""
    line = f"- This one: in stock [{cited}]"
    units = live((), P0008_M=4, P0001_M=0)
    assert check_text(line, seen={cited}, live=units) == f"- {STOCK}"


@pytest.mark.req("RAG-08")
def test_r6_the_pending_stop_search_never_starts_more_than_1024_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R6: while a dropped sentence's stop waits for its citations, each search starts at most
    1024 characters back, so a long run of citations costs no more per delta."""
    from northwind_assistant import output_check as oc

    real = oc._PENDING_STOP
    starts: list[int] = []

    class Spy:
        def search(self, text: str, pos: int = 0) -> object:
            starts.append(len(text) - pos)
            return real.search(text, pos)

    monkeypatch.setattr(oc, "_PENDING_STOP", Spy())
    text = "The Squall costs $5." + "[P0008]" * 400 + " It is waterproof."
    check = OutputCheck({"P0008"}, [])
    for char in text:
        check.feed(char)
    check.finish()
    assert starts and max(starts) <= 1024


# -- the scoped security pass on the R3 re-review's fixes (2026-11-28): its findings A-F -----------

ZW = "\u200b"  # a zero-width space, written escaped so the input is visible


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "line",
    [
        "- Halvardine sheets, crisper than linen: 7 in stock",  # A: a multi-word brand's first word
        f"- Ember{ZW}quay sheets, crisper than linen: 7 in stock",  # B: an invisible char
        "- Ember**quay** sheets, crisper than linen: 7 in stock",  # B: markup inside the brand
    ],
)
def test_a_b_a_brand_written_otherwise_still_counts_as_another_product(line: str) -> None:
    units = live((), P0101_WHT_QUEEN=12, P0102_WHT_QUEEN=7, P0103_WHT_QUEEN=3)
    assert STOCK in check_text(line, SHEETS, SHEET_SEEN, live=units)
    assert streamed(line, sources=SHEETS, seen=SHEET_SEEN, live=units) == check_text(
        line, SHEETS, SHEET_SEEN, live=units
    )


CORVANE = [
    Source(
        "P0002", "product", "Corvane Torrent Rain Jacket\n\nBrand: Corvane. Department: Jackets."
    ),
    Source("P0003", "product", "Corvane Breakwater Shell\n\nBrand: Corvane. Department: Jackets."),
]


@pytest.mark.req("RAG-09")
def test_c_a_brand_mentioned_more_often_than_the_lines_products_counts_again() -> None:
    line = "- Corvane Torrent [P0002-M] and the other Corvane shell: 4 in stock"
    units = live((), P0002_M=4, P0003_M=0)
    assert STOCK in check_text(line, CORVANE, {"P0002-M"}, live=units)


@pytest.mark.req("RAG-09")
def test_d_a_claim_padded_inside_its_own_span_is_unvouched() -> None:
    line = "- Squall [P0008-M] 4 in" + ZW * 5000 + " stock"
    units = live((), P0008_M=4)
    assert STOCK in check_text(line, PRODUCTS, {"P0008-M"}, live=units)


@pytest.mark.req("RAG-09")
def test_e_a_newline_between_the_sign_and_the_digits_joins_nothing() -> None:
    text = "$\n89.00, in stock"
    assert streamed(text, live=live(("89.00",))) == check_text(text, live=live(("89.00",)))


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "price",
    ["USD 1,299.00", "CA $89.00", "£1,200.00"],
)
def test_f_a_longer_or_spaced_price_still_is_no_count(price: str) -> None:
    line = f"- Halvardine Home Percale Queen Sheet Set: {price}, in stock"
    units = live(("1299.00", "89.00", "1200.00"), P0101_WHT_QUEEN=12)
    units.prices.update({(Decimal("89.00"), "CAD"), (Decimal("1200.00"), "GBP")})
    assert check_text(line, SHEETS, SHEET_SEEN, live=units) == line
    assert streamed(line, sources=SHEETS, seen=SHEET_SEEN, live=units) == line


@pytest.mark.req("RAG-09")
def test_f_a_count_after_a_price_is_still_checked() -> None:
    line = "- Halvardine Home Percale Queen Sheet Set: $89.00 – 3 left"
    assert STOCK in check_text(line, SHEETS, SHEET_SEEN, live=live(("89.00",), P0101_WHT_QUEEN=12))


# -- the scoped advisor pass at 04fe0a3: its findings 2 and 3 -------------------------------------


@pytest.mark.req("RAG-09")
def test_names_folded_for_the_count_guard_a_split_name_is_another_product() -> None:
    """A product name split by an invisible character still names it for the two-product count
    guard, so "7 in stock" is not read as linen's 7 alone (Percale has 12)."""
    line = f"- Per{ZW}cale and linen sheets: 7 in stock"
    units = live((), P0101_WHT_QUEEN=12, P0102_WHT_QUEEN=7, P0103_WHT_QUEEN=3)
    assert STOCK in check_text(line, SHEETS, SHEET_SEEN, live=units)


@pytest.mark.req("RAG-09")
def test_e_a_newline_between_the_sign_and_the_digits_leaves_them_a_count() -> None:
    """Fix E: "$" then a newline then "89.00" is no price's digits for the count: "00, in stock"
    is checked as a count of 0, which the stock reading (12) does not vouch."""
    text = "Price $\n89.00, in stock"
    shown = check_text(text, live=live(("89.00",), P0101_WHT_QUEEN=12))
    assert STOCK in shown
