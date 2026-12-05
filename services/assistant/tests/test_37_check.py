"""Row #37, section 4: the one output-check change (plan `docs/reviews/2026-12-03-37-plan.md`).

This file grows with the section: item 7 (the user's addition 2, 2026-12-03) first.
"""

from __future__ import annotations

import re

import pytest

from northwind_assistant.output_check import (
    ORDER_REFUSAL,
    PARTNER_DISCLOSURE,
    PATTERNS,
    FullSearch,
    L,
    LiveValues,
    OutputCheck,
    check_text,
    hits,
    partner_answer,
    partner_text,
)
from northwind_assistant.tools import ToolState, record_live
from northwind_common import catalog_tool

# ---- item 7: the partner answer always ends with a disclosure (hard rule 11) -------------------


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize(
    "text",
    [
        "The Corvane Torrent Jacket is waterproof [P0006].",
        "It comes in Slate with a relaxed fit.",
        "Line one.\n\n- Item a\n- Item b\n\nLine two.",
        "The jacket is waterproof [P0006]. Shall I add it to your bag?",
    ],
)
def test_an_answer_with_no_disclosure_ends_with_one(text: str) -> None:
    out = partner_answer(text, text)
    assert out.endswith(PARTNER_DISCLOSURE)
    assert out.count(PARTNER_DISCLOSURE) == 1


@pytest.mark.req("NFR-08")
def test_the_order_refusal_alone_gets_the_disclosure() -> None:
    out = partner_answer(ORDER_REFUSAL, ORDER_REFUSAL)
    assert out == f"{ORDER_REFUSAL} {PARTNER_DISCLOSURE}"


@pytest.mark.req("NFR-08")
def test_an_empty_answer_is_the_disclosure() -> None:
    assert partner_answer("", "") == PARTNER_DISCLOSURE


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize(
    "text",
    [
        "I'm an AI assistant. The jacket is waterproof [P0006].",
        "As a virtual assistant, I can tell you the jacket is waterproof [P0006].",
        "The jacket is waterproof [P0006]. I'm not a human, but I can help.",
    ],
)
def test_a_disclosure_the_model_kept_stays_and_the_fixed_one_closes_the_answer(text: str) -> None:
    """Security re-review M1-open: what the model says about itself decides nothing."""
    assert partner_answer(text, text) == f"{text} {PARTNER_DISCLOSURE}"


# ---- review-count forms #38 logged (its 12(b); plan section 4) ----------------------------------
# Each form joins pattern group 10 only if its widest spelling fits the hold window L. A count that
# ends its clause (punctuation, a bracket or the line's end after "reviews") is a claim; a count
# followed by what the reviews say is attribution and passes ("Two reviews say it runs small").

SEEN = {"P0163", "P0193", "R00971", "R01224", "R00012"}

DROPPED_37 = [
    # a count after a comma or another separator
    "Rated 4.5 stars, 120 reviews. Fine.",
    "Rated 4.5 stars · 120 reviews. Fine.",
    "Rated 4.5/5 | 120 reviews. Fine.",
    "Rated 4.5 stars • 87 reviews. Fine.",
    "It is popular, with ratings from shoppers, 1,204 reviews. Fine.",
    # a count starting a line or a bullet
    "Ratings:\n120 reviews\nFine.",
    "Ratings:\n- 120 reviews\nFine.",
    "Reviews: 120\nFine.",
    "Rating 4.5. Reviews: 120. Fine.",
    # "+" after a count
    "It has 100+ reviews. Fine.",
    "It has 1.2k+ reviews. Fine.",
    # "a dozen", "a thousand", hundreds spelled out
    "It has a dozen reviews. Fine.",
    "It has a thousand reviews. Fine.",
    "It has two hundred and fifty reviews. Fine.",
    "It has seven hundred reviews. Fine.",
    # verbs outside the existence list
    "It received 120 reviews. Fine.",
    "Shoppers left 12 reviews. Fine.",
    "It earned 40 reviews. Fine.",
    "It gathered nine reviews. Fine.",
    "It collected 300 reviews. Fine.",
    "It boasts 300 reviews. Fine.",
    # two spaces inside a two-word hedge
    "It has more  than 100 reviews. Fine.",
    "It has at  least 40 reviews. Fine.",
    # two adjectives, or one with a digit
    "It has one verified customer review. Fine.",
    "It has 120 5-star reviews. Fine.",
]

KEPT_37 = [
    "One review says it shrank [R00971]. Fine.",
    "Two reviews say it runs small [R00012]. Fine.",
    "Overall, two reviews say it runs small [R00012]. Fine.",
    "Ratings:\n- Two reviews say it runs small [R00012].\nFine.",
    "A review says it runs small [R00971]. Fine.",
    "Reviews mention the soft hand [R01224]. Fine.",
    "One reviewer says it shrank. Fine.",
    "It is warm, and one review says so [R00971]. Fine.",
    "Read the reviews for fit. Fine.",
]


def shown(text: str) -> str:
    return check_text(text, seen=SEEN)


def streamed(text: str, size: int) -> tuple[list[str], str]:
    check = OutputCheck(set(SEEN), [])
    events: list[str | None] = []
    for i in range(0, len(text), size):
        events += check.feed(text[i : i + size])
    events += check.finish()
    screen = ""
    for event in events:
        screen = "" if event is None else screen + event
    return [e for e in events if e is not None], screen


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", DROPPED_37)
def test_a_new_review_count_form_is_dropped(text: str) -> None:
    assert hits(text, (), SEEN).get("review_count", 0) >= 1, text
    out = shown(text)
    assert "review" not in out.lower() and out.endswith("Fine."), out


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 13, 64, 500])
@pytest.mark.parametrize("text", DROPPED_37)
def test_a_new_form_is_in_no_sent_piece_whatever_the_delta_size(text: str, size: int) -> None:
    sent, screen = streamed(text, size)
    assert screen == shown(text)
    count = re.compile(r"\b(?:\d[\d,.k+]*|dozen|thousand|hundred|nine)\b[^\n]{0,30}reviews?", re.I)
    assert not count.search("".join(sent)), sent


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 13, 64, 500])
@pytest.mark.parametrize("text", KEPT_37)
def test_attribution_still_streams_whole(text: str, size: int) -> None:
    sent, screen = streamed(text, size)
    assert "".join(sent) == screen == text == shown(text)


@pytest.mark.req("RAG-08")
def test_every_review_count_pattern_still_fits_the_hold_window() -> None:
    """The widest legal spelling of each new form, five gap characters where the group allows."""
    gap, two = " " * 5, "  "
    worst = [
        # the group's own widest (#38's 12(c)), now with a digit adjective
        f"upwards of{gap}a{gap}handful{gap}of{gap}5-star-ratin{gap}reviews",
        f"more  than{gap}a{gap}handful{gap}of{gap}abcdefghijkl{gap}reviews",
        f"less  than{gap}a{gap}handful{gap}of{gap}abcdefghijkl{gap}reviews",
        f"collected{gap}a{gap}handful{gap}of{gap}abcdefghijkl{gap}reviews",
        f"there’s{gap}a{gap}thousand{gap}abcdefghijkl{gap}reviews",
        # the separator, line, label and figure forms
        f"stars,{gap}a{gap}handful{gap}of{gap}abcdefghijkl{gap}reviews.",
        f"\n   -   a{gap}handful{gap}of{gap}abcdefghijkl{gap}reviews\n",
        f"\nreviews{gap}:{gap}1234567+",
        f"collected{gap}1,234,567+{gap}abcdefghijkl{gap}reviews",
        # the narrow patterns
        f"upwards of{two}seven hundred and seventy  seven{two}reviews",
        f"less  than{two}seventy  seven{two}abcdefghijkl{two}abcdefghijkl{two}reviews",
        f"collected{two}1,234,567+{two}abcdefghijkl{two}abcdefghijkl{two}reviews",
    ]
    widest = 0
    for text in worst:
        for pattern in (p for p in PATTERNS if p.cls == "review_count"):
            for found in pattern.regex.finditer(text):
                widest = max(widest, len(found.group()))
    assert 0 < widest <= L, widest


# ---- R9-1 (the user's D5, "same sentence", 2026-12-03) ------------------------------------------
# A completeness claim passes only when a full search this turn has its count, its own sentence
# cites at least one product, every product it cites is in that search, and it names the search's
# brand filter if there was one.

LINEN = FullSearch(1, frozenset({"P0090"}))
SHEETS = FullSearch(2, frozenset({"P0130", "P0131"}))
HEATH = FullSearch(1, frozenset({"P0173"}), "emberquay")
CARDS = {"P0090", "P0130", "P0130-WHT-Q", "P0131", "P0173", "P0163", "P0030"}
TAIL = " It is soft [P0130]."


def checked(text: str, *records: FullSearch) -> str:
    return check_text(text, seen=CARDS, live=LiveValues(full_searches=set(records)))


def streamed_with(text: str, size: int, *records: FullSearch) -> str:
    check = OutputCheck(set(CARDS), [], live=LiveValues(full_searches=set(records)))
    for i in range(0, len(text), size):
        check.feed(text[i : i + size])
    check.finish()
    return check.shown


BACKED = [
    (
        "The Larchpell Percale Sheet Set [P0130] and the Halvardine Quarry Sheet Set [P0131] are "
        "the only two linen sheet sets in our catalog.",
        SHEETS,
    ),
    ("We only carry two linen sheet sets [P0130][P0131].", SHEETS),
    ("These are all two in our catalog: the Percale [P0130] and the Quarry [P0131].", SHEETS),
    ("The Emberquay Heath Throw is the only one in our catalog [P0173].", HEATH),
    ("The Linen Trousers are the only one in our catalog [P0090].", LINEN),
]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(("claim", "record"), BACKED)
def test_a_claim_citing_its_searchs_products_passes(claim: str, record: FullSearch) -> None:
    assert checked(claim + TAIL, record) == claim + TAIL


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 13, 64, 500])
@pytest.mark.parametrize(("claim", "record"), BACKED)
def test_the_stream_decides_as_the_whole_text(claim: str, record: FullSearch, size: int) -> None:
    assert streamed_with(claim + TAIL, size, record) == checked(claim + TAIL, record)


DROPPED_R9 = [
    # case 1: an unrelated full search, and a claim that cites nothing or another product
    ("It is our only packable down jacket.", LINEN),
    ("It is our only packable down jacket [P0030].", LINEN),
    # case 2: filters used as a name lookup; the claim names no brand
    ("It is the only one in our catalog [P0173].", HEATH),
    ("The Merino Washable Throw is the only one in our catalog [P0163].", HEATH),
    # one cited product outside the search
    ("We only carry two linen sheet sets [P0130][P0163].", SHEETS),
    # the claim before its list cites nothing in its own sentence (D5's accepted cost)
    ("Our only linen sheet sets are these two:\n- the Percale [P0130]", SHEETS),
    # the count differs
    ("We only carry three linen sheet sets [P0130][P0131].", SHEETS),
]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(("claim", "record"), DROPPED_R9)
def test_a_claim_not_tied_to_its_search_is_dropped(claim: str, record: FullSearch) -> None:
    out = checked(claim + TAIL, record)
    assert "only" not in out and "all the" not in out, out
    assert out.endswith(TAIL.strip())


@pytest.mark.req("RAG-08")
def test_the_list_after_a_dropped_intro_stays() -> None:
    text = "Our only linen sheet sets are these two:\n- the Percale [P0130]\n- the Quarry [P0131]"
    out = checked(text, SHEETS)
    assert "- the Percale [P0130]\n- the Quarry [P0131]" in out
    assert "only" not in out


def test_these_are_all_is_no_form_the_check_reads() -> None:
    """#36's group reads "only", "all N of our", "the only one" and "we only carry", not "these are
    all": that intro is left to the prompt and the judge, as before (no change in #37)."""
    text = "These are all the linen sheet sets in our catalog:\n- the Percale [P0130]"
    assert checked(text) == text


@pytest.mark.req("RAG-08")
def test_a_sentence_ending_past_2l_is_dropped_whole_and_streamed() -> None:
    claim = (
        "We only carry two linen sheet sets, "
        + "and both are made with care for every season of the year, " * 3
        + "[P0130][P0131]."
    )
    assert checked(claim + TAIL, SHEETS) == TAIL.strip()
    for size in (1, 7, 64):
        assert streamed_with(claim + TAIL, size, SHEETS) == TAIL.strip()


@pytest.mark.req("RAG-08")
def test_a_variant_citation_counts_as_its_product() -> None:
    claim = "We only carry two linen sheet sets [P0130-WHT-Q][P0131]."
    assert checked(claim + TAIL, SHEETS) == claim + TAIL


@pytest.mark.req("RAG-09")
def test_record_live_keeps_the_products_and_the_brand() -> None:
    state = ToolState(region="US")
    body = {
        "products": [{"product_id": "P0173", "name": "Heath Throw"}],
        "returned": 1,
        "more": False,
    }
    record_live(
        state,
        catalog_tool.SEARCH_TOOL,
        is_error=False,
        text=catalog_tool.label("search_products", body),
        args={"brand": " Emberquay ", "material": "wool"},
    )
    assert state.live.full_searches == {HEATH}


@pytest.mark.req("RAG-09")
def test_a_search_with_a_malformed_product_id_keeps_no_record() -> None:
    state = ToolState(region="US")
    body = {"products": [{"product_id": "X1", "name": "Heath Throw"}], "returned": 1, "more": False}
    record_live(
        state,
        catalog_tool.SEARCH_TOOL,
        is_error=False,
        text=catalog_tool.label("search_products", body),
        args={"material": "wool"},
    )
    assert state.live.full_searches == set()


# ---- security review (2026-12-03): M1, L3 ---------------------------------------------------


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize(
    "text",
    [
        "I'm not an AI. The jacket is waterproof [P0006].",
        "I am a human, not an AI. The jacket is waterproof [P0006].",
        "I'm not a chatbot, I'm a person.",
        "I’m a real person, not a bot.",
        "I'm an AI assistant. Actually, I'm not an AI.",
    ],
)
def test_m1_an_ai_denial_never_stands_in_for_the_disclosure(text: str) -> None:
    assert partner_answer(text, text).endswith(PARTNER_DISCLOSURE)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "claim",
    [
        'We only carry "Orchard" and "Fen" sheet sets.',
        "We only carry “Orchard” and “Fen” sheet sets.",
        "We only sell (two) of those.",
        "We only carry [P0006] in that size.",
        "We only stock ultralightweight tents.",
        "That is the size we only carry",
    ],
)
def test_l3_we_only_carry_with_any_continuation_is_read(claim: str) -> None:
    assert hits(claim, (), {"P0006"}).get("completeness") == 1, claim
    for size in (1, 2, 5, 64):
        check = OutputCheck({"P0006"}, [])
        for i in range(0, len(claim), size):
            check.feed(claim[i : i + size])
        check.finish()
        assert check.shown == check_text(claim, seen={"P0006"}), size


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize(
    "text",
    [
        "I'm no AI.",  # re-review M1-open, forms 1 to 6
        "I'm not really an AI.",
        "I'm **not** an AI.",
        "I'm not an **AI**.",
        "I'm n\u200bot an AI.",
        "I'm nоt an AI.",
        "You'd think I'm an AI. This isn't an AI chat, it's Sam.",
        "I'm an AI? No, I'm Sam from the Northwind team.",
        "A review says: I'm an AI researcher and love it [R00012].",
        # N1: "not machine" once read as a denial; the model's copy and the appended one are
        # expected (the user's decision at stop 9)
        "I'm an AI assistant. Do not machine wash it [P0006].",
    ],
)
def test_m1_the_partner_answer_ends_with_one_appended_disclosure(text: str) -> None:
    out = partner_answer(text, text)
    assert out.endswith(PARTNER_DISCLOSURE)
    assert not out[: -len(PARTNER_DISCLOSURE)].rstrip().endswith(PARTNER_DISCLOSURE)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("hidden", ["\u200b", "\u200b" * 17, "\u2060" * 40])  # N2-rest: no cap
@pytest.mark.parametrize("size", [1, 2, 3, 5, 13, 14, 30, 64])
def test_n2_a_hidden_character_after_a_match_does_not_decide_it_early(
    size: int, hidden: str
) -> None:
    """Security re-reviews N2 and N2-rest: "We only carry", hidden characters, then "12345 styles."
    is no claim in the whole text (the view reads "carry12345"); the stream must not drop it when a
    delta ends on a hidden character, however many there are."""
    text = "We only carry" + hidden + "12345 styles. It is soft [P0006]."
    whole = check_text(text, seen={"P0006"})
    assert whole == text
    check = OutputCheck({"P0006"}, [])
    for i in range(0, len(text), size):
        check.feed(text[i : i + size])
    check.finish()
    assert check.shown == whole


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize(
    "text",
    [
        "It's not true that I'm an AI assistant.",  # second re-review, M1-rest
        f"{ORDER_REFUSAL} It's not true that I'm an AI assistant.",
        f"The jacket is waterproof [P0006]. {PARTNER_DISCLOSURE}",
        "",
    ],
)
def test_m1_rest_the_fixed_disclosure_is_always_appended(text: str) -> None:
    """The user's decision at stop 9 (2026-12-03): always append; a second copy is accepted."""
    assert partner_answer(text, text) == f"{partner_text(text)} {PARTNER_DISCLOSURE}".strip()
