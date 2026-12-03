"""Row #36 PR 2, test-writer pass: gaps in the output check (RAG-09, RAG-08).

Hard rule 2: a stock count, a price or a threshold reaches the shopper only if a live tool returned
it. Written from the criteria in decision 0015 ("Row #36 PR 2 note") and the plan, looking for the
input a careless model or an attacker would use, not from the code:

- the stock-count reach rule: 5 words of at most 12 letters, at most 64 characters, one clause, no
  count between, the reverse order, bare "stock", and each bound at its exact edge;
- the size and measurement exemptions (polarity still checked) and what they must not hide;
- the nested-bullet parent rule (counts only);
- "low stock" from the live stock level, and nothing else that sounds like it;
- the free-shipping threshold: only the caller's region's figure, only as an order amount, only in
  a free-shipping paragraph;
- a removed citation marker leaves one space;
- the stream, fed one character at a time and in random pieces, decides as the whole text does.

Cases pinned as FINDING failed on the code when written; see their reasons.
"""

from __future__ import annotations

import random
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
from northwind_common import catalog_tool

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
    """Live counts: P0101 has 12, P0102 has 7, P0103 has 3. Nine is nobody's count."""
    units = {"P0101_WHT_QUEEN": 12, "P0102_WHT_QUEEN": 7, "P0103_WHT_QUEEN": 3}
    units.update(override)
    return live(PRICES, **units)


def blocked(text: str, values: LiveValues) -> bool:
    return hits(text, SHEETS, SEEN, values).get("stock", 0) > 0


def streamed(text: str, values: LiveValues, region: str | None = None, step: int = 1) -> str:
    check = OutputCheck(set(SEEN), list(SHEETS), live=values, region=region)
    for i in range(0, len(text), step):
        check.feed(text[i : i + step])
    check.finish()
    return check.shown


def whole(text: str, values: LiveValues, region: str | None = None) -> str:
    return check_text(text, SHEETS, SEEN, values, region)


def money(text: str, region: str | None) -> int:
    check = OutputCheck(set(), [], live=LiveValues(), region=region)
    check.feed(text)
    check.finish()
    return check.counts.get("money", 0)


# -- the reach rule at its exact edges ------------------------------------------------------------

W12 = "weatherproof"  # 12 letters
assert len(W12) == 12


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "There are 9 very warm navy waterproof jackets left.",  # 5 words between
        "Only 9 weatherproof ones left.",  # a word of exactly 12 letters
        "We have 9 colours: all in stock",  # a colon is no stop
        "Only 9, sadly, left.",  # commas are no stop
        "We have 9 pairs in our stock.",  # bare "stock" with words before it
        "Only nine jackets left.",  # spelled
        "ONLY 9 LEFT",
        "Only **9** left",
        "Only **9 left**",
        "Only 9 *left*",
        "Only ９ left",  # a full-width digit
        "Only 9​ left",  # a zero-width space
        "Only 9 left",
        "Only 9\tleft",
        "9 sets in  stock",
        "9 pieces on hand",
        "We have 9 on-hand.",
        "Only 9 jackets are now left in stock",
        "1,000 left",
        "1000 in stock",
        "Just 9 more available",
        "9 are still available",
    ],
)
def test_reach_inside_the_bounds_is_a_count_that_must_be_live(text: str) -> None:
    assert blocked(text, sheets())
    assert blocked(text, LiveValues())
    assert whole(text, sheets()) != text


@pytest.mark.req("RAG-09")
def test_reach_the_exact_64_character_edge() -> None:
    inside = "9 " + " ".join([W12] * 4 + ["a" * 5]) + " left"
    outside = "9 " + " ".join([W12] * 4 + ["a" * 6]) + " left"
    assert (len(inside), len(outside)) == (L, L + 1)
    assert blocked(inside, sheets())
    assert not blocked(outside, sheets())  # past the user's bound: not read


@pytest.mark.req("RAG-09")
def test_reach_the_13_letter_word_edge() -> None:
    assert blocked("Only 9 weatherproof ones left.", sheets())
    assert not blocked("Only 9 extraordinary ones left.", sheets())


@pytest.mark.req("RAG-09")
def test_reach_the_sixth_word_edge() -> None:
    five = "Only 9 very warm navy waterproof jackets left."
    six = "Only 9 very warm navy waterproof Brindlemoor jackets left."
    assert blocked(five, sheets()) and not blocked(six, sheets())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stop", [".", ";", "!", "?", "\n"])
def test_reach_every_clause_stop_ends_it(stop: str) -> None:
    assert not blocked(f"We stock 9 colours{stop} Every colour is in stock.", sheets())
    assert not blocked(f"Stock levels: 9 colours{stop} All of them left.", sheets())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "In stock: 9",
        "in stock (9)",
        "Stock - 9",
        "Remaining – 9",
        "Available: 9",
        "On hand: 9",
        "Left: 9",
        "Stock: nine",
        "In stock:9",
        "Stock: 9 units",
    ],
)
def test_reverse_order_is_a_count_too(text: str) -> None:
    assert blocked(text, sheets())
    assert blocked(text, LiveValues())


@pytest.mark.req("RAG-09")
def test_reverse_order_stops_at_a_newline_and_passes_a_live_count() -> None:
    assert not blocked("In stock:\n9", sheets())
    assert not blocked("In stock: 7", sheets())
    assert not blocked("Remaining: 12", sheets())
    assert blocked("Remaining: 12", sheets(P0101_WHT_QUEEN=0))


@pytest.mark.req("RAG-09")
def test_reach_a_live_count_passes_in_any_form() -> None:
    for text in ("Only 7 left.", "We have 7 sets in our stock.", "Only seven left.", "In stock: 7"):
        assert not blocked(text, sheets()), text


@pytest.mark.req("RAG-09")
def test_reach_a_stock_word_inside_another_word_is_no_stock_word() -> None:
    assert not blocked("We have 9 leftover samples.", sheets())
    assert not blocked("We have 9 stocked brands.", sheets())


@pytest.mark.req("RAG-09")
def test_reach_a_spelled_count_between_blocks_the_second_not_the_first_as_a_pair() -> None:
    assert blocked("Only 9 of the nine left.", sheets())


# -- the size exemption: what it must not hide -----------------------------------------------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "Size 9 9 left",  # the second 9 does not follow "size"
        "Sizes 8 9 and 10 in stock",  # only the first number follows the word
        "Size M: 9 in stock.",
        "Only 9 left in size 9.",
    ],
)
def test_size_exemption_never_hides_a_real_count(text: str) -> None:
    assert blocked(text, sheets())
    assert blocked(text, LiveValues())


@pytest.mark.req("RAG-09")
def test_size_exemption_checks_the_stock_word_as_polarity_for_left_too() -> None:
    assert not blocked("Only size 9 left.", sheets())
    assert blocked("Only size 9 left.", sheets(P0102_WHT_QUEEN=0))
    assert blocked("Only size 9 left.", LiveValues())


# -- the measurement exemption: what it must not hide ----------------------------------------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "The 140 cm throw is in stock, only 9 left.",
        "The 60 x 102 in runner is in stock. 9 left.",
        "60 x 102 in, 9 left",
        "The 140 cm throw: 9 in stock",
        "5 x 8 ft rug, 9 left",
    ],
)
def test_measurement_exemption_never_hides_a_real_count_beside_it(text: str) -> None:
    assert blocked(text, sheets())


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "The 12 inch planter is out of stock.",
        "The 12 inch planter isn't in stock.",
        "The 60 x 102 in runner is not available.",
    ],
)
def test_measurement_exemption_keeps_the_negative_polarity_check(text: str) -> None:
    assert blocked(text, sheets())  # every checked variant is above zero


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "We have 9 in-stock.",
        "We have 9 in-stock units.",
        "We have 9 in‑stock.",
        "We have 9 in–stock.",
        "Only 9 in - stock",
    ],
)
def test_finding_a_hyphenated_in_stock_is_not_the_unit_in(text: str) -> None:
    assert blocked(text, sheets())


# -- the nested bullet: counts only ----------------------------------------------------------------

PARENT = "- Emberquay Sateen [P0103-WHT-QUEEN]\n"
LARCH = "- Larchpell Linen Queen Sheet Set [P0102-WHT-QUEEN]\n"


@pytest.mark.req("RAG-09")
def test_nested_a_grandchild_whose_parent_names_no_product_is_unvouched() -> None:
    text = PARENT + "  - Colour: white\n    - 3 in stock"
    assert blocked(text, sheets())  # 3 is P0103's, but the child's own parent names no product


@pytest.mark.req("RAG-09")
def test_nested_a_sibling_child_still_takes_the_parent() -> None:
    assert not blocked(PARENT + "  - Colour: white\n  - 3 in stock", sheets())
    assert blocked(PARENT + "  - Colour: white\n  - 7 in stock", sheets())


@pytest.mark.req("RAG-09")
def test_nested_each_child_takes_the_nearest_parent_not_the_first() -> None:
    both = PARENT + "  - 3 in stock\n" + LARCH + "  - 7 in stock"
    assert not blocked(both, sheets())
    swapped = PARENT + "  - 3 in stock\n" + LARCH + "  - 3 in stock"
    assert blocked(swapped, sheets())  # 3 is not P0102's count


@pytest.mark.req("RAG-09")
def test_nested_a_numbered_parent_counts_as_a_parent() -> None:
    parent = "1. Emberquay Sateen [P0103-WHT-QUEEN]\n"
    assert blocked(parent + "   - 7 in stock", sheets())
    assert not blocked(parent + "   - 3 in stock", sheets())


@pytest.mark.req("RAG-09")
def test_nested_a_parent_past_the_walk_back_bound_leaves_the_count_unvouched() -> None:
    filler = "  - Colour: white of the sheet set here ok\n" * 120  # far over 16 L
    assert blocked(PARENT + filler + "  - 3 in stock", sheets())


@pytest.mark.req("RAG-09")
def test_nested_a_child_with_no_parent_at_all_is_unvouched() -> None:
    assert blocked("  - 7 in stock", LiveValues())


@pytest.mark.req("RAG-09")
def test_nested_the_parents_product_never_vouches_a_child_citing_another() -> None:
    child = "  - Larchpell Linen Queen Sheet Set [P0102-WHT-QUEEN]: 3 in stock"
    assert blocked(PARENT + child, sheets())


# -- low stock -------------------------------------------------------------------------------------

LOW_LINE = "- Emberquay Sateen Queen Sheet Set: Low stock [P0103-WHT-QUEEN]"


@pytest.mark.req("RAG-09")
def test_low_stock_edges_follow_the_live_level_constant() -> None:
    edge = catalog_tool.LOW_STOCK_AT
    for units, passes in ((0, False), (1, True), (edge, True), (edge + 1, False)):
        assert (catalog_tool.stock_level(units) == "low_stock") is passes
        assert blocked(LOW_LINE, sheets(P0103_WHT_QUEEN=units)) is (not passes), units


@pytest.mark.req("RAG-09")
def test_low_stock_is_never_a_licence_for_a_count() -> None:
    values = live(PRICES, P0103_WHT_QUEEN=3)
    for text in (
        "- Emberquay Sateen Queen Sheet Set: Low stock, only 2 left [P0103-WHT-QUEEN]",
        "- Emberquay Sateen Queen Sheet Set: Low stock (9 left) [P0103-WHT-QUEEN]",
    ):
        assert blocked(text, values), text
    ok = "- Emberquay Sateen Queen Sheet Set: Low stock, only 3 left [P0103-WHT-QUEEN]"
    assert not blocked(ok, values)


@pytest.mark.req("RAG-09")
def test_low_stock_needs_every_reading_low() -> None:
    assert blocked(
        "Low stock.", live(PRICES, P0103_WHT_QUEEN=3, P0102_WHT_QUEEN=3, P0101_WHT_QUEEN=6)
    )
    assert blocked("Low stock.", live(PRICES, P0103_WHT_QUEEN=3, P0102_WHT_QUEEN=0))
    assert blocked("Low stock.", LiveValues())
    assert not blocked("Low stock.", live(PRICES, P0103_WHT_QUEEN=3, P0102_WHT_QUEEN=1))


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("text", ["It is not low in stock.", "It isn't low stock."])
def test_low_stock_negated_never_passes(text: str) -> None:
    assert blocked(text, live(PRICES, P0103_WHT_QUEEN=3))


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("word", ["hardly", "barely", "scarcely"])
def test_low_stock_the_hedges_with_left_never_pass(word: str) -> None:
    for units in (3, 50):
        assert blocked(f"There are {word} any left.", live(PRICES, P0103_WHT_QUEEN=units))


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "There is hardly any in stock.",
        "Hardly any are available.",
        "Scarcely any remain in stock.",
        "There's barely any stock.",
    ],
)
def test_finding_a_hedge_without_left_is_still_a_scarcity_claim(text: str) -> None:
    assert blocked(text, live(PRICES, P0103_WHT_QUEEN=50))


# -- the free-shipping threshold -------------------------------------------------------------------


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Free shipping on orders over $750."),
        ("US", "Free shipping on orders over $75.50."),
        ("US", "Free shipping on orders over $175."),
        ("US", "Free shipping on orders over $7."),
        ("US", "Free shipping on orders over $75,000."),
        ("US", "Free shipping on orders over $75, or $5 off."),
        ("US", "Free shipping on orders over £75."),  # another region's sign
        ("US", "Free shipping on orders over $75.00 and $75.00 off"),
        ("UK", "Free delivery on orders over £600."),
        ("EU", "Free shipping on orders over €7."),
        ("CA", "Free shipping on orders over CA$990."),
        ("US", "Free shipping.\n\nOrders over $75 are great."),  # another paragraph
        ("US", "Free shipping! The jacket is $75."),  # not an order amount
        ("US", "The jacket is $75."),
        ("EU", "Free shipping on orders over $70."),  # the figure, not the region's currency
    ],
)
def test_threshold_any_other_figure_sign_or_place_is_blocked(region: str, text: str) -> None:
    assert money(text, region) > 0


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Free shipping on orders over $75!"),
        ("US", "free shipping on orders over $75"),
        ("US", "Free shipping on orders over USD 75."),
        ("CA", "Free shipping on orders over CA$99."),
    ],
)
def test_threshold_more_ways_the_region_figure_passes(region: str, text: str) -> None:
    assert money(text, region) == 0
    assert streamed(text, LiveValues(), region) == text


@pytest.mark.req("RAG-09")
def test_finding_a_product_price_beside_the_threshold_is_not_an_order_amount() -> None:
    assert money("Free shipping on orders over $75 and a $75 jacket.", "US") > 0


@pytest.mark.req("RAG-09")
def test_threshold_a_wrong_region_figure_is_blocked_whatever_the_wording() -> None:
    for region in ("CA", "UK", "EU"):
        assert money("Free shipping on orders over $75.", region) > 0
    assert money("Free shipping on orders over $75.", None) > 0


# -- a removed citation marker leaves one space ----------------------------------------------------

MARKERS = [
    "The Larchpell Linen Queen Sheet Set [P0999] in White.",
    "A [P0999] [P0998] B",
    "A [P0999]B",
    "A[P0999] B",
    "A [P0999], B",
    "- [P0999] Name",
    "Two [P0999] markers [P0998] in one [P0997] line.",
    "End of line [P0999]\nNext line.",
]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", MARKERS)
def test_a_removed_marker_never_leaves_two_spaces(text: str) -> None:
    assert "  " not in text
    shown = whole(text, LiveValues())
    assert "  " not in shown
    assert "[P09" not in shown
    assert streamed(text, LiveValues()) == shown


@pytest.mark.req("RAG-08")
def test_a_removed_marker_between_words_leaves_exactly_one_space() -> None:
    assert whole("A [P0999] [P0998] B", LiveValues()) == "A B"
    assert whole("Sheet Set [P0999] in White", LiveValues()) == "Sheet Set in White"
    assert whole("A [P0999], B", LiveValues()) == "A, B"


@pytest.mark.req("RAG-08")
def test_a_valid_marker_is_untouched_and_spaces_around_it_stay() -> None:
    text = "The Larchpell Linen Queen Sheet Set [P0102] in White."
    assert whole(text, LiveValues()) == text


@pytest.mark.req("RAG-08")
def test_a_marker_in_every_split_gets_the_same_result() -> None:
    text = "Sheet Set [P0999] in White [P0102] and more [P0998]."
    expected = whole(text, LiveValues())
    for step in (1, 2, 3, 5, 8):
        assert streamed(text, LiveValues(), step=step) == expected, step


# -- the stream decides as the whole text does -----------------------------------------------------

CORPUS = [
    "We have 9 sets in stock.",
    "Only 9 jackets left in size M.",
    "In stock: 9.",
    "Stock: 9 units.",
    "Remaining: 9.",
    "Only 7 left.",
    "Only 2 in size 12 left.",
    "Size 9 is in stock.",
    "Yes, the Larchpell Shoal Tablecloth in Charcoal, 60 x 102 in, is in stock.",
    "The 140 cm throw is in stock, only 9 left.",
    "We have 9 colours: all in stock",
    "We stock 9 colours; every colour is in stock.",
    "Only 9 weatherproof ones left.",
    "Only 9 extraordinary ones left.",
    "9 weatherproof weatherproof weatherproof weatherproof aaaaa left",
    "9 weatherproof weatherproof weatherproof weatherproof aaaaaa left",
    "We have 9 in-stock.",
    "- Emberquay Sateen [P0103-WHT-QUEEN]\n  - 7 in stock",
    "- Emberquay Sateen [P0103-WHT-QUEEN]\n  - 3 in stock\n"
    "- Larchpell [P0102-WHT-QUEEN]\n  - 3 in stock",
    "- Emberquay Sateen Queen Sheet Set: Low stock [P0103-WHT-QUEEN]",
    "It's low in stock. Stock is running low.",
    "$89.00 and 2 remaining.",
    "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0101-WHT-QUEEN]",
    "Sheet Set [P0999] in White [P0102].",
    "Only **9 left**, hurry. Then only 7 left.",
    "Free shipping on orders over $75. The jacket costs $75.",
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("text", CORPUS)
@pytest.mark.parametrize("units", [{}, {"P0103_WHT_QUEEN": 3, "P0101_WHT_QUEEN": 0}])
def test_stream_every_split_decides_as_the_whole_text(text: str, units: dict[str, int]) -> None:
    values = sheets(**units)
    for region in ("US", None):
        expected = check_text(text, SHEETS, SEEN, values, region)
        for step in (1, 2, 3, 7):
            assert streamed(text, values, region, step) == expected, (step, region, text)


@pytest.mark.req("RAG-09")
def test_stream_random_pieces_decide_as_the_whole_text() -> None:
    rng = random.Random(36)  # noqa: S311 - a seeded test, not a secret
    values = sheets()
    for text in CORPUS:
        expected = check_text(text, SHEETS, SEEN, values, "US")
        for _ in range(6):
            check = OutputCheck(set(SEEN), list(SHEETS), live=values, region="US")
            i = 0
            while i < len(text):
                n = rng.randint(1, 9)
                check.feed(text[i : i + n])
                i += n
            check.finish()
            assert check.shown == expected, text
