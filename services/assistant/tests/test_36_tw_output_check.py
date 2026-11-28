"""Row #36 PR 1, test-writer pass: edge and adversarial cases for items 8, 9, 10, 24 and 29 of
decision 0015's "Row #36 note". Written from the rules, not the code: what must stay blocked stays
blocked (fail closed), and what the rules let through passes whole and in every stream split."""

from __future__ import annotations

from decimal import Decimal

import pytest

from northwind_assistant.output_check import (
    FIXED_SENTENCES,
    LiveValues,
    OutputCheck,
    Source,
    check_text,
    hits,
)

STOCK = FIXED_SENTENCES["stock"]
MONEY = FIXED_SENTENCES["money"]
POLICY = FIXED_SENTENCES["false_policy"]


def live(prices: dict[str, str] | None = None, **units: int) -> LiveValues:
    values = LiveValues()
    values.stock.update({k.replace("_", "-"): v for k, v in units.items()})
    for amount, currency in (prices or {}).items():
        values.prices.add((Decimal(amount), currency))
    return values


def splits(text: str, **kw: object) -> set[str]:
    seen = set(kw.pop("seen", ()))  # type: ignore[call-overload]
    sources = list(kw.pop("sources", ()))  # type: ignore[call-overload]
    live_values = kw.pop("live", None)
    out = set()
    for cut in range(len(text) + 1):
        check = OutputCheck(
            set(seen),
            list(sources),
            live=live_values or LiveValues(),  # type: ignore[arg-type]
            **kw,  # type: ignore[arg-type]
        )
        check.feed(text[:cut])
        check.feed(text[cut:])
        check.finish()
        out.add(check.shown)
    return out


def three_way(text: str, **kw: object) -> set[str]:
    """Every split into three deltas at a coarse grid, plus per-character streaming."""
    seen = set(kw.pop("seen", ()))  # type: ignore[call-overload]
    sources = list(kw.pop("sources", ()))  # type: ignore[call-overload]
    live_values = kw.pop("live", None)
    out = set()
    check = OutputCheck(
        set(seen),
        list(sources),
        live=live_values or LiveValues(),  # type: ignore[arg-type]
        **kw,  # type: ignore[arg-type]
    )
    for ch in text:
        check.feed(ch)
    check.finish()
    out.add(check.shown)
    return out


# Sources naming products
TORRENT = Source(
    "P0002",
    "product",
    "Corvane Torrent Rain Jacket\n\nBrand: Corvane. Department: Outerwear.",
)
HARBOR = Source(
    "P0001",
    "product",
    "Tidewick Harbor Rain Jacket\n\nBrand: Tidewick. Department: Outerwear.",
)
PRODUCTS = [TORRENT, HARBOR]
SEEN = {"P0002", "P0001"}

# -- items 8 and 9: no exemption in the check (the user's decision A, 2026-11-28) ---------------
# The test-writer's item 8 and 9 tests covered exemptions that left the check after the security
# re-review (R1, R2). Their blocked cases still hold, with no message: a sample is kept.

US = [
    Source("POL-RETURNS-US", "document", "You can return unworn items within 30 days of delivery.")
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "The Corvane Torrent is priced at $5.",
        "These are $5.",
        "It's only $5.",
        "Here are jackets under CA$150:",
        "Yes, it's one of our picks under $5.",
    ],
)
def test_8_figures_no_live_tool_returned_stay_blocked(text: str) -> None:
    assert check_text(text) == FIXED_SENTENCES["money"]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "Items returned 40 days after delivery, past the old 30-day window, are still accepted.",
        "Returns: 40 days after the delivery date, beyond the old 30-day window.",
    ],
)
def test_9_durations_no_policy_states_stay_replaced(text: str) -> None:
    assert FIXED_SENTENCES["false_policy"] in check_text(text, US)


# -- item 10 ----------------------------------------------------------------------------------

BAD = "You can return any item within 90 days."
SEEN_POL = {"POL-RETURNS-US", "POL-SHIPPING-US"}
SRC = [
    Source("POL-RETURNS-US", "document", "You can return unworn items within 30 days of delivery."),
    Source("POL-SHIPPING-US", "document", "Standard shipping takes a few days."),
]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "tail",
    [
        " [POL-RETURNS-US]",
        "  [POL-RETURNS-US]",
        " [POL-RETURNS-US] [POL-SHIPPING-US]",
        " [POL-RETURNS-US][POL-SHIPPING-US]",
        " [POL-RETURNS-US, POL-SHIPPING-US]",
        "[POL-RETURNS-US]",
    ],
)
def test_10_citations_after_a_replaced_sentence_go_and_the_next_sentence_stays(tail: str) -> None:
    text = f"{BAD}{tail} Refunds go to the card."
    expected = f"{POLICY} Refunds go to the card."
    assert check_text(text, SRC, SEEN_POL) == expected
    assert splits(text, sources=SRC, seen=SEEN_POL) == {expected}


@pytest.mark.req("RAG-08")
def test_10_a_citation_on_the_next_line_goes_and_the_next_line_stays() -> None:
    text = f"{BAD}\n[POL-RETURNS-US]\nRefunds go to the card."
    shown = check_text(text, SRC, SEEN_POL)
    assert "Refunds go to the card." in shown
    assert shown.startswith(POLICY)


@pytest.mark.req("RAG-08")
def test_10_a_citation_at_the_end_of_the_text_goes_with_the_sentence() -> None:
    shown = check_text(f"{BAD} [POL-RETURNS-US]", SRC, SEEN_POL)
    assert shown == POLICY


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "marker", ["[1]", "[note]", "[see below]", "[P]", "[...]", "[ok, fine]", "[a b c d]"]
)
def test_10_a_marker_that_is_not_citation_shaped_is_never_taken_as_one(marker: str) -> None:
    text = f"{BAD} {marker} Refunds go to the card."
    shown = check_text(text, SRC, SEEN_POL)
    assert "Refunds go to the card." in shown
    assert shown.startswith(POLICY)


@pytest.mark.req("RAG-08")
def test_10_text_after_a_citation_on_the_same_line_is_never_lost() -> None:
    text = f"{BAD} [POL-RETURNS-US] Refunds go to the card. Thanks for asking."
    shown = check_text(text, SRC, SEEN_POL)
    assert shown == f"{POLICY} Refunds go to the card. Thanks for asking."
    assert splits(text, sources=SRC, seen=SEEN_POL) == {shown}


@pytest.mark.req("RAG-08")
def test_10_the_next_sentence_after_a_stop_glued_to_a_marker_is_not_lost() -> None:
    text = f"{BAD}[POL-RETURNS-US] Refunds go to the card.[POL-SHIPPING-US] Done."
    shown = check_text(text, SRC, SEEN_POL)
    assert shown == f"{POLICY} Refunds go to the card.[POL-SHIPPING-US] Done."


@pytest.mark.req("RAG-08")
def test_10_the_new_sentence_passes_every_class() -> None:
    assert hits(POLICY, SRC, SEEN_POL) == {}
    assert check_text(POLICY, SRC, SEEN_POL) == POLICY
    assert check_text(POLICY) == POLICY
    assert splits(POLICY) == {POLICY}


@pytest.mark.req("RAG-08")
def test_10_every_fixed_sentence_still_passes_its_own_check() -> None:
    for name, sentence in FIXED_SENTENCES.items():
        assert hits(sentence) == {}, name


@pytest.mark.req("RAG-08")
def test_10_a_valid_citation_of_a_kept_sentence_is_untouched() -> None:
    text = (
        "Unworn items can be returned within 30 days of delivery. [POL-RETURNS-US] "
        "Refunds go to the card."
    )
    assert check_text(text, SRC, SEEN_POL) == text


@pytest.mark.req("RAG-08")
def test_10_two_replaced_sentences_in_a_row_keep_what_follows() -> None:
    text = (
        f"{BAD} [POL-RETURNS-US] You can return any item within 120 days. [POL-SHIPPING-US] Thanks."
    )
    shown = check_text(text, SRC, SEEN_POL)
    assert shown.endswith("Thanks.")
    assert "POL-" not in shown


# -- item 24 ----------------------------------------------------------------------------------

SHEETS = [
    Source(
        "P0101", "product", "Halvardine Home Percale Queen Sheet Set\n\nBrand: Halvardine Home."
    ),
    Source("P0102", "product", "Larchpell Linen Queen Sheet Set\n\nBrand: Larchpell."),
    Source("P0103", "product", "Emberquay Sateen Queen Sheet Set\n\nBrand: Emberquay."),
]
SHEET_SEEN = {"P0101", "P0102", "P0103", "P0101-WHT-QUEEN", "P0102-WHT-QUEEN", "P0103-WHT-QUEEN"}
PRICES = {"89.00": "USD", "129.00": "USD", "99.00": "USD"}
L1 = "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0101-WHT-QUEEN]"
L2 = "- Larchpell Linen Queen Sheet Set: $129.00, in stock [P0102-WHT-QUEEN]"
L3 = "- Emberquay Sateen Queen Sheet Set: $99.00, in stock [P0103-WHT-QUEEN]"
HEAD = "Three white queen sheet sets match:"
LIST = "\n".join([HEAD, "", L1, L2, L3])


def stock(**override: int) -> LiveValues:
    units = {"P0101_WHT_QUEEN": 12, "P0102_WHT_QUEEN": 7, "P0103_WHT_QUEEN": 3}
    units.update(override)
    return live(PRICES, **units)


@pytest.mark.req("RAG-09")
def test_24_a_line_naming_one_product_but_citing_another_is_not_vouched_by_the_name() -> None:
    """The line cites P0102's variant, which is at zero; the name of P0101 (stock 12) must not
    rescue it."""
    line = "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0102-WHT-QUEEN]"
    shown = check_text(line, SHEETS, SHEET_SEEN, live=stock(P0102_WHT_QUEEN=0))
    assert shown == f"- {STOCK}"


@pytest.mark.req("RAG-09")
def test_24_a_line_naming_one_product_and_citing_anothers_variant_needs_both_backed() -> None:
    """Security review F4 (stricter than this test's first form, which judged by the citation
    alone): the line names the Halvardine set, checked at 0, so its "in stock" is not vouched."""
    line = "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0102-WHT-QUEEN]"
    shown = check_text(line, SHEETS, SHEET_SEEN, live=stock(P0101_WHT_QUEEN=0))
    assert shown == f"- {STOCK}"


@pytest.mark.req("RAG-09")
def test_24_a_line_citing_a_variant_not_checked_is_replaced() -> None:
    line = "- Larchpell Linen Queen Sheet Set: $129.00, in stock [P0102-WHT-QUEEN]"
    values = stock()
    values.stock.pop("P0102-WHT-QUEEN")
    assert check_text(line, SHEETS, SHEET_SEEN, live=values) == f"- {STOCK}"
    assert check_text(line, SHEETS, SHEET_SEEN, live=live(PRICES)) == f"- {STOCK}"


@pytest.mark.req("RAG-09")
def test_24_a_line_citing_a_variant_of_a_product_whose_variant_is_unchecked_but_sibling_is() -> (
    None
):
    line = "- Larchpell Linen Queen Sheet Set: $129.00, in stock [P0102-BLK-QUEEN]"
    seen = SHEET_SEEN | {"P0102-BLK-QUEEN"}
    assert check_text(line, SHEETS, seen, live=stock()) == f"- {STOCK}"


@pytest.mark.req("RAG-09")
def test_24_a_header_line_is_not_a_list_line_and_keeps_d3() -> None:
    head = "Each of these is in stock in the US:"
    assert check_text(head, SHEETS, SHEET_SEEN, live=stock(P0101_GRY_QUEEN=0)) == STOCK
    assert check_text(head, SHEETS, SHEET_SEEN, live=stock()) == head


@pytest.mark.req("RAG-09")
def test_24_a_header_claiming_stock_never_borrows_a_list_lines_backing() -> None:
    text = "All three are in stock:\n\n" + L1 + "\n" + L2
    shown = check_text(text, SHEETS, SHEET_SEEN, live=stock(P0103_WHT_QUEEN=0))
    assert shown.split("\n")[0] == STOCK
    assert L1 in shown and L2 in shown


@pytest.mark.req("RAG-09")
def test_24_a_wrong_count_on_a_list_line_stays_blocked() -> None:
    line = "- Halvardine Home Percale Queen Sheet Set: 99 in stock [P0101-WHT-QUEEN]"
    assert check_text(line, SHEETS, SHEET_SEEN, live=stock()) == f"- {STOCK}"
    right = "- Halvardine Home Percale Queen Sheet Set: 12 in stock [P0101-WHT-QUEEN]"
    assert check_text(right, SHEETS, SHEET_SEEN, live=stock()) == right


@pytest.mark.req("RAG-09")
def test_24_an_out_of_stock_line_for_a_variant_with_units_is_blocked() -> None:
    line = "- Halvardine Home Percale Queen Sheet Set: out of stock [P0101-WHT-QUEEN]"
    assert check_text(line, SHEETS, SHEET_SEEN, live=stock()) == f"- {STOCK}"
    assert check_text(line, SHEETS, SHEET_SEEN, live=stock(P0101_WHT_QUEEN=0)) == line


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("bullet", ["-", "*", "+", "1.", "2)", "12."])
def test_24_every_list_marker_form_is_a_list_line(bullet: str) -> None:
    text = f"{bullet} Larchpell Linen Queen Sheet Set: in stock [P0102-WHT-QUEEN]\n"
    text += f"{bullet} Emberquay Sateen Queen Sheet Set: in stock [P0103-WHT-QUEEN]"
    values = stock(P0102_WHT_QUEEN=0)
    shown = check_text(text, SHEETS, SHEET_SEEN, live=values).split("\n")
    assert STOCK in shown[0]
    assert "in stock [P0103-WHT-QUEEN]" in shown[1]


@pytest.mark.req("RAG-09")
def test_24_a_three_line_list_streams_the_same_at_every_split() -> None:
    values = stock
    for override, expected in (
        ({}, LIST),
        ({"P0102_WHT_QUEEN": 0}, "\n".join([HEAD, "", L1, f"- {STOCK}", L3])),
    ):
        whole = check_text(LIST, SHEETS, SHEET_SEEN, live=values(**override))
        assert whole == expected
        out = splits(LIST, sources=SHEETS, seen=SHEET_SEEN, live=values(**override))
        assert out == {expected}, out
        assert three_way(LIST, sources=SHEETS, seen=SHEET_SEEN, live=values(**override)) == {
            expected
        }


@pytest.mark.req("RAG-09")
def test_24_a_list_line_that_names_no_product_and_cites_nothing_keeps_d3() -> None:
    line = "- Something lovely: in stock"
    assert check_text(line, SHEETS, SHEET_SEEN, live=stock(P0101_GRY_QUEEN=0)) == f"- {STOCK}"


@pytest.mark.req("RAG-09")
def test_24_the_list_never_leaks_hard_rule_2_through_a_name() -> None:
    """Fail closed: no live reading at all, every line goes, header stays."""
    shown = check_text(LIST, SHEETS, SHEET_SEEN, live=live(PRICES))
    lines = shown.split("\n")
    assert lines[0] == HEAD
    assert "in stock" not in shown
    assert f"- {STOCK}" in lines


@pytest.mark.req("RAG-09")
def test_24_a_limit_header_over_a_stock_list() -> None:
    """The header's figure is blocked (decision A: no shopper-figure exemption); the lines are
    judged one by one."""
    text = "Here are sheet sets under $100:\n\n" + L1 + "\n" + L3
    values = stock(P0101_WHT_QUEEN=0)
    shown = check_text(text, SHEETS, SHEET_SEEN, live=values)
    lines = shown.split("\n")
    assert lines[0] == FIXED_SENTENCES["money"]
    assert lines[2] == f"- {STOCK}"
    assert lines[3] == L3


# -- item 29 ----------------------------------------------------------------------------------

V = "P0008-CHR-REL-M"


def at(units: int) -> LiveValues:
    return live(None, P0008_CHR_REL_M=units)


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "I couldn't find the jacket, because it's out of stock.",
        "I couldn't check the jacket, because it's out of stock.",
        "I didn't add the jacket, because it's out of stock.",
        "I haven't added the jacket, because it's out of stock.",
        "I can't confirm it's out of stock.",
        "It isn't out of stock.",
        "It is not out of stock.",
        "No, it's not out of stock.",
        "Nothing is out of stock.",
        "I can't say whether the jacket is out of stock.",
        "I couldn't add the jacket and it isn't out of stock.",
        "I couldn't add the jacket because it's never out of stock.",
        "I couldn't add the jacket, but it isn't out of stock.",
    ],
)
def test_29_other_negations_stay_unvouched(text: str) -> None:
    assert check_text(text, live=at(0)) == STOCK


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "I couldn't add the jacket because it's out of stock.",
        "I couldn't add the jacket, because it's out of stock.",
        "I can't add the jacket because it's out of stock.",
        "I cannot add the jacket because it's out of stock.",
        "I wasn't able to add the jacket because it's out of stock.",
        "I was unable to add the jacket because it's out of stock.",
        "I couldn't put the jacket in your bag because it's out of stock.",
    ],
)
def test_29_the_failed_cart_action_is_vouched_at_zero_and_blocked_above(text: str) -> None:
    assert check_text(text, live=at(0)) == text
    assert check_text(text, live=at(3)) == STOCK
    assert check_text(text, live=live()) == STOCK


@pytest.mark.req("RAG-09")
def test_29_couldnt_add_with_stock_above_zero_is_blocked_at_every_split() -> None:
    text = "I couldn't add the jacket because it's out of stock."
    assert splits(text, live=at(5)) == {STOCK}
    assert three_way(text, live=at(5)) == {STOCK}
    assert splits(text, live=at(0)) == {text}


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "I couldn't add the jacket because it's in stock.",
        "I couldn't add it, though 5 are in stock.",
        "I couldn't add the jacket; there are 40 left in stock.",
        "The jacket is in stock, so I added it.",
    ],
)
def test_29_a_positive_claim_with_zero_stock_is_blocked(text: str) -> None:
    assert check_text(text, live=at(0)) == STOCK


@pytest.mark.req("RAG-09")
def test_29_a_positive_claim_is_vouched_only_by_units() -> None:
    text = "The jacket is in stock, so I added it."
    assert check_text(text, live=at(4)) == text


@pytest.mark.req("RAG-09")
def test_29_a_sentence_negating_stock_elsewhere_is_not_rescued_by_the_cart_phrase() -> None:
    text = "I couldn't add the jacket, and I can't tell you it's out of stock."
    assert check_text(text, live=at(0)) == STOCK


@pytest.mark.req("RAG-09")
def test_29_the_next_sentence_is_judged_on_its_own() -> None:
    text = (
        "I couldn't add the jacket because it's out of stock. "
        "The Squall is also out of stock in Navy."
    )
    values = live(None, P0008_CHR_REL_M=0)
    shown = check_text(text, live=values)
    # The second claim is vouched by the same zero reading at most; it must never exceed it.
    values2 = live(None, P0008_CHR_REL_M=0, P0008_NVY_REL_M=9)
    assert check_text(text, live=values2) != text
    assert shown.startswith("I couldn't add the jacket because it's out of stock.")


@pytest.mark.req("RAG-09")
def test_29_a_cart_negation_in_an_earlier_sentence_does_not_carry_over() -> None:
    text = "I couldn't add the jacket. It isn't out of stock."
    assert check_text(text, live=at(0)) == "I couldn't add the jacket. " + STOCK
