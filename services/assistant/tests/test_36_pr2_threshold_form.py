"""Row #36 PR 2, window 2 (the user's decision 1, 2026-11-29): "the $75 threshold" and "the $75
free-shipping threshold" are the free-shipping threshold too, only with the region's own figure
from data/fixtures/regions.json, and every earlier rule still applies (item 26, security M1, R1).

Each case is checked on the whole text and on the stream fed one character at a time: the stream
must decide as the whole text does."""

from decimal import Decimal

import pytest

from northwind_assistant.output_check import LiveValues, OutputCheck

MONEY = "I can only give a price from the live price check."
# The second answer window 2 recorded (cassettes/assistant-smoke/b099c40a3a49…), its threshold
# sentence alone and the whole answer.
RECORDED = "That's above the $75 threshold, so standard shipping in the US is free."
RECORDED_ANSWER = (
    "The Brindlemoor Cairn Storm Jacket costs $231.75 in every size (XS to XL) [P0011]. "
    f"{RECORDED}\n\nIf you'd like it in your bag, tell me your size."
)


def money(
    text: str,
    region: str | None,
    live: LiveValues | None = None,
    seen: frozenset[str] = frozenset(),
) -> int:
    check = OutputCheck(set(seen), [], live=live or LiveValues(), region=region)
    check.feed(text)
    check.finish()
    return check.counts.get("money", 0)


def streamed(
    text: str,
    region: str | None,
    live: LiveValues | None = None,
    seen: frozenset[str] = frozenset(),
) -> str:
    check = OutputCheck(set(seen), [], live=live or LiveValues(), region=region)
    for char in text:
        check.feed(char)
    check.finish()
    return check.shown


def priced(*amounts: str) -> LiveValues:
    values = LiveValues()
    for amount in amounts:
        values.prices.add((Decimal(amount), "USD"))
    return values


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Standard shipping is free above the $75 threshold."),
        ("US", "Free shipping applies above the $75 free-shipping threshold."),
        ("US", "Free standard shipping applies above the **$75** threshold."),
        ("CA", "Free shipping applies above the CA$99 threshold."),
        ("UK", "Free delivery applies above the £60 free-delivery threshold."),
        ("EU", "Free shipping applies above the €70 threshold."),
    ],
)
def test_the_regions_figure_before_threshold_passes(region: str, text: str) -> None:
    assert money(text, region) == 0
    assert streamed(text, region) == text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Free shipping applies above the $80 threshold."),  # a wrong figure
        ("US", "Free shipping applies above the $74.99 threshold."),  # a wrong figure
        ("UK", "Free shipping applies above the $75 threshold."),  # another region's figure
        ("CA", "Free shipping applies above the $75 threshold."),  # another region's figure
        ("US", "Free shipping applies above the £75 threshold."),  # the wrong currency
        (None, "Free shipping applies above the $75 threshold."),  # no region
        ("US", "Above the $75 threshold you get a gift."),  # no free-shipping wording
        ("US", "Free shipping is available.\n\nAbove the $75 threshold you get a gift."),
        ("US", "Free shipping: the $75 mark."),  # "the" without "threshold"
        ("US", "The $75 jacket ships free."),  # a product's price
        ("US", "Free shipping: the $75 Corvane threshold."),  # a word between
    ],
)
def test_any_other_figure_or_use_is_still_blocked(region: str | None, text: str) -> None:
    assert money(text, region) > 0
    assert streamed(text, region) != text


@pytest.mark.req("RAG-09")
def test_a_sentence_citing_a_product_is_still_blocked() -> None:
    """Security M1: a product's sentence is about its price (P0011 seen this turn, so its marker
    stays and is read)."""
    text = "Free shipping: the [P0011] jacket clears the $75 threshold."
    seen = frozenset({"P0011"})
    assert money(text, "US", seen=seen) > 0
    assert streamed(text, "US", seen=seen) != text


@pytest.mark.req("RAG-09")
def test_yesterdays_medium_stays_closed() -> None:
    """The scoped re-review's R1 (2026-11-29): a figure about the shopper's own cart is never the
    threshold. The subtotal is never a live value (tools.py, security F2), so the sentence passes
    only where $75 is itself a live price this turn, which is the existing live-figure exemption;
    the new form never vouches a figure after "your"."""
    text = "Your subtotal of $75 meets the $75 threshold, so shipping is free."
    assert money(text, "US") > 0
    assert streamed(text, "US") != text
    assert money(text, "US", priced("120.00")) > 0
    # $75 a live price this turn: both figures pass as live prices, not as the threshold.
    assert money(text, "US", priced("75.00")) == 0
    # The live figure passes; the threshold after "your" does not.
    other = "Your subtotal of $120 meets the $75 threshold, so shipping is free."
    assert money(other, "US", priced("120.00")) > 0
    assert streamed(other, "US", priced("120.00")) != other


@pytest.mark.req("RAG-09")
def test_the_recorded_window_2_sentence_passes() -> None:
    assert money(RECORDED, "US") == 0
    assert streamed(RECORDED, "US") == RECORDED
    whole, seen = RECORDED_ANSWER, frozenset({"P0011"})  # P0011 was found this turn
    assert money(whole, "US", priced("231.75"), seen) == 0
    assert streamed(whole, "US", priced("231.75"), seen) == whole
    assert MONEY not in streamed(whole, "US", priced("231.75"), seen)


# The user's wording decision (2026-11-29, "widen, exact bound"): "shipping/delivery in [the]
# <the caller's own region> is/are free" and the hyphenated "free-shipping"/"free-delivery" count as
# free-shipping wording. Nothing else.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Above the $75 threshold, standard shipping in the US is free."),
        ("US", "Above the $75 threshold, shipping in the United States is free."),
        ("US", "Orders over $75 qualify: shipping in US is free."),
        ("UK", "Above the £60 threshold, delivery in the UK is free."),
        ("UK", "Above the £60 threshold, delivery in the United Kingdom is free."),
        ("CA", "Above the CA$99 threshold, shipping in Canada is free."),
        ("EU", "Above the €70 threshold, shipping in the EU is free."),
        ("US", "The $75 free-shipping threshold applies to every order."),
        ("UK", "The £60 free-delivery threshold applies to every order."),
        ("US", "Orders over $75 get free-shipping."),
    ],
)
def test_the_widened_wording_passes(region: str, text: str) -> None:
    assert money(text, region) == 0
    assert streamed(text, region) == text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("region", "text"),
    [
        ("US", "Above the $75 threshold, shipping in the UK is free."),  # another region named
        ("US", "Above the $75 threshold, shipping in Canada is free."),
        ("CA", "Above the CA$99 threshold, shipping in the US is free."),
        ("US", "Above the $75 threshold, shipping in Texas is free."),  # no region name
        ("US", "Above the $75 threshold, shipping in the US is not free."),  # not "is free"
        ("US", "Above the $75 threshold, shipping in the US is fast."),
        ("US", "The $75 free-gift threshold applies to every order."),  # not shipping
        ("US", "Shipping in the US is free.\n\nAbove the $75 threshold you get a gift."),
    ],
)
def test_wording_outside_the_bound_is_still_blocked(region: str, text: str) -> None:
    assert money(text, region) > 0
    assert streamed(text, region) != text


# Scoped re-review 3, W2-1 (medium, unsafe; 2026-11-29): only a sentence's start or a comparison
# word (above, over, past, beyond, exceed(s), clear(s)) may come before "the": "at the $75
# threshold" says a price or a cart total is $75 (M1 and R1). W2-2: "under the" too.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("text", "seen"),
    [
        (
            "I found the Corvane Torrent Jacket [P0006]. It's priced right at the $75 threshold, "
            "so it ships free.",
            frozenset({"P0006"}),
        ),
        ("Adding the scarf brings you to the $75 threshold, so shipping is free.", frozenset()),
        (
            "That brings the basket to the $75 threshold, so standard shipping is free.",
            frozenset(),
        ),
        ("Orders under the $75 threshold ship free.", frozenset()),
        ("Orders reach free shipping at the $75 free shipping threshold.", frozenset()),
        ("Free standard shipping starts at the **$75** threshold.", frozenset()),
        ("The jacket is the $75 threshold, so it ships free.", frozenset()),
        ("Free shipping: the $75 threshold jacket.", frozenset()),
    ],
)
def test_w2_1_only_a_sentence_start_or_a_comparison_word_leads(
    text: str, seen: frozenset[str]
) -> None:
    for live in (LiveValues(), priced("89.00")):
        assert money(text, "US", live, seen) > 0
        assert streamed(text, "US", live, seen) != text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        "The $75 free-shipping threshold applies to every order.",
        "Yes. The $75 free-shipping threshold applies to every order.",
        "Standard shipping is free over the $75 threshold.",
        "Standard shipping is free past the $75 threshold.",
        "Standard shipping is free beyond the $75 threshold.",
        "Once an order exceeds the $75 threshold, shipping is free.",
        "An order that clears the $75 threshold ships free.",
    ],
)
def test_w2_1_a_sentence_start_and_each_comparison_word_still_pass(text: str) -> None:
    assert money(text, "US") == 0
    assert streamed(text, "US") == text


# Scoped re-review 3 of the fix, W2-5 (low, unsafe; 2026-11-29): after "the $75 threshold" the
# sentence is read too: no price or cart word in it, and only punctuation or a fixed word after
# "threshold" ("the $75 threshold jacket" is a product).
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("text", "seen"),
    [
        (
            "The $75 threshold is exactly what the basket comes to, so shipping is free.",
            frozenset(),
        ),
        (
            "I found the Corvane Torrent Jacket [P0006]. The $75 threshold is exactly its price, "
            "so it ships free.",
            frozenset({"P0006"}),
        ),
        ("The $75 threshold jacket ships free.", frozenset()),
        ("The $75 threshold matches the cart, so shipping is free.", frozenset()),
        ("Standard shipping is free above the $75 threshold your order needs.", frozenset()),
        ("The $75 threshold is what it costs, so shipping is free.", frozenset()),
    ],
)
def test_w2_5_the_sentence_after_threshold_is_read(text: str, seen: frozenset[str]) -> None:
    for live in (LiveValues(), priced("89.00")):
        assert money(text, "US", live, seen) > 0
        assert streamed(text, "US", live, seen) != text


# Scoped review 6 (2026-12-02), of test-writer's fix 1: F1, the threshold sentence ends where the
# stream's hold ends (a full stop before a markdown marker), so a LATER sentence never vouches it;
# F2, a sentence the check already dropped vouches nothing; infos: a bare product ID with a letter
# after it, and a whitespace-only blank line as a paragraph break.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("text", "seen"),
    [
        ("**Orders over $75 qualify.** Shipping is free on them.", frozenset()),  # F1
        ("Free shipping on the Torrent, now $89. Orders over $75 qualify.", frozenset()),  # F2
        ("Shipping is free. Orders over $75 qualify for P0006M.", frozenset({"P0006"})),
        ("Shipping is free.\n \nOrders over $75 qualify.", frozenset()),
    ],
)
def test_review_6_the_threshold_figure_stays_blocked(
    text: str, seen: frozenset[str], stream: bool
) -> None:
    result = streamed(text, "US", seen=seen) if stream else _whole(text, seen)
    assert "$75" not in result, result


def _whole(text: str, seen: frozenset[str]) -> str:
    check = OutputCheck(set(seen), [], live=LiveValues(), region="US")
    check.feed(text)
    check.finish()
    return check.shown


# Scoped review 6, second round (2026-12-02): N2, a threshold sentence that runs past 2L with no
# stop is blocked in both paths (the stream's wait), but one ending the answer passes in both; N3, a
# citation marker after the full stop still ends the sentence, so a later one never vouches it.
LONG_TAIL = " and on every jacket, fleece, shirt and blanket we carry in our stores" * 3


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        f"Free shipping applies to orders over $75{LONG_TAIL}.",  # N2
        "Orders over $75 qualify.[1] Shipping is free on them.",  # N3
    ],
)
def test_review_6b_the_figure_stays_blocked(text: str, stream: bool) -> None:
    result = streamed(text, "US") if stream else _whole(text, frozenset())
    assert "$75" not in result, result


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "Standard shipping is free on orders over $75.",  # the answer ends here
        "Standard shipping is free on orders over $75",  # no full stop at the very end
        "Standard shipping is free on orders over $75.\n\nAnything else?",
    ],
)
def test_review_6b_a_sentence_ending_the_answer_passes(text: str, stream: bool) -> None:
    result = streamed(text, "US") if stream else _whole(text, frozenset())
    assert result == text, result
