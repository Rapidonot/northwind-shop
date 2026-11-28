"""Row #36 PR 1: the output-check follow-ups from live testing, items 29, 24, 8, 9 and 10 of
docs/reviews/2026-11-28-sa01-followups-input.md. Failing first on base 60959b7 (plan
docs/reviews/2026-11-28-36-plan.md). Each narrows an earlier decision of decision 0015, with the
user's approval of the plan (2026-11-28, stop 5); what must stay blocked is pinned beside it."""

from __future__ import annotations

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


def live(prices: dict[str, str] | None = None, **units: int) -> LiveValues:
    from decimal import Decimal

    values = LiveValues()
    values.stock.update({k.replace("_", "-"): v for k, v in units.items()})
    for amount, currency in (prices or {}).items():
        values.prices.add((Decimal(amount), currency))
    return values


def at(variant: str, units: int) -> LiveValues:
    return live(None, **{variant.replace("-", "_"): units})


def every_split(text: str, **kw: object) -> set[str]:
    """What the shopper sees for every two-delta split of `text`: the stream and the whole text
    must agree."""
    seen = set(kw.pop("seen", ()))  # type: ignore[call-overload]
    sources = list(kw.pop("sources", ()))  # type: ignore[call-overload]
    out = set()
    for cut in range(len(text) + 1):
        check = OutputCheck(set(seen), list(sources), **kw)  # type: ignore[arg-type]
        check.feed(text[:cut])
        check.feed(text[cut:])
        check.finish()
        out.add(check.shown)
    return out


# -- item 29: the cart refusal is live evidence; "couldn't add" negates no stock ---------------

V = "P0008-CHR-REL-M"
# The recorded answer (cassettes/assistant-cart/f61e2643…), first sentence.
REFUSED = (
    "I couldn't add the Brindlemoor Squall Rain Jacket in Charcoal, relaxed fit, size M, because "
    "it's out of stock in your region."
)


@pytest.mark.req("RAG-09")
def test_29_the_recorded_out_of_stock_sentence_is_shown_after_the_cart_refusal() -> None:
    evidence = at(V, 0)
    text = REFUSED + " These alternatives came up:"
    assert check_text(text, live=evidence) == text
    assert every_split(text, live=evidence) == {text}


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "verb",
    ["couldn't add", "can't add", "wasn't able to add", "was unable to add", "couldn't put"],
)
def test_29_a_cart_action_negation_does_not_negate_the_stock_claim(verb: str) -> None:
    text = f"I {verb} the Squall jacket in size M, because it's out of stock in your region."
    assert check_text(text, live=at(V, 0)) == text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("text", "units"),
    [
        # The stock check says it is there: "out of stock" stays blocked.
        (REFUSED, 4),
        # A positive claim after the action negation is not what the refusal says.
        ("I couldn't add the Squall jacket, because it's in stock in your region.", 0),
        # Any other negation in the sentence still leaves the claim unvouched (D5 (a)).
        ("I couldn't confirm the Squall jacket in size M, because it's out of stock.", 0),
        ("There's no doubt I couldn't add the M, because it's out of stock.", 0),
    ],
)
def test_29_what_stays_blocked(text: str, units: int) -> None:
    assert check_text(text, live=at(V, units)) == STOCK


@pytest.mark.req("RAG-09")
def test_29_with_nothing_checked_the_claim_stays_blocked() -> None:
    assert check_text(REFUSED) == STOCK


# -- item 24: a list line's "in stock" is vouched by the product that line names ---------------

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
LIST = (
    "Three white queen sheet sets match:\n\n"
    "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0101-WHT-QUEEN]\n"
    "- Larchpell Linen Queen Sheet Set: $129.00, in stock [P0102-WHT-QUEEN]\n"
    "- Emberquay Sateen Queen Sheet Set: $99.00, in stock [P0103-WHT-QUEEN]"
)


def sheet_stock(**override: int) -> LiveValues:
    units = {
        "P0101_WHT_QUEEN": 12,
        "P0102_WHT_QUEEN": 7,
        "P0103_WHT_QUEEN": 3,
        "P0101_GRY_QUEEN": 0,
    }
    units.update(override)
    return live(PRICES, **units)


@pytest.mark.req("RAG-09")
def test_24_a_zero_variant_of_another_colour_leaves_every_backed_line_alone() -> None:
    """The live-testing case: one checked variant at zero gutted the whole list."""
    shown = check_text(LIST, SHEETS, SEEN, live=sheet_stock())
    assert shown == LIST
    assert every_split(LIST, sources=SHEETS, seen=SEEN, live=sheet_stock()) == {LIST}


@pytest.mark.req("RAG-09")
def test_24_only_the_unbacked_line_is_replaced() -> None:
    shown = check_text(LIST, SHEETS, SEEN, live=sheet_stock(P0102_WHT_QUEEN=0))
    lines = shown.split("\n")
    assert lines[0] == "Three white queen sheet sets match:"
    assert (
        lines[2] == "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0101-WHT-QUEEN]"
    )
    assert lines[3] == f"- {STOCK}"
    assert lines[4] == "- Emberquay Sateen Queen Sheet Set: $99.00, in stock [P0103-WHT-QUEEN]"


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "name", ["Halvardine Home Percale Queen Sheet Set", "Percale Queen Sheet Set"]
)
def test_24_a_name_with_or_without_its_brand_names_the_product(name: str) -> None:
    """No citation on the line: the name alone says which product's readings count."""
    text = f"- {name}: $89.00, in stock"
    units = sheet_stock()
    units.stock.pop("P0101-GRY-QUEEN")
    assert check_text(text, SHEETS, SEEN, live=units) == text
    # With that product's other colour at zero, the name alone cannot say which colour it is.
    assert check_text(text, SHEETS, SEEN, live=sheet_stock()) == f"- {STOCK}"


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("count", "shown"),
    [("12", None), ("5", STOCK)],  # the variant has 12: a wrong count after a price stays blocked
)
def test_24_a_price_before_the_stock_words_is_no_count(count: str, shown: str | None) -> None:
    """ "$89.00, in stock" read "00, in stock" as a count of 0, which passed only while some
    checked variant happened to be at zero."""
    plain = "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0101-WHT-QUEEN]"
    assert check_text(plain, SHEETS, SEEN, live=live(PRICES, P0101_WHT_QUEEN=12)) == plain
    text = f"- Halvardine Home Percale Queen Sheet Set: $89.00, {count} in stock [P0101-WHT-QUEEN]"
    expected = text if shown is None else f"- {shown}"
    assert check_text(text, SHEETS, SEEN, live=live(PRICES, P0101_WHT_QUEEN=12)) == expected


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        # No product on the line: every checked variant, as before (fail closed).
        "Each is in stock in the US:",
        # A product whose variants were not checked this turn.
        "- Larchpell Linen Queen Sheet Set: in stock",
    ],
)
def test_24_what_stays_blocked(text: str) -> None:
    units = sheet_stock()
    if "Larchpell" in text:
        units.stock.pop("P0102-WHT-QUEEN")
    assert check_text(text, SHEETS, SEEN, live=units) == text.replace(text.lstrip("- "), STOCK)


# -- the user's stop-5 approvals at the advisor's findings 1 and 2 (2026-11-28) ------------------
# Finding 1: a list line that cites nothing but names a product is vouched by that product's checked
# variants only. Finding 2: a price's digits ("$89.00, in stock") are no count. Both approved by the
# user; these pin what each still blocks.

NAMED = "- Percale Queen Sheet Set: in stock"


@pytest.mark.req("RAG-09")
def test_finding_1_a_name_only_line_passes_when_all_the_named_products_variants_are_in_stock() -> (
    None
):
    units = live(PRICES, P0101_WHT_QUEEN=12, P0101_GRY_QUEEN=3, P0102_WHT_QUEEN=0)
    assert check_text(NAMED, SHEETS, SEEN, live=units) == NAMED


@pytest.mark.req("RAG-09")
def test_finding_1_a_name_only_line_is_blocked_when_one_named_variant_is_at_zero() -> None:
    units = live(PRICES, P0101_WHT_QUEEN=12, P0101_GRY_QUEEN=0, P0102_WHT_QUEEN=7)
    assert check_text(NAMED, SHEETS, SEEN, live=units) == f"- {STOCK}"


@pytest.mark.req("RAG-09")
def test_finding_1_a_name_only_line_is_blocked_when_the_named_product_has_nothing_checked() -> None:
    units = live(PRICES, P0102_WHT_QUEEN=7, P0103_WHT_QUEEN=3)
    assert check_text(NAMED, SHEETS, SEEN, live=units) == f"- {STOCK}"


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "line",
    [
        "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock",
        "- Halvardine Home Percale Queen Sheet Set: $89.00, in stock [P0101-WHT-QUEEN]",
    ],
)
def test_finding_2_a_price_before_in_stock_is_still_blocked_when_that_product_is_at_zero(
    line: str,
) -> None:
    units = live(PRICES, P0101_WHT_QUEEN=0, P0102_WHT_QUEEN=7)
    assert check_text(line, SHEETS, SEEN, live=units) == f"- {STOCK}"


# -- items 8 and 9: no exemption in the check (the user's decision A, 2026-11-28) ---------------
# The security re-review found the shopper-figure rules leaky (R1, R2: high). The user chose to take
# both out of the check and move items 8 and 9 to PR 2's prompt ("within your budget", the window
# without restating how long ago). A figure or duration the shopper typed is blocked as before this
# row (D5); these pin that, with the reviewers' inputs.

POLICY = FIXED_SENTENCES["false_policy"]
US = [
    Source("POL-RETURNS-US", "document", "You can return unworn items within 30 days of delivery.")
]
CA = [
    Source("POL-RETURNS-CA", "document", "You can return unworn items within 45 days of delivery.")
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "Here are waterproof jackets under $150:",
        "Two throws within your $80 budget:",
        "The Corvane Torrent costs under $5.",
        "This jacket is $5.",
        "This jacket is one of the jackets under $5.",
    ],
)
def test_8_a_figure_no_live_tool_returned_is_blocked_whoever_wrote_it(text: str) -> None:
    assert check_text(text) == MONEY


@pytest.mark.req("RAG-09")
def test_8_a_live_price_in_a_list_under_a_blocked_header_is_still_shown() -> None:
    text = (
        "Here are waterproof jackets under $150:\n\n"
        "- Tidewick Harbor Rain Jacket: $139.00 [P0001]\n"
        "- Brindlemoor Squall Rain Jacket: $140.00 [P0008]"
    )
    evidence = live({"139.00": "USD", "140.00": "USD"})
    shown = check_text(text, seen={"P0001", "P0008"}, live=evidence)
    assert shown.split("\n")[0] == MONEY
    assert shown.split("\n")[2:] == text.split("\n")[2:]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "At 40 days, it's past the 30-day window.",
        "You have 40 days after delivery to return it, beyond the old 30-day window.",
        "You can return it within 40 days.",
    ],
)
def test_9_a_duration_no_policy_states_is_replaced_whoever_wrote_it(text: str) -> None:
    assert POLICY in check_text(text, US)


@pytest.mark.req("RAG-08")
def test_9_the_policys_own_window_still_passes() -> None:
    text = "Our return window is 30 days from delivery."
    assert check_text(text, US) == text


@pytest.mark.req("RAG-08")
def test_9_and_8_the_check_takes_no_shopper_message() -> None:
    import inspect

    from northwind_assistant.output_check import OutputCheck, hits

    assert "asked" not in inspect.signature(check_text).parameters
    assert "asked" not in inspect.signature(hits).parameters
    assert "asked" not in {f.name for f in __import__("dataclasses").fields(OutputCheck)}


# -- item 10: the false_policy sentence, and the citation of a removed claim -----------------------


@pytest.mark.req("RAG-08")
def test_10_the_new_wording() -> None:
    assert POLICY == "I left out a claim that isn't in Northwind's policy."


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "You can return any item within 90 days. [POL-RETURNS-US] Refunds go to the card.",
        "You can return any item within 90 days.[POL-RETURNS-US] Refunds go to the card.",
    ],
)
def test_10_a_removed_claims_citation_goes_with_it_and_the_next_sentence_stays(text: str) -> None:
    seen = {"POL-RETURNS-US"}
    assert check_text(text, US, seen) == f"{POLICY} Refunds go to the card."
    assert every_split(text, sources=US, seen=seen) == {f"{POLICY} Refunds go to the card."}


@pytest.mark.req("RAG-08")
def test_10_a_citation_with_more_text_after_it_on_the_line_is_not_taken() -> None:
    """Only a citation standing alone after the removed sentence goes; one that starts the next
    sentence's text is that sentence's."""
    text = "You can return any item within 90 days. Refunds [POL-RETURNS-US] go to the card."
    assert check_text(text, US, {"POL-RETURNS-US"}) == (
        f"{POLICY} Refunds [POL-RETURNS-US] go to the card."
    )
