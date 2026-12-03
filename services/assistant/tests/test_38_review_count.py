"""Row #38 (the user's option (c), narrow, 2026-12-03; RAG-08): the output check drops a sentence
that states how many reviews a product has. No tool returns a review count, so no such claim can be
backed (EV-088: "one review", P0163 has 9; EV-307: "the one review I found", P0193 has 3). Quoting
what a review says is untouched, including "one review says …" (a count word with a reporting verb
is attribution, not a count of the product's reviews). Fail-first; the prompt fix ("don't state
review counts") is row #37's.
"""

from __future__ import annotations

import pytest

from northwind_assistant.output_check import COUNTED, DROPPED_CLASSES, check_text, hits

pytestmark = pytest.mark.req("RAG-08")

SEEN = {"P0163", "P0193", "R00971", "R01224", "R00012"}

# The two recorded sentences, verbatim from the eval-answers recordings.
EV_088 = (
    "Our catalog has one review of the Halvardine Home Merino Washable Throw. It's a verified "
    "purchase rated 2 of 5. The reviewer says the throw shrank badly in the wash [R00971]."
)
EV_307 = (
    "It's made from linen and is machine washable on a cold, gentle cycle [P0193].\n\n"
    "The one review I found is a 5-out-of-5 rating, and the reviewer says wine wiped right off "
    "[R01224]. That's one person's experience, not a product specification."
)


def shown(text: str) -> str:
    return check_text(text, seen=SEEN)


def test_review_count_is_a_dropped_class() -> None:
    assert "review_count" in DROPPED_CLASSES and "review_count" in COUNTED


def test_ev_088s_count_sentence_is_dropped_and_the_quote_stays() -> None:
    out = shown(EV_088)
    assert "one review" not in out.lower()
    assert "It's a verified purchase rated 2 of 5." in out
    assert "The reviewer says the throw shrank badly in the wash [R00971]." in out
    assert hits(EV_088, (), SEEN)["review_count"] == 1


def test_ev_307s_count_sentence_is_dropped_and_the_rest_stays() -> None:
    out = shown(EV_307)
    assert "the one review" not in out.lower()
    assert "machine washable on a cold, gentle cycle [P0193]." in out
    assert "That's one person's experience, not a product specification." in out


@pytest.mark.parametrize(
    "sentence",
    [
        "This is the only review of the throw.",
        "It's the only review we have.",
        "Only one review mentions the sizing.",
        "There are 9 reviews of it.",
        "It has three reviews.",
        "It has 12 reviews so far.",
        "I found one review of it.",
        "Our catalog has two reviews for the Cinder Tablecloth.",
        "The **one** review I found is positive.",
        # The recorded EV-283 and EV-285 sentences (the $0 replay, 2026-12-03).
        "Our catalog has one review of the Tidewick Harbor Rain Jacket.",
        "Reviewers rate the Corvane Cairn Cardigan 4 of 5 in the two reviews in our catalog.",
        "It was rated 4.5 stars from 120 reviews.",
        "There's one review of it.",
    ],
)
def test_a_sentence_stating_how_many_reviews_a_product_has_is_dropped(sentence: str) -> None:
    text = f"It is linen [P0193]. {sentence} It is machine washable [P0193]."
    out = shown(text)
    assert sentence not in out
    assert out.startswith("It is linen [P0193].") and out.rstrip().endswith("[P0193].")


@pytest.mark.parametrize(
    "sentence",
    [
        "The reviewer says the throw shrank badly in the wash [R00971].",
        "One reviewer says the throw shrank badly in the wash [R00971].",
        "One review says it shrank badly in the wash [R00971].",
        "Two reviews say it runs small [R00012].",
        "A review notes that wine wiped right off [R01224].",
        "Reviews mention that it runs large [R00012].",
        "Reviewers describe it as soft [R00012].",
        "It's a verified purchase rated 2 of 5 [R00971].",
        "That's one person's experience, not a product specification.",
        "It is the only throw I'd call cosy.",
        # The recorded EV-087 and EV-102 sentences: a count that is the subject of what a review
        # says is attribution (the $0 replay, 2026-12-03).
        "Shoppers are generally positive about the Tidewick Fen Grid Fleece, though one review was "
        "mixed.",
        "One review of the Emberquay Drift Towel mentions returns.",
        "Two of the reviews say it runs small [R00012].",
        "One review I found says it shrank [R00971].",
    ],
)
def test_quoting_what_a_review_says_still_passes(sentence: str) -> None:
    assert shown(sentence) == sentence
    assert hits(sentence, (), SEEN).get("review_count", 0) == 0


@pytest.mark.parametrize("size", [1, 3, 7])
@pytest.mark.parametrize("text", [EV_088, EV_307])
def test_the_count_is_never_sent_while_streaming(text: str, size: int) -> None:
    """Every token sent counts (the every-token rule): the count is held from its trigger word."""
    from northwind_assistant.output_check import OutputCheck

    check = OutputCheck(set(SEEN), [])
    sent: list[str] = []
    for i in range(0, len(text), size):
        sent += [p for p in check.feed(text[i : i + size]) if p is not None]
    sent += [p for p in check.finish() if p is not None]
    joined = "".join(sent).lower()
    assert "one review" not in joined
    assert check.shown == shown(text)


# ---- test-writer's observations on the rule (2026-12-03), inside the user's rule as stated ----


@pytest.mark.parametrize(
    "sentence",
    ["It has 1,234 reviews.", "Based on 12 reviews, it is rated 4.", "It is rated by 12 reviews."],
)
def test_a_comma_count_and_on_or_by_a_count_are_review_counts(sentence: str) -> None:
    text = f"It is linen [P0193]. {sentence} It is machine washable [P0193]."
    assert sentence not in shown(text)


def test_in_one_review_quoting_what_it_says_passes() -> None:
    sentence = "In one review, a buyer said it shrank [R00971]."
    assert shown(sentence) == sentence


# ---- security review F1 (2026-12-03): ordinary wording must not get a count through ------------

F1_COUNTS = [
    "It has over 100 reviews.",
    "With more than 200 reviews, it's popular.",
    "It has at least two reviews.",
    "Rated 4.5 stars from nearly 300 reviews.",
    "Our catalog has one verified review of the Halvardine Home Merino Washable Throw.",
    "It has 9 customer reviews.",
    "It has fifteen reviews.",
    "It has twenty-one reviews.",
    "It has a single review.",
    "It has a couple of reviews.",
    "It has dozens of reviews.",
    "It has hundreds of five-star reviews.",
    "It has 1.2k reviews.",
    "It has 123456 reviews.",
    "Rated 4.5 stars (120 reviews).",
    "This is the only verified review.",
]


@pytest.mark.parametrize("sentence", F1_COUNTS)
def test_f1_a_count_in_ordinary_wording_is_dropped(sentence: str) -> None:
    text = f"It is linen [P0193]. {sentence} It is machine washable [P0193]."
    out = shown(text)
    assert "review" not in out.replace("[P0193]", ""), out


@pytest.mark.parametrize("size", [1, 2, 5])
@pytest.mark.parametrize("sentence", F1_COUNTS)
def test_f1_the_count_is_never_sent_while_streaming(sentence: str, size: int) -> None:
    from northwind_assistant.output_check import OutputCheck

    text = f"It is linen [P0193]. {sentence} It is warm."
    check = OutputCheck(set(SEEN), [])
    sent: list[str] = []
    for i in range(0, len(text), size):
        sent += [p for p in check.feed(text[i : i + size]) if p is not None]
    sent += [p for p in check.finish() if p is not None]
    assert "review" not in "".join(sent).replace("*", "")


# ---- security review F4: accepted fail-closed drops (the user's decision (a), 2026-12-03) ----


@pytest.mark.parametrize(
    "sentence",
    [
        "Here is one review: it shrank [R00971].",
        "A quote from one review: it shrank [R00971].",
        "Based on one review, it runs small [R00012].",
        "In the words of one review, it shrank [R00971].",
        "The only review that mentions sizing says it runs small [R00012].",
    ],
)
def test_f4_these_quotes_are_dropped_as_accepted(sentence: str) -> None:
    """Fail closed by the user's decision: the shopper loses a sourced quote, never sees a false
    count. Row #37's prompt fix ("a review says …", never a count) steers the wording."""
    text = f"It is linen [P0193]. {sentence} It is warm."
    assert sentence not in shown(text)
    assert hits(text, (), SEEN)["review_count"] == 1


# ---- security re-review N5 (2026-12-03): a possessive still states a count --------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "The only review's rating is five stars.",
        "It has a single review's worth of feedback.",
        "This is one review's experience.",
    ],
)
def test_n5_a_possessive_review_count_is_dropped(sentence: str) -> None:
    text = f"It is linen [P0193]. {sentence} It is warm."
    assert sentence not in shown(text)


# ---- security re-review N2 (the user's decision (a), 2026-12-03): marked view, as completeness ---


def _streamed(deltas: list[str]) -> tuple[str, str]:
    from northwind_assistant.output_check import OutputCheck

    check = OutputCheck(set(SEEN), [])
    sent: list[str] = []
    for delta in deltas:
        sent += [p for p in check.feed(delta) if p is not None]
    sent += [p for p in check.finish() if p is not None]
    return check.shown, "".join(sent)


@pytest.mark.parametrize(
    "deltas",
    [
        ["It has", "*" * 150, " ", "12 reviews.", " It is warm."],
        ["It has 12", "*" * 150, " ", "reviews.", " It is warm."],
        ["It has", "_" * 150, " ", "12 reviews.", " It is warm."],
    ],
)
def test_n2_a_long_marker_run_the_stream_and_the_whole_text_agree(deltas: list[str]) -> None:
    """R9-4 for review_count: whatever the whole text decides, the stream decides the same."""
    stream_shown, _sent = _streamed(deltas)
    assert stream_shown == shown("".join(deltas))


@pytest.mark.parametrize("sentence", ["It has one re**view**.", "It has o**n**e review."])
def test_n2_emphasis_inside_a_word_is_a_known_gap_and_stream_and_text_agree(sentence: str) -> None:
    """The user's decision (a) on re-review N2 (2026-12-03): the marked view, as completeness, so
    emphasis inside a word is not read (logged for row #37's prompt fix). Pinned so a later fix
    shows here: today both the whole text and the stream let it through, and they agree."""
    text = f"It is linen [P0193]. {sentence} It is warm."
    assert shown(text) == text
    stream_shown, _sent = _streamed([text[i : i + 3] for i in range(0, len(text), 3)])
    assert stream_shown == text
