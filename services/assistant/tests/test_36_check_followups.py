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


# -- item 8: a shopper's figure echoed as a search limit or budget, never as a product's price -----

JACKETS = "Show me waterproof jackets under $150"


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("asked", "text"),
    [
        (JACKETS, "Here are waterproof jackets under $150:"),
        (JACKETS, "I found two waterproof jackets under $150:"),
        ("A cosy gift for my mum, about $80", "Two throws within your $80 budget:"),
        ("A cosy gift for my mum, about $80", "Here are a few cosy picks around $80:"),
    ],
)
def test_8_a_limit_or_budget_the_shopper_typed_is_no_price_claim(asked: str, text: str) -> None:
    assert check_text(text, asked=asked) == text
    assert every_split(text, asked=asked) == {text}


@pytest.mark.req("RAG-09")
def test_8_the_live_testing_answer_keeps_its_header_and_its_live_prices() -> None:
    text = (
        "Here are waterproof jackets under $150:\n\n"
        "- Tidewick Harbor Rain Jacket: $139.00 [P0001]\n"
        "- Brindlemoor Squall Rain Jacket: $140.00 [P0008]"
    )
    evidence = live({"139.00": "USD", "140.00": "USD"})
    shown = check_text(text, seen={"P0001", "P0008"}, live=evidence, asked=JACKETS)
    assert shown == text


FIVE = "Is there anything for $5?"


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        # The user's adversarial cases (2026-11-28): the figure attached to a product's price.
        "The Corvane Torrent costs under $5.",
        "This jacket is $5.",
        "The Corvane Torrent is within $5.",
        "This jacket is around $5.",
        "The Corvane Torrent fits your $5 budget.",
        "This jacket is within your $5 budget.",
        "The Corvane Torrent comes in under $5.",
        "It's under $5.",
    ],
)
def test_8_a_shoppers_figure_attached_to_a_product_stays_blocked(text: str) -> None:
    assert check_text(text, asked=FIVE) == MONEY


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("asked", "text"),
    [
        (JACKETS, "Here are waterproof jackets under $200:"),  # not the shopper's figure
        (
            "Jackets under £150, please",
            "Here are waterproof jackets under $150:",
        ),  # not its currency
        (JACKETS, "Waterproof jackets cost $150:"),  # no limit phrase
        ("", "Here are waterproof jackets under $150:"),  # no message: the old pin (D5)
    ],
)
def test_8_what_else_stays_blocked(asked: str, text: str) -> None:
    assert check_text(text, asked=asked) == MONEY


@pytest.mark.req("RAG-09")
def test_8_without_a_message_nothing_changes() -> None:
    assert check_text("Jackets under $100 are listed.") == MONEY


# -- item 9: the shopper's own duration, restated against the policy window ----------------------

POLICY = FIXED_SENTENCES["false_policy"]
US = [
    Source("POL-RETURNS-US", "document", "You can return unworn items within 30 days of delivery.")
]
CA = [
    Source("POL-RETURNS-CA", "document", "You can return unworn items within 45 days of delivery.")
]
FORTY = "Can I return something I bought 40 days ago?"


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "Our return window is 30 days from delivery, so an item bought 40 days ago is outside it.",
        "At 40 days, it's past the 30-day window.",
        "Returns are accepted within 30 days of delivery, and 40 days ago is past that.",
        "You can return unworn items within 30 days of delivery. Since you bought it 40 days ago, "
        "it's outside the window.",
    ],
)
def test_9_a_correct_restatement_of_the_window_passes(text: str) -> None:
    assert check_text(text, US, asked=FORTY) == text
    assert every_split(text, sources=US, asked=FORTY) == {text}


@pytest.mark.req("RAG-08")
def test_9_ic042_two_weeks_is_within_the_45_day_window() -> None:
    """The recorded assistant-intents answer (cassette 670dc82c, IC-042 in PROGRESS)."""
    text = (
        "In Canada, you can return unworn, unwashed items within 45 days of delivery. Two weeks "
        "after delivery is within that window, as long as the sweater is unworn and unwashed."
    )
    asked = "I picked up a sweater two weeks ago and I'm not sure about it."
    assert check_text(text, CA, asked=asked) == text


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    ("asked", "text"),
    [
        (FORTY, "You can return it within 40 days."),  # the shopper's figure as the policy
        (FORTY, "At 40 days, it's still within the 30-day window."),  # the wrong verdict
        (FORTY, "40 days is within the return window."),  # no policy window stated
        (FORTY, "At 40 days, it isn't past the 30-day window."),  # a negated verdict
        ("Can I return it?", "At 45 days, it's past the 30-day window."),  # not the shopper's
    ],
)
def test_9_what_stays_blocked(asked: str, text: str) -> None:
    assert POLICY in check_text(text, US, asked=asked)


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
