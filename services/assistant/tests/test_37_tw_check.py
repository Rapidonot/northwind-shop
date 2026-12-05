"""Row #37, section 4, test-writer pass: adversarial cases for the one output-check change.

Written from the plan's criteria and the public interface (`check_text`, `OutputCheck`, `hits`,
`FullSearch`, `LiveValues`, `PATTERNS`, `L`), not from the implementation. The main idea is a
differential one: the stream and the whole text must decide the same, at every split.
"""

from __future__ import annotations

import random
import re
from collections.abc import Sequence
from re import _parser  # type: ignore[attr-defined]

import pytest

from northwind_assistant.output_check import (
    PATTERNS,
    FullSearch,
    L,
    LiveValues,
    OutputCheck,
    check_text,
    hits,
)

SEEN = {
    "P0130",
    "P0130-WHT-Q",
    "P0131",
    "P0173",
    "P0163",
    "P0163-WHT-Q",
    "P0040",
    "P0041",
    "P0042",
    "R00012",
    "R00971",
}
SHEETS = FullSearch(2, frozenset({"P0130", "P0131"}))
HEATH = FullSearch(1, frozenset({"P0173"}), "emberquay")
FLEECES = FullSearch(3, frozenset({"P0040", "P0041", "P0042"}))
ALL_RECORDS = (SHEETS, HEATH, FLEECES)


def whole(text: str, *records: FullSearch) -> str:
    return check_text(text, seen=SEEN, live=LiveValues(full_searches=set(records)))


def stream(text: str, cuts: Sequence[int], *records: FullSearch) -> tuple[str, str, list[str]]:
    """The checked text, the screen rebuilt from the events, and the pieces sent."""
    check = OutputCheck(set(SEEN), [], live=LiveValues(full_searches=set(records)))
    events: list[str | None] = []
    last = 0
    for cut in (*cuts, len(text)):
        events += check.feed(text[last:cut])
        last = cut
    events += check.finish()
    screen = ""
    for event in events:
        screen = "" if event is None else screen + event
    return check.shown, screen, [e for e in events if e is not None]


def by_size(text: str, size: int, *records: FullSearch) -> tuple[str, str, list[str]]:
    return stream(text, list(range(size, len(text), size)), *records)


# ---- pattern 7, "we only carry N": every two-piece split decides as the whole text -------------

CARRY = [
    "We only carry two linen sheet sets.",
    "We only carry two linen sheet sets [P0130][P0131].",
    "We only carry 2 linen sheet sets. Fine.",
    "we only sell one jacket in that colour.",
    "We only stock linen sheet sets.",
    "We only have a few left in that size.",
    "We only offer\none option.",
    "We **only** carry two linen sheet sets.",
    "We only carry: linen sheet sets.",
    "We only carry\u200b two linen sheet sets.",
    "We only carry rain jackets, so ask me about those.",
    "We only make wool. Fine.",
    "Well, we only carry two. Fine.",
]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", CARRY)
def test_pattern_7_decides_the_same_at_every_two_piece_split(text: str) -> None:
    expected = whole(text)
    for cut in range(1, len(text)):
        shown, screen, _ = stream(text, [cut])
        assert shown == screen == expected, (cut, text[:cut], text[cut:], shown, expected)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", CARRY)
def test_pattern_7_decides_the_same_at_every_three_piece_split_of_the_claim(text: str) -> None:
    expected = whole(text)
    end = min(len(text), 40)
    for a in range(1, end):
        for b in range(a + 1, end + 1):
            shown, screen, _ = stream(text, [a, b])
            assert shown == screen == expected, (a, b, shown, expected)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("size", [1, 2, 3, 4, 7, 16])
def test_pattern_7_unbacked_claim_is_in_no_sent_piece(size: int) -> None:
    text = "We only carry two linen sheet sets [P0130][P0131]. They are soft [P0130]."
    shown, screen, sent = by_size(text, size)
    assert "only carry" not in "".join(sent)
    assert shown == screen == whole(text)
    assert "only carry" not in shown


# ---- R9-1 / D5: same-sentence rule -------------------------------------------------------------


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        # the products are cited in the sentence before, or the one after
        "The Percale [P0130] and the Quarry [P0131] are linen. We only carry two linen sets.",
        "We only carry two linen sheet sets. See the Percale [P0130] and the Quarry [P0131].",
        # the citation is only on the next line
        "We only carry two linen sheet sets:\n- the Percale [P0130]\n- the Quarry [P0131]",
        # a citation to a review is no product
        "We only carry two linen sheet sets [R00012].",
        # a cited ID outside the checked sources is dropped first; nothing is left to back it
        "We only carry two linen sheet sets [P0999].",
    ],
)
def test_a_claim_whose_own_sentence_does_not_cite_its_products_is_dropped(text: str) -> None:
    out = whole(text, SHEETS)
    assert "only carry" not in out and "only two" not in out, out
    for size in (1, 3, 8, 64):
        assert by_size(text, size, SHEETS)[0] == out


@pytest.mark.req("RAG-08")
def test_a_citation_right_after_the_full_stop_is_in_the_sentence() -> None:
    text = "We only carry two linen sheet sets.[P0130][P0131] Fine."
    assert whole(text, SHEETS) == text


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    ("text", "records", "kept"),
    [
        # two searches with the same count: the claim needs one of them, whole
        (
            "We only carry two linen sets [P0130][P0131].",
            (SHEETS, FullSearch(2, frozenset({"P0040"}))),
            True,
        ),
        (
            "We only carry two linen sets [P0130][P0040].",
            (SHEETS, FullSearch(2, frozenset({"P0040"}))),
            False,
        ),
        # a brand record and a plain record with the same count: the plain one backs it
        ("We only carry one throw [P0173].", (HEATH, FullSearch(1, frozenset({"P0173"}))), True),
        ("We only carry one throw [P0173].", (HEATH,), False),
        # the brand named in other case, and inside other words
        ("EMBERQUAY has the only one in our catalog [P0173].", (HEATH,), True),
        ("The Emberquays throw is the only one in our catalog [P0173].", (HEATH,), False),
        ("The Emberquay-Heath throw is the only one in our catalog [P0173].", (HEATH,), True),
        # a brand with regex characters is read literally
        (
            "The AAB Co throw is the only one in our catalog [P0173].",
            (FullSearch(1, frozenset({"P0173"}), "a+b co"),),
            False,
        ),
        (
            "The A+B Co throw is the only one in our catalog [P0173].",
            (FullSearch(1, frozenset({"P0173"}), "a+b co"),),
            True,
        ),
        # the count: digits or words, and a different one
        ("We only carry 2 linen sets [P0130][P0131].", (SHEETS,), True),
        ("We only carry three linen sets [P0130][P0131].", (SHEETS,), False),
        ("We only carry one linen set [P0130].", (SHEETS,), False),
        # a variant of a product the search did not return
        ("We only carry two linen sets [P0130][P0163-WHT-Q].", (SHEETS,), False),
        ("We only carry two linen sets [P0130-WHT-Q][P0131].", (SHEETS,), True),
        # no record at all
        ("We only carry two linen sets [P0130][P0131].", (), False),
    ],
)
def test_the_record_decides(text: str, records: tuple[FullSearch, ...], kept: bool) -> None:
    out = whole(text, *records)
    assert (out == text) is kept, out
    for size in (1, 2, 5, 13, 64):
        assert by_size(text, size, *records)[0] == out, size


@pytest.mark.req("RAG-08")
def test_a_citation_outside_a_variant_group_is_read_inside_a_mixed_group() -> None:
    """One group with a product and a review: the product is read, the review is no product."""
    text = "We only carry two linen sets [P0130, P0131, R00012]."
    assert whole(text, SHEETS) == text
    assert "only carry" not in whole("We only carry two linen sets [P0130, P0040, R00012].", SHEETS)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("pad", [*range(0, 60, 6), *range(60, 200)])
def test_a_sentence_ending_far_past_the_claim_is_dropped_and_stream_agrees(pad: int) -> None:
    """2L (128) is the sentence's reach from the claim: the whole text and the stream decide alike
    at every padding, and an end far past it is never backed."""
    claim = "We only carry two linen sheet sets"
    text = f"{claim}{' and soft' * (pad // 9)}{'x' * (pad % 9)} [P0130][P0131]. It is soft [P0130]."
    out = whole(text, SHEETS)
    for size in (1, 2, 7, 64):
        assert by_size(text, size, SHEETS)[0] == out, (pad, size)
    if pad >= 190:
        assert "only carry" not in out, pad
    if pad == 0:
        assert "only carry" in out


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("pad", [94, 95, 96, 97])
def test_the_reach_boundary_decides_alike_for_a_one_word_pad(pad: int) -> None:
    text = f"We only carry two linen sheet sets {'x' * pad} [P0130][P0131]. Fine."
    out = whole(text, SHEETS)
    for size in (1, 2, 3, 4, 5, 8, 64, 500):
        assert by_size(text, size, SHEETS)[0] == out, (pad, size)


@pytest.mark.req("RAG-08")
def test_the_reach_is_one_cutoff_not_a_gap() -> None:
    """Once a longer sentence is dropped, no longer one comes back."""
    claim = "We only carry two linen sheet sets"
    kept = []
    for pad in range(0, 260, 3):
        text = f"{claim}{'x' * pad} [P0130][P0131]. Fine."
        kept.append("only carry" in whole(text, SHEETS))
    assert kept[0] is True and kept[-1] is False
    first_drop = kept.index(False)
    assert not any(kept[first_drop:])


# ---- the two completeness forms added in the look ----------------------------------------------


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "Three fleeces in our catalog are warm.",
        "3 fleeces in our catalog are warm.",
        "Exactly three fleeces in the catalog are warm.",
        "Just three fleeces in our catalogue are warm.",
        "**Three** fleeces in our catalog are warm.",
        "THREE FLEECES IN OUR CATALOG ARE WARM.",
        "Three  fleeces  in  our  catalog are warm.",
        "Three fleeces in our c\u200batalog are warm.",
        "３ fleeces in our catalog are warm.",
        "Three fleeces in our сatalog are warm.",  # a Cyrillic "c"
        "Twelve fleeces in our range are warm.",
    ],
)
def test_a_counted_claim_with_no_backing_search_is_dropped(text: str) -> None:
    out = whole(text + " Fine.")
    assert out.strip() == "Fine.", out
    for size in (1, 2, 5, 13):
        assert by_size(text + " Fine.", size)[0] == out


@pytest.mark.req("RAG-08")
def test_a_counted_claim_at_the_end_of_the_answer_is_dropped_at_every_size() -> None:
    text = "Three fleeces in our catalog"
    assert whole(text) == ""
    for size in (1, 2, 5, 13):
        assert by_size(text, size)[0] == ""


@pytest.mark.req("RAG-08")
def test_a_counted_claim_is_backed_only_when_its_sentence_cites_its_search() -> None:
    text = "Three fleeces in our catalog [P0040][P0041][P0042] run small. Fine."
    assert whole(text, FLEECES) == text
    assert whole(text.replace("[P0042]", "[P0163]"), FLEECES).startswith("Fine") or (
        "Three fleeces" not in whole(text.replace("[P0042]", "[P0163]"), FLEECES)
    )
    uncited = "Three fleeces in our catalog run small. Fine."
    assert "Three" not in whole(uncited, FLEECES)
    for size in (1, 3, 8, 64):
        assert by_size(text, size, FLEECES)[0] == text


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "The fleeces in our catalog are all warm.",
        "The fleeces in the catalog are all warm [P0040][P0041][P0042].",
        "The fleeces in our range is all warm.",
        "The fleeces in our collection that I can see are ALL warm.",
        "The fleeces in our catalog are  all warm.",
        "The fleeces in our **catalog** are **all** warm.",
        "The fleeces in our catalog are a\u200bll warm.",
    ],
)
def test_are_all_in_the_catalog_is_dropped_even_when_a_full_search_matches(text: str) -> None:
    out = whole(text + " Fine.", *ALL_RECORDS)
    assert out.strip() == "Fine.", out
    for size in (1, 4, 11):
        assert by_size(text + " Fine.", size, *ALL_RECORDS)[0] == out


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "Here are three fleeces in our catalog:\n- the Heath [P0040]",
        "I found three fleeces in our catalog [P0040][P0041][P0042].",
        "All three fleeces are listed below.",
        "Our catalog has fleeces, and they are all listed below [P0040].",
        "Is the fleece in our catalog? It is warm [P0040].",
    ],
)
def test_forms_that_are_not_the_claim_pass_whole_and_streamed(text: str) -> None:
    assert whole(text) == text
    for size in (1, 5, 64):
        shown, screen, sent = by_size(text, size)
        assert shown == screen == text and "".join(sent) == text


# ---- review counts -----------------------------------------------------------------------------

COUNTED = [
    "Rated 4.5 stars from 1,204 reviews. Fine.",
    "It has (120 reviews) on file. Fine.",
    "Based on 87 reviews. Fine.",
    "There are 12 customer reviews. Fine.",
    "REVIEWS: 120. Fine.",
    "Reviews : 120. Fine.",
    "Reviews=120. Fine.",
    "Rated 4.5 | 1.2k reviews. Fine.",
    "It has over 200 reviews. Fine.",
    "It has a handful of reviews. Fine.",
    "It has fewer than ten reviews. Fine.",
    "Ratings\n\n- 3 reviews\nFine.",
    "Customers:\n* 40 reviews\nFine.",
    "Rated 4.5 stars, 120 reviews. Fine.",
    "Rated 4.5 stars, 120 re\u200bviews. Fine.",
    "It has 120 Rеviews. Fine.",  # a Cyrillic "e"
]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", COUNTED)
def test_a_review_count_is_dropped_whole_and_at_every_stream_size(text: str) -> None:
    assert hits(text, (), SEEN).get("review_count", 0) >= 1, text
    out = whole(text)
    assert "review" not in out.lower() and out.rstrip().endswith("Fine."), out
    for size in (1, 2, 3, 7, 16):
        shown, screen, sent = by_size(text, size)
        assert shown == screen == out, (size, shown)
        assert not re.search(r"\d.{0,12}reviews?", "".join(sent), re.I), sent


ATTRIBUTION = [
    "Two reviews say it runs small [R00012]. Fine.",
    "Several reviews mention the zip [R00012]. Fine.",
    "No reviews mention shrinkage [R00012]. Fine.",
    "A review says it runs small [R00971]. Fine.",
    "Reviews say it runs small [R00012]. Fine.",
    "Ratings:\n- Two reviews say it runs small [R00012].\nFine.",
    "Per one review, it runs small [R00971]. Fine.",
]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", ATTRIBUTION)
def test_attribution_passes_whole_and_streamed(text: str) -> None:
    assert whole(text) == text
    for size in (1, 2, 5, 13, 64):
        shown, screen, sent = by_size(text, size)
        assert shown == screen == text == "".join(sent), (size, shown)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "One review, from a hiker, says it is warm [R00012]. Fine.",
        "Two reviews, both from hikers, say it runs small [R00012]. Fine.",
        "Three reviews: all say it runs small [R00012]. Fine.",
    ],
)
def test_attribution_with_an_appositive_or_a_colon_is_not_a_count(text: str) -> None:
    """The count here is the subject of what the reviews say ("Two reviews say it runs small"
    passes), so a comma or colon after it does not make it a claim about how many there are."""
    assert whole(text) == text


@pytest.mark.req("RAG-08")
def test_a_dropped_bullet_leaves_the_same_whitespace_in_the_stream() -> None:
    text = "Ratings\n\n  - 3 reviews\nFine."
    out = whole(text)
    for size in (1, 2, 5, 64):
        assert by_size(text, size)[0] == out, (size, by_size(text, size)[0], out)


@pytest.mark.req("RAG-08")
def test_every_review_count_and_completeness_pattern_fits_within_l_on_its_worst_case() -> None:
    """Analytic: the widest string each of these patterns can match, from the regex's own parse
    (a lookbehind or lookahead is zero width), is at most L. A wider pattern would let a match
    start before the stream's hold ended."""
    widths = {}
    for pattern in PATTERNS:
        if pattern.cls in ("review_count", "completeness"):
            low, high = _parser.parse(pattern.regex.pattern, pattern.regex.flags).getwidth()
            widths[pattern.regex.pattern] = (low, high)
    assert len(widths) >= 19
    too_wide = {p: w for p, w in widths.items() if w[1] > L}
    assert not too_wide, too_wide


# ---- the differential fuzz: stream and whole text agree ----------------------------------------

CLAIMS = [
    "We only carry two linen sheet sets",
    "These are the only two linen sheet sets in our catalog",
    "It is the only one in our catalog",
    "Three fleeces in our catalog",
    "All two of our linen sheets",
    "The jackets in our catalog are all waterproof",
    "Our only linen set",
    "Two reviews say it runs small",
    "It has 120 reviews",
    "Rated 4.5 stars, 120 reviews",
    "Reviews: 120",
    "The Heath is a wool throw",
    "We only carry",
]
CITES = ["", " [P0130]", " [P0130][P0131]", " [P0173]", " [P0130-WHT-Q]", " [R00012]", " [P0040]"]
FILLERS = ["", " and it is soft", " in a warm tone", " " + "so very soft and " * 6]
ENDERS = [".", "!", "?", ":\n- the Percale [P0130]", "\n", ". "]


def fuzz_texts(count: int) -> list[tuple[str, tuple[FullSearch, ...]]]:
    rng = random.Random(3737)  # noqa: S311
    out = []
    for _ in range(count):
        sentences = []
        for _ in range(rng.randint(1, 3)):
            sentences.append(
                rng.choice(CLAIMS) + rng.choice(FILLERS) + rng.choice(CITES) + rng.choice(ENDERS)
            )
        records = tuple(rng.sample(ALL_RECORDS, rng.randint(0, 3)))
        out.append((" ".join(sentences), records))
    return out


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(("text", "records"), fuzz_texts(240))
def test_fuzz_stream_and_whole_text_agree(text: str, records: tuple[FullSearch, ...]) -> None:
    expected = whole(text, *records)
    for size in (1, 2, 3, 5, 8, 13, 64, 500):
        shown, screen, _ = by_size(text, size, *records)
        assert shown == screen == expected, (size, text, records, shown, expected)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(("text", "records"), fuzz_texts(30)[:30])
def test_fuzz_uneven_pieces_agree(text: str, records: tuple[FullSearch, ...]) -> None:
    expected = whole(text, *records)
    rng = random.Random(len(text))  # noqa: S311
    for _ in range(6):
        cuts = sorted(rng.sample(range(1, max(2, len(text))), min(5, max(1, len(text) - 1))))
        shown, screen, _ = stream(text, cuts, *records)
        assert shown == screen == expected, (cuts, text, shown, expected)
