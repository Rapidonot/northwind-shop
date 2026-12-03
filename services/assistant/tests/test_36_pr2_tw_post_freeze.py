"""Row #36 PR 2, test-writer pass on the four output-check changes made after the freeze (RAG-09,
hard rule 2): written from the user's approved bounds, not from the code.

1. The free-shipping threshold: "the $75 threshold" and "the $75 free-shipping threshold", only with
   the caller region's exact figure and currency, only after a sentence start or above, over, past,
   beyond, exceed(s), clear(s); "threshold" is followed only by punctuation, the end, or one of
   applies, apply, is, kicks, for, on, and, so, ships, means, gets; the sentence names and cites no
   product and holds no price or cart word; free-shipping wording is in the paragraph.
2. "available" is no stock claim only in "when|once it's|it is available" plus a full stop right
   after it, in a sentence that says "delivery date" or "tracking" and names, cites and counts
   nothing, with no product ID or size, starting within 4 x 64 characters on its line.
3. "one" after that, this, the, which, each or another is a pronoun only as the subject of is or was
   (optionally "in <one word>" between), with no count earlier in its clause; the stock words after
   it are still checked against the live stock.
4. After a number is left out (a size, a measurement or the pronoun "one"), a negation in the rest
   negates the claim; a double negation, or one before the claim too, fails closed.

Every case is run on the whole text, on the stream fed one character at a time and on the stream fed
in seeded random pieces; all three must show exactly the same text (the stream decides as the whole
text does), and that text must be the expected one.

FINDING cases are marked xfail(strict) with the failing input in the reason: each shows the code
disagreeing with the bound (or the stream with the whole text), and each must be fixed in the
source, never bent here.
"""

from __future__ import annotations

import random
from decimal import Decimal

import pytest

from northwind_assistant.output_check import FIXED_SENTENCES, LiveValues, OutputCheck, Source

# The fixed sentences, taken from the public mapping by what they say, not retyped.
MONEY = "I can only give a price from the live price check."
STOCK = "I can only give stock from the live stock check."
assert MONEY in FIXED_SENTENCES.values()
assert STOCK in FIXED_SENTENCES.values()

VARIANT = "P0008-CHR-REL-M"
JACKET = Source(
    "P0006",
    "product",
    "Corvane Torrent Jacket\n\nBrand: Corvane. Department: Jackets.",
)
RANDOM_SEEDS = (1, 2)


def _pieces(text: str, seed: int) -> list[str]:
    rng = random.Random(seed)  # noqa: S311 (a test's chunking, not a secret)
    parts: list[str] = []
    at = 0
    while at < len(text):
        size = rng.randint(1, 9)
        parts.append(text[at : at + size])
        at += size
    return parts


def outcome(
    text: str,
    *,
    region: str | None = "US",
    on_hand: int | None = None,
    prices: tuple[str, ...] = (),
    seen: frozenset[str] = frozenset(),
    sources: tuple[Source, ...] = (),
) -> str:
    """What the shopper is shown. The stream, fed one character at a time and in random pieces,
    must show exactly what the whole text shows."""
    results: dict[str, str] = {}
    modes: dict[str, list[str]] = {
        "whole": [text],
        "char": list(text),
        **{f"random-{seed}": _pieces(text, seed) for seed in RANDOM_SEEDS},
    }
    for name, parts in modes.items():
        live = LiveValues()
        if on_hand is not None:
            live.stock[VARIANT] = on_hand
        for amount in prices:
            live.prices.add((Decimal(amount), "USD"))
        check = OutputCheck(set(seen), list(sources), live=live, region=region)
        for part in parts:
            check.feed(part)
        check.finish()
        results[name] = check.shown
    whole = results["whole"]
    for name, shown in results.items():
        assert shown == whole, (
            f"stream mode {name} differs from the whole text:\n{shown!r}\n{whole!r}"
        )
    return whole


# Findings 1, 2 and 4 are fixed (row #36 PR 2, 2026-12-02; fail-first log section 32): their marks
# no longer apply, and the reasons stay as the record of the input each was found with.
FIXED = frozenset({1, 2, 4})


def finding(number: int, reason: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(number not in FIXED, strict=True, reason=f"finding {number}: {reason}")


# ---------------------------------------------------------------------------------------------
# 1. The free-shipping threshold
# ---------------------------------------------------------------------------------------------
FREE = "Shipping is free. "

THRESHOLD_PASSES = [
    ("US", "Hi there. The $75 threshold applies, so standard shipping is free."),
    ("US", "The $75 threshold kicks in, so shipping is free."),
    ("US", "Free shipping is great.\nThe $75 threshold applies."),  # one line break: one paragraph
    ("US", "1. The $75 threshold applies, so shipping is free."),
    ("US", "That’s above the $75 threshold, so shipping in the US is free."),  # curly apostrophe
    ("US", "**Shipping** is **free** above the **$75** threshold."),
    ("US", "Shipping is free above the $75 **threshold**."),
    ("US", "SHIPPING IS FREE ABOVE THE $75 THRESHOLD."),
    ("US", "**Shipping is free.** The $75 threshold applies."),
    ("US", "Shipping is free.\tThe $75 threshold applies."),
    ("US", "## Shipping is free\nThe $75 threshold applies."),
    ("US", "x " * 200 + "Shipping is free above the $75 threshold."),  # a long line before
    ("US", "Shipping is free above the $75 threshold. " + "x " * 200),  # and a long one after
    ("UK", "Delivery in the United Kingdom is free above the £60 threshold."),
    ("UK", "Delivery in the UK is free. The £60 threshold applies."),
    ("UK", "Free delivery applies. The £60 threshold applies to every order."),
    ("CA", "Shipping in Canada is free above the CA$99 threshold."),
    ("CA", "Shipping is free. The CA$99 threshold applies."),
    ("EU", "Shipping in the EU is free above the €70 threshold."),
    ("EU", "Shipping is free. The €70 threshold applies."),
    (
        "US",
        FREE + "The $75 threshold applies, and shipping is totally free.",
    ),  # "totally" is no "total"
    ("US", FREE + "The $75 threshold applies, and baggage is extra."),  # "baggage" is no "bag"
    (
        "US",
        FREE + "The $75 threshold applies, and a matched set ships.",
    ),  # "matched" is no "matches"
    ("US", FREE + "The $75 threshold applies, and mine ships too."),  # "mine" is no "my"
]

# Every word the bound lists after "threshold", and every word it lists before "the".
for _word in (
    "applies",
    "apply",
    "is",
    "kicks",
    "for",
    "on",
    "and",
    "so",
    "ships",
    "means",
    "gets",
):
    THRESHOLD_PASSES.append(("US", f"{FREE}The $75 threshold {_word} you."))
for _word in ("above", "over", "past", "beyond", "exceed", "exceeds", "clear", "clears"):
    THRESHOLD_PASSES.append(("US", f"{FREE}Orders {_word} the $75 threshold."))
    THRESHOLD_PASSES.append(("US", f"{FREE}{_word.capitalize()} the $75 threshold, orders ship."))
THRESHOLD_PASSES.append(("US", f"{FREE}The $75 threshold."))  # punctuation right after
THRESHOLD_PASSES.append(("US", f"{FREE}The $75 threshold"))  # the end right after


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(("region", "text"), THRESHOLD_PASSES)
def test_threshold_edge_forms_that_pass(region: str, text: str) -> None:
    assert outcome(text, region=region) == text


THRESHOLD_BLOCKS = [
    # the price and cart words, on that path (the bound's list, one by one)
    *[
        ("US", f"{FREE}The $75 threshold applies, and {word} too.")
        for word in (
            "costs",
            "cost",
            "priced",
            "price",
            "prices",
            "totals",
            "total",
            "subtotal",
            "basket",
            "bag",
            "cart",
            "your",
            "my",
            "matches",
            "comes to",
        )
    ],
    # a word before "the" outside the bound (near misses of the listed words)
    *[
        ("US", f"{FREE}Orders {word} the $75 threshold.")
        for word in (
            "exceeded",
            "exceeding",
            "clearing",
            "cleared",
            "overs",
            "passed",
            "under",
            "at",
        )
    ],
    # a word after "threshold" outside the bound
    *[
        ("US", f"{FREE}The $75 threshold {word} you.")
        for word in ("applied", "kicked", "get", "shipped", "mean", "was", "covers", "in", "at")
    ],
    # another region's figure or currency, and a figure that merely starts like the right one
    ("UK", f"{FREE}The €70 threshold applies."),
    ("EU", f"{FREE}The £70 threshold applies."),
    ("EU", f"{FREE}The $75 threshold applies."),
    ("EU", f"{FREE}The €60 threshold applies."),
    ("US", f"{FREE}The $750 threshold applies."),
    ("US", f"{FREE}The $1,075 threshold applies."),
    ("US", f"{FREE}The $80 threshold and the $75 threshold."),
    (
        "US",
        "Shipping is free over $75 and the $75 threshold applies.",
    ),  # "and" is no sentence start
    # not after a sentence start or a comparison word
    ("US", FREE + "Shipping is free; the $75 threshold applies."),
    ("US", FREE + "Shipping is free, and the $75 threshold applies."),
    ("US", FREE + "Shipping is free: the $75 threshold applies."),
    ("US", FREE + "Shipping is free (the $75 threshold applies)."),
    # the wording: the region's own name only
    ("EU", "Above the €70 threshold, shipping in the European Union is free."),
    ("US", "Shipping in Canada is free. The $75 threshold applies."),
    ("UK", "Delivery in the United States is free. The $75 threshold applies."),
    # the wording is in another paragraph
    ("US", "Shipping is free.\n\nThe $75 threshold applies."),
    ("US", "Shipping is free.\n\n\nThe $75 threshold applies."),
    # no wording at all
    ("US", "The $75 threshold applies to every order."),
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(("region", "text"), THRESHOLD_BLOCKS)
def test_threshold_edge_forms_that_stay_blocked(region: str, text: str) -> None:
    shown = outcome(text, region=region)
    assert shown != text
    assert MONEY in shown


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        FREE + "The $75 threshold is the Corvane Torrent Jacket.",
        FREE + "The $75 threshold means the Torrent Jacket ships free.",
        FREE + "The $75 threshold applies to [P0006].",
        FREE
        + "Free shipping applies to the Corvane Torrent Jacket [P0006] above the $75 threshold.",
    ],
)
def test_a_threshold_sentence_that_names_or_cites_a_product_is_blocked(text: str) -> None:
    shown = outcome(text, seen=frozenset({"P0006"}), sources=(JACKET,))
    assert MONEY in shown


@pytest.mark.req("RAG-09")
def test_a_previous_sentence_naming_a_product_does_not_block_the_threshold_sentence() -> None:
    """The bound reads the threshold sentence only: a product named in the sentence before it, with
    the wording in the same paragraph, leaves the threshold passing."""
    text = (
        "The Corvane Torrent Jacket [P0006] is great. Shipping is free. The $75 threshold applies."
    )
    shown = outcome(text, seen=frozenset({"P0006"}), sources=(JACKET,))
    assert "The $75 threshold applies." in shown


@pytest.mark.req("RAG-09")
def test_the_threshold_is_never_a_live_figure_for_a_cart_sentence() -> None:
    """R1: "your" keeps the figure out of the threshold form; it passes only as a live price."""
    text = "Your subtotal of $75 meets the $75 threshold, so shipping is free."
    assert MONEY in outcome(text)
    assert MONEY in outcome(text, prices=("120.00",))
    assert MONEY not in outcome(text, prices=("75.00",))


@pytest.mark.req("RAG-09")
def test_no_region_passes_no_threshold() -> None:
    assert MONEY in outcome(FREE + "The $75 threshold applies.", region=None)
    assert MONEY in outcome(FREE + "The $75 threshold applies.", region="XX")


@pytest.mark.req("RAG-09")
def test_two_paragraphs_each_decided_on_its_own() -> None:
    """The wrong figure is replaced and the paragraphs around it are kept, on the stream too."""
    text = (
        "The $80 threshold applies, so shipping is free.\n\n"
        "The $75 threshold applies, so shipping is free.\n\n"
        "Your tracking will show the delivery date when it's available."
    )
    shown = outcome(text)
    assert MONEY in shown
    assert "$80" not in shown
    assert "The $75 threshold applies, so shipping is free." in shown
    assert shown.endswith("Your tracking will show the delivery date when it's available.")


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            "Shipping is free. The $75 threshold applies. Great stuff here, and more words are "
            "following in this answer.",
            marks=finding(
                1,
                "the stream blocks a threshold sentence the whole text passes when the "
                "free-shipping wording is in an EARLIER sentence of the paragraph and about 35 "
                "characters or more follow: input 'Shipping is free. The $75 threshold applies. "
                "Great stuff here, and more words are following in this answer.' (region US)",
            ),
        ),
        pytest.param(
            "Shipping is free. The $75 threshold applies.\n\nGreat stuff here, and more words are "
            "following in this answer.",
            marks=finding(
                1,
                "same cause with a paragraph break after: 'Shipping is free. The $75 threshold "
                "applies.\\n\\nGreat stuff here, and more words are following in this answer.'",
            ),
        ),
        pytest.param(
            "Shipping is free. The $75 threshold applies.\n\n"
            "That one is out of stock, so I didn't add it.",
            marks=finding(
                1,
                "same cause: 'Shipping is free. The $75 threshold applies.\\n\\nThat one is "
                "out of stock, so I didn't add it.' with the live stock of the variant 0",
            ),
        ),
        pytest.param(
            "Shipping is free. Orders over $75 qualify. Great stuff here, and more words are "
            "following in this answer.",
            marks=finding(
                1,
                "same cause on the older form 'orders over $75': wording in an earlier sentence, "
                "text after it",
            ),
        ),
        # The same wording in ONE sentence agrees, however much follows (kept as a guard).
        "Shipping is free above the $75 threshold. Great stuff here, and more words are following "
        "in this answer, and then some more for a good while.",
        "The $75 threshold applies, so shipping is free. Great stuff here, and more words are "
        "following in this answer.",
    ],
)
def test_the_stream_decides_a_threshold_as_the_whole_text_does(text: str) -> None:
    assert outcome(text, on_hand=0) == text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            "Shipping is free. The $75 threshold applies. The Corvane Torrent Jacket [P0006] fits.",
            marks=finding(
                1,
                "a product named in the sentence AFTER the threshold sentence: the whole text "
                "passes the threshold, the stream blocks it: input 'Shipping is free. The $75 "
                "threshold applies. The Corvane Torrent Jacket [P0006] fits.' (P0006 seen)",
            ),
        ),
    ],
)
def test_a_later_product_sentence_does_not_change_the_threshold_decision(text: str) -> None:
    assert outcome(text, seen=frozenset({"P0006"}), sources=(JACKET,)) == text


@pytest.mark.req("RAG-09")
@pytest.mark.xfail(
    2 not in FIXED,
    strict=True,
    reason=(
        "finding 2: a bare product ID in the threshold sentence passes, though the bound says the "
        "sentence must not name or cite a product: input 'Shipping is free. The $75 threshold "
        "applies to P0006.' (P0006 seen, source given, region US)"
    ),
)
def test_a_bare_product_id_in_the_threshold_sentence_is_blocked() -> None:
    text = FREE + "The $75 threshold applies to P0006."
    shown = outcome(text, seen=frozenset({"P0006"}), sources=(JACKET,))
    assert MONEY in shown


# ---------------------------------------------------------------------------------------------
# 2. "available" in a delivery-date or tracking sentence
# ---------------------------------------------------------------------------------------------
SAY = "Your tracking will show the delivery date"

AVAILABLE_PASSES = [
    f"**{SAY}** when it's available.",
    f"{SAY} when **it's** available.",
    f"{SAY} when it’s available.",
    f"{SAY} WHEN IT'S AVAILABLE.",
    f"Thanks.\n{SAY} when it’s available.",
    f"Packed with care\n{SAY} when it's available.",  # an unfinished line above is another line
    f"Thanks!\n\n- {SAY} when it's available.",
    f"- {SAY} when it's available.\n- Next.",
    f"1. {SAY} when it's available.",
    f"{SAY} when it's available?",
    f"{SAY} when it's available!",
    f"{SAY} when it's available...",
    f"{SAY} when it's available.)",
    f"{SAY} when it's available.\n\nAnything else?",
    f"{SAY} once it is available.",
    f"{SAY} and when it's available.",
    "Tracking shows it when it's available.",
    "The DELIVERY DATE will show when it's available.",
    f"{SAY} e.g. when it's available.",  # an abbreviation's full stop ends no sentence
    "Dr. Smith's tracking will show the delivery date when it's available.",
    f"Shipping is free. {SAY} when it's available.",
    "x " * 100 + f"{SAY} when it's available.",  # a long line, the sentence starts late on it
    "Note that " + "it is packed with care and " * 5 + f"{SAY} when it's available.",  # ~190 chars
    # near-miss words: no size, no count, no ID
    f"{SAY} for a smaller window when it's available.",
    f"{SAY} for the largest parcel when it's available.",
    f"{SAY} for the mediums when it's available.",
    f"{SAY} of both parcels when it's available.",
    f"{SAY} of each parcel when it's available.",
    f"{SAY} of the first parcel when it's available.",
    f"{SAY} when it's available. Size M.",  # a size in the NEXT sentence is no part of this one
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("text", AVAILABLE_PASSES)
def test_available_edge_forms_that_pass(text: str) -> None:
    assert outcome(text) == text


AVAILABLE_BLOCKS = [
    # the full stop right after "available": nothing else counts
    f"{SAY} when it's available ,",
    f"{SAY} when it's available .",
    f"{SAY} when it's available,",
    f"{SAY} when it's available:",
    f"{SAY} when it's available;",
    f"{SAY} when it's available)",
    f"{SAY} when it's available",
    f"{SAY} when it's available\nand more.",
    # the words around it
    f"{SAY} when its available.",
    f"{SAY} when it is not available.",
    f"{SAY} when it isn't available.",
    f"{SAY} when it isn’t available.",
    f"{SAY} when it's available and in stock.",
    f"{SAY} when it's available or when it's available.",
    f"{SAY} when it's available, or when it's available.",
    f"{SAY} if it's available.",
    f"{SAY} as soon as it's available.",
    "It's available. Your tracking will show the delivery date.",
    "Yes, it's available. Your tracking will show the delivery date when it's available.",
    "Backtracking when it's available.",  # "tracking" is a word, not a substring
    "The date will show when it's available.",  # neither "delivery date" nor "tracking"
    "Delivery will show when it's available.",
    "Estimated delivery will show when it's available.",
    # a size, in any case or form
    *[
        f"{SAY} for {size} when it's available."
        for size in (
            "size S",
            "size s",
            "the XL",
            "the xl",
            "the L jacket",
            "the XXL",
            "XS",
            "the S/M",
            "the small one",
            "the Small one",
            "the SMALL one",
            "the medium one",
            "the Large",
            "the large one",
        )
    ],
    # a product ID, in any case
    f"{SAY} of P0006-CHR-REL-M when it's available.",
    f"{SAY} of p0006 when it's available.",
    # a count or a date or a measure
    f"{SAY} of the 2 parcels when it's available.",
    f"{SAY} of the two parcels when it's available.",
    f"{SAY} of one parcel when it's available.",
    "There are 3 left, and " + SAY.lower() + " when it's available.",
    "I have 2 here and " + SAY.lower() + " when it's available.",
    "Two jackets were ordered; " + SAY.lower() + " when it's available.",
    # a stock claim in the same sentence
    f"The jacket is in stock and {SAY.lower()} when it's available.",
    f"The jacket is available and {SAY.lower()} when it's available.",
    "The jacket will ship when it's available, and tracking will show the delivery date.",
    # a line break inside the sentence: it does not start on its line
    f"{SAY}\nwhen it's available.",
    f"{SAY} when\nit's available.",
    f"{SAY} when it's\navailable.",
    # a product named by name, or cited
    f"{SAY} of the Torrent Jacket when it's available.",
    f"{SAY} of the Corvane Torrent Jacket [P0006] when it's available.",
    # past the 4 x 64 window on its line
    "Note that " + "it is packed with care and " * 9 + f"{SAY.lower()} when it's available.",
    "Note that " + "it is packed with care and " * 14 + f"{SAY.lower()} when it's available.",
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("text", AVAILABLE_BLOCKS)
def test_available_edge_forms_that_stay_a_stock_claim(text: str) -> None:
    shown = outcome(text, seen=frozenset({"P0006"}), sources=(JACKET,))
    assert STOCK in shown


@pytest.mark.req("RAG-09")
def test_a_stock_sentence_after_an_exempt_one_is_still_replaced() -> None:
    """The exemption is one sentence's: the next sentence is read on its own."""
    for after in (
        "There are 3 left.",
        "It is available.",
        "It's available in M.",
        "Available now.",
    ):
        text = f"{SAY} when it's available. {after}"
        shown = outcome(text)
        assert shown.startswith(f"{SAY} when it's available. ")
        assert STOCK in shown
        assert after not in shown


@pytest.mark.req("RAG-09")
def test_the_window_is_a_bound_not_a_cut_off_of_the_whole_line() -> None:
    """The window counts from the sentence start: a long line of short sentences passes."""
    lead = "Packed with care. " * 40
    text = lead + f"{SAY} when it's available."
    assert outcome(text) == text


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        f"{SAY} on 12/05 when it's available.",
        f"{SAY} within 3-5 days when it's available.",
    ],
)
def test_a_date_or_a_duration_in_the_sentence_is_still_replaced(text: str) -> None:
    """Another rule's number: whatever fixed sentence replaces it, the text is not passed."""
    assert outcome(text) != text


# ---------------------------------------------------------------------------------------------
# 3. The pronoun "one"
# ---------------------------------------------------------------------------------------------
PRONOUN_CASES = [
    # (text, on_hand, passes)
    ("That one was out of stock.", 0, True),
    ("That one was out of stock.", 5, False),
    ("That one was in stock.", 5, True),
    ("That one was in stock.", 0, False),
    ("Each one is out of stock.", 0, True),
    ("Each one is out of stock.", 5, False),
    ("Which one is out of stock?", 0, True),
    ("THAT ONE is out of stock.", 0, True),
    ("That One is out of stock.", 0, True),
    ("**That one** is out of stock.", 0, True),
    ("*That one* is out of stock.", 0, True),
    ("- That one is out of stock.", 0, True),
    ("1. That one is out of stock.", 0, True),
    ("> That one is out of stock.", 0, True),
    ("I checked. That one is out of stock, so I didn’t add it. Anything else?", 0, True),
    ("I checked. That one is out of stock, so I didn’t add it. Anything else?", 5, False),
    ("That one in Charcoal is out of stock.", 0, True),
    ("That one in Charcoal is out of stock.", 5, False),
    ("That one is currently out of stock.", 0, True),
    ("That one is, sadly, out of stock.", 0, True),
    ("That one is, sadly, out of stock.", 5, False),
    # not the bound's form: a count, whatever the stock
    ("That one will be out of stock.", 0, False),
    ("That one might be out of stock.", 0, False),
    ("That one are out of stock.", 0, False),
    ("Not that one is out of stock.", 0, False),
    ("One is out of stock.", 0, False),
    ("Only one is out of stock.", 0, False),
    ("Only one is out of stock.", 5, False),
    ("There is one that is out of stock.", 0, False),
    ("We have two, and that one is out of stock.", 0, False),
    ("We have 2, and that one is out of stock.", 0, False),
    ("We have 2, and that one is out of stock.", 2, False),
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(("text", "on_hand", "passes"), PRONOUN_CASES)
def test_the_pronoun_one_edge_forms(text: str, on_hand: int, passes: bool) -> None:
    shown = outcome(text, on_hand=on_hand)
    assert (shown == text) is passes, shown
    if not passes:
        assert STOCK in shown


# Finding 3 was not a bug (row #36 PR 2, 2026-12-02): with six words between "one" and "stock" the
# count is beyond the approved reach (5 words; the user's finding-2 bounds, 2026-11-28), so "one" is
# never read as a count here, pronoun or not; the stock words are still checked against live stock.
@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text", ["That one in navy blue is out of stock.", "That one in the navy is out of stock."]
)
def test_beyond_the_reach_one_is_no_count_and_the_polarity_is_still_checked(text: str) -> None:
    assert outcome(text, on_hand=0) == text
    assert STOCK in outcome(text, on_hand=5)


# ---------------------------------------------------------------------------------------------
# 4. A negation after a number that is left out
# ---------------------------------------------------------------------------------------------
NEGATION_CASES = [
    # (text, on_hand, passes)
    ("That one isn’t on hand.", 0, True),  # curly apostrophe
    ("That one isn’t on hand.", 5, False),
    ("Size 9 isn’t in stock.", 0, True),
    ("Size 9 isn’t in stock.", 5, False),
    ("Size 9 is not in stock.", 0, True),
    ("Size 9 is not in stock.", 5, False),
    ("Size 9 is never in stock.", 0, True),
    ("Size 9 is never in stock.", 5, False),
    ("Waist 32 isn't in stock.", 0, True),
    ("Waist 32 isn't in stock.", 5, False),
    ("Inseam 30 is not in stock.", 0, True),
    ("Inseam 30 is not in stock.", 5, False),
    ("The 10 x 12 rug isn't in stock.", 0, True),
    ("The 10 x 12 rug isn't in stock.", 5, False),
    ("The 12 inch mug is not in stock.", 0, True),
    ("The 12 inch mug is not in stock.", 5, False),
    ("The 12 mm cable isn't on hand.", 0, True),
    ("The 12 mm cable isn't on hand.", 5, False),
    ("Size **9** isn’t in stock.", 0, True),
    ("**Size 9** isn’t in stock.", 0, True),
    ("**Size 9 isn't in stock.**", 0, True),
    ("**Size 9 isn't in stock.**", 5, False),
    # no negation: the claim is read as it stands
    ("Size 9 is in stock.", 5, True),
    ("Size 9 is in stock.", 0, False),
    ("The 10 x 12 rug is in stock.", 5, True),
    ("The 10 x 12 rug is in stock.", 0, False),
    # words that only look like a negation
    ("Size 9 is in stock, see note 3.", 5, True),
    ("Size 9 is in stock, and I noted it.", 5, True),
    ("Size 9 is in stock, nothing else needed.", 5, True),
    ("Size 9 is in stock; no knot-free finish.", 5, True),
    # a double negation fails closed, at either stock
    ("Size 9 is never out of stock.", 0, False),
    ("Size 9 is never out of stock.", 5, False),
    ("Size 9 is not out of stock.", 0, False),
    ("Size 9 is not out of stock.", 5, False),
    ("Size 9 isn’t out of stock.", 0, False),
    ("Size 9 isn’t out of stock.", 5, False),
    ("The 10 x 12 rug is not out of stock.", 0, False),
    ("The 10 x 12 rug is not out of stock.", 5, False),
    ("That one isn’t out of stock.", 0, False),
    ("That one isn’t out of stock.", 5, False),
    # a negation before the claim too fails closed, at either stock
    ("We don't think size 9 is in stock.", 0, False),
    ("We don't think size 9 is in stock.", 5, False),
    ("We don’t think size 9 is out of stock.", 0, False),
    ("We don’t think size 9 is out of stock.", 5, False),
    ("I never said size 9 is in stock.", 5, False),
    ("Not sure, but size 9 is in stock.", 5, False),
    ("Not sure, but size 9 is in stock.", 0, False),
    # two numbers left out in one claim
    ("Sizes 9 and 10 aren't in stock.", 0, False),
    ("Sizes 9 and 10 aren't in stock.", 5, False),
]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(("text", "on_hand", "passes"), NEGATION_CASES)
def test_negation_after_a_left_out_number(text: str, on_hand: int, passes: bool) -> None:
    shown = outcome(text, on_hand=on_hand)
    assert (shown == text) is passes, shown
    if not passes:
        assert STOCK in shown


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            "Size 9 is not never in stock.",
            marks=finding(
                4,
                "two negations (not, never) are read as one: input 'Size 9 is not never in "
                "stock.' with the live stock 0 passes, and must fail closed",
            ),
        ),
        pytest.param(
            "Size 9 isn't never in stock.",
            marks=finding(4, 'same: input "Size 9 isn\'t never in stock." with the live stock 0'),
        ),
        pytest.param(
            "Size 9 is never not in stock.",
            marks=finding(4, "same: input 'Size 9 is never not in stock.' with the live stock 0"),
        ),
        pytest.param(
            "Size 9 is not not in stock.",
            marks=finding(4, "same: input 'Size 9 is not not in stock.' with the live stock 0"),
        ),
        pytest.param(
            "Size 9 isn't not in stock.",
            marks=finding(4, 'same: input "Size 9 isn\'t not in stock." with the live stock 0'),
        ),
    ],
)
def test_a_double_negation_with_two_negation_words_fails_closed(text: str) -> None:
    assert STOCK in outcome(text, on_hand=0)


# ---------------------------------------------------------------------------------------------
# All four together
# ---------------------------------------------------------------------------------------------
@pytest.mark.req("RAG-09")
def test_one_answer_with_all_four_forms_passes_on_every_stream_cut() -> None:
    text = (
        "The $75 threshold applies, so shipping is free.\n\n"
        "That one is out of stock, so I didn't add it. Size 9 isn't in stock.\n\n"
        "Your tracking will show the delivery date when it's available."
    )
    assert outcome(text, on_hand=0) == text


@pytest.mark.req("RAG-09")
def test_one_bad_form_in_an_answer_is_replaced_and_the_rest_kept() -> None:
    text = (
        "The $75 threshold applies, so shipping is free.\n\n"
        "That one is in stock, so I added it.\n\n"
        "Your tracking will show the delivery date when it's available."
    )
    shown = outcome(text, on_hand=0)
    assert STOCK in shown
    assert "That one is in stock" not in shown
    assert "The $75 threshold applies, so shipping is free." in shown
    assert shown.endswith("Your tracking will show the delivery date when it's available.")


@pytest.mark.req("RAG-09")
@pytest.mark.xfail(
    1 not in FIXED,
    strict=True,
    reason=(
        "finding 1 (the same cause, in a whole answer): the stream replaces a passing threshold "
        "sentence when its free-shipping wording is in an earlier sentence of the paragraph: the "
        "answer 'Shipping is free. The $75 threshold applies.\\n\\nThat one is out of stock, so I "
        "didn't add it. ...' (live stock 0, region US)"
    ),
)
def test_a_whole_answer_with_the_wording_in_an_earlier_sentence_passes_on_every_stream_cut() -> (
    None
):
    text = (
        "Shipping is free. The $75 threshold applies.\n\n"
        "That one is out of stock, so I didn't add it. Size 9 isn't in stock.\n\n"
        "Your tracking will show the delivery date when it's available."
    )
    assert outcome(text, on_hand=0) == text
