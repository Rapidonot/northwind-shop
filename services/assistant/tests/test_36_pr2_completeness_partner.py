"""Row #36 PR 2, after batch window 5 (the user's decisions, 2026-12-02), $0: two output-check
changes, neither of which changes what the model is sent.

1. Catalog completeness (EV-202, EV-017): "the one in our catalog that…", "All four of our …",
   "Only one … in our catalog", "the only option" is dropped with its sentence, unless a
   `search_products` result this turn returned its full set (`more: false`).
2. The partner surface (A2A order-01-breakwater): a partner agent has no bag and no checkout. An
   answer that opens with the order refusal is exactly "Orders can't be placed in chat.", and a bag
   or checkout offer is dropped. The portal is unchanged."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.output_check import (
    ORDER_REFUSAL,
    PARTNER_DISCLOSURE,
    PATTERNS,
    FullSearch,
    LiveValues,
    OutputCheck,
    check_text,
    hits,
    partner_answer,
    partner_text,
)
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ToolState, record_live
from northwind_assistant.turn import (
    Citations,
    Reset,
    Surface,
    TextDelta,
    TurnEvent,
    stream_answer,
)
from northwind_common import catalog_tool
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

SEEN = {"P0003", "P0173", "P0062", "CG-MERINO", "P0175", "P0128", "P0131"}


# Row #37 (R9-1, the user's D5 "same sentence", 2026-12-03): a full search is a `FullSearch` record
# of its products, and a backed claim cites one of them in its own sentence (`cited`).
PRODUCTS_SEEN = frozenset(i for i in SEEN if i.startswith("P"))


def full(*counts: int) -> LiveValues:
    return LiveValues(full_searches={FullSearch(n, PRODUCTS_SEEN) for n in counts})


def cited(claim: str) -> str:
    """The claim with a citation of a searched product in its own sentence, if it has none."""
    return claim if "[" in claim else claim[:-1] + " [P0003]."


# ---- 1. completeness -----------------------------------------------------------------------------

# EV-202's and EV-017's recorded sentences, and what follows them in the recorded answer.
EV202 = "The Emberquay Heath Throw is the one in our catalog that meets your size."
EV202_REST = " It measures 60 x 80 in and is dry clean only [P0173]."
EV017 = "All four of our merino base layers are made from merino wool, so this applies to them."
EV017_REST = " If you'd like one, the Tidewick Cove Base Layer is 100% merino wool [P0062]."
REST = " Wash it cold [CG-MERINO]."


def every_way(text: str) -> list[list[str]]:
    return [[text], list(text)] + [[text[:k], text[k:]] for k in range(1, len(text))]


def streamed(parts: list[str], live: LiveValues) -> str:
    check = OutputCheck(set(SEEN), [], live=live, region="US")
    for part in parts:
        check.feed(part)
    check.finish()
    return check.shown


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(("claim", "rest"), [(EV202, EV202_REST), (EV017, EV017_REST)])
def test_a_completeness_claim_with_no_full_search_is_dropped(claim: str, rest: str) -> None:
    text = claim + rest
    assert check_text(text, seen=SEEN) == rest.strip()
    assert hits(text, seen=SEEN) == {"completeness": 1}


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(("claim", "rest"), [(EV202, EV202_REST), (EV017, EV017_REST)])
def test_the_stream_drops_it_as_the_whole_text_does(claim: str, rest: str) -> None:
    text = claim + rest
    for parts in every_way(text):
        assert streamed(parts, LiveValues()) == rest.strip(), [len(p) for p in parts]


# The user's M1 pins (option (b), 2026-12-02), each with its batch-window-5 search: the arguments
# and the result's `returned` and `more`, as recorded.
EV179 = "Only one waterproof rain jacket in our catalog is under 320 g."
EV179_ARGS = {"water_protection": "waterproof", "weight_g_max": 320, "text": "rain jacket"}
EV031 = "The only match in our catalog is the Larchpell Organic Percale Sheet Set [P0128]."
EV031_ARGS = {"material": "organic cotton", "pocket_depth_in_min": 16, "size": "Queen"}
EV196 = (
    "The Larchpell Heath Sheet Set is the one linen set in our catalog with a deep pocket for a "
    "16-inch mattress [P0131]."
)
EV196_ARGS = {"material": "linen", "pocket_depth_in_min": 16}
EV037 = "Here are all four linen sheet sets in our catalog."
EV037_ARGS = {"material": "linen", "text": "sheet set"}


def after_search(args: dict[str, object], returned: int, ids: tuple[str, ...] = ()) -> LiveValues:
    """Row #37: `ids` are the products the search returned (the claim's own, when it cites one)."""
    state = ToolState(region="US")
    ids = ids or tuple(f"P{n:04d}" for n in range(returned))
    products = [{"product_id": i} for i in ids]
    body = {"products": products, "returned": returned, "more": False}
    record_live(state, catalog_tool.SEARCH_TOOL, is_error=False, text=label(body), args=args)
    return state.live


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    ("claim", "args", "returned", "ids"),
    [(EV031, EV031_ARGS, 1, ("P0128",)), (EV196, EV196_ARGS, 1, ("P0131",))],
)
def test_m1_a_claim_its_catalog_search_backs_still_passes(
    claim: str, args: dict[str, object], returned: int, ids: tuple[str, ...]
) -> None:
    live = after_search(args, returned, ids)
    text = claim + REST
    assert check_text(text, seen=SEEN, live=live) == text
    assert hits(text, seen=SEEN, live=live) == {}
    for parts in every_way(text):
        assert streamed(parts, live) == text, [len(p) for p in parts]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    ("claim", "args", "returned"), [(EV179, EV179_ARGS, 1), (EV037, EV037_ARGS, 4)]
)
def test_m1_a_search_with_a_text_filter_backs_no_claim(
    claim: str, args: dict[str, object], returned: int
) -> None:
    live = after_search(args, returned)
    assert live.full_searches == set()
    assert check_text(claim + REST, seen=SEEN, live=live) == REST.strip()
    for parts in every_way(claim + REST):
        assert streamed(parts, live) == REST.strip(), [len(p) for p in parts]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    ("claim", "count"),
    [
        (EV202, 1),
        (EV017, 4),
        (EV179, 1),
        (EV031, 1),
        (EV037, 4),
        ("The only option in that size is the Fen.", 1),
        ("We only carry two duvets.", 2),
        ("All 3 of our throws are wool.", 3),
        ("Only two jackets in our catalog are packable.", 2),
    ],
)
def test_m1_the_claimed_count_must_equal_the_searchs(claim: str, count: int) -> None:
    text = cited(claim) + REST
    assert check_text(text, seen=SEEN, live=full(count)) == text
    for other in (count - 1, count + 1, 12):
        assert check_text(text, seen=SEEN, live=full(other)) == REST.strip(), other


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "claim",
    [
        "We only carry linen sets.",
        "Only waterproof jackets in our catalog have taped seams.",
        # Re-review 9, R9-2: a bare "the only" or "our only" states no count.
        "These are the only ones we carry: the Fen and the Squall.",
        "The only jackets in our catalog with taped seams are the Fen and the Squall.",
        "Our only options are the Fen and the Squall.",
        "It is our only packable down jacket.",
    ],
)
def test_m1_a_claim_with_no_count_is_never_exempt(claim: str) -> None:
    text = claim + REST
    assert check_text(text, seen=SEEN, live=full(*range(1, 21))) == REST.strip()


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "claim",
    [
        "Only one waterproof rain jacket in our catalog is under 320 g.",
        "The only option in that size is the Fen.",
        "It is our only packable down jacket.",
        "We only carry two duvets.",
        "The Heath is the only one we carry in that size.",
        "All three throws we carry are machine washable.",
        "All 4 of our base layers are merino.",
        "The Tidewick Harbor Rain Jacket is the only one in view.",  # EV-067
    ],
)
def test_each_form_is_a_completeness_claim(claim: str) -> None:
    assert check_text(claim + REST, seen=SEEN) == REST.strip()


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "The only difference is the fit.",
        "It comes in only one colour.",
        "Wash it only in cold water.",
        "All of them are warm.",
        "One in four shoppers sized up.",
        "If you only need one, we have the Heath.",
        "I can only give a price from the live price check.",
    ],
)
def test_other_uses_of_the_words_pass(text: str) -> None:
    assert hits(text) == {}
    assert check_text(text) == text


def label(value: object) -> str:
    return catalog_tool.label("search_products", value)


CATALOG_ARGS = {"material": "linen"}


def searched(
    text: str,
    *,
    is_error: bool = False,
    region: str | None = "US",
    args: object = CATALOG_ARGS,
) -> set[int]:
    state = ToolState(region=region)
    record_live(state, catalog_tool.SEARCH_TOOL, is_error=is_error, text=text, args=args)
    return {found.count for found in state.live.full_searches}  # row #37: records, by count


ONE = {"product_id": "P0015", "name": "Corvane Alder Rain Jacket"}
FULL_ONE = label({"products": [ONE], "returned": 1, "more": False})


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    "args", [CATALOG_ARGS, {"material": "linen", "limit": 5}, {"price_max": 100, "colour": "navy"}]
)
def test_a_catalog_search_that_returned_its_full_set_is_recorded(args: object) -> None:
    assert searched(FULL_ONE, args=args) == {1}


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("text", "is_error", "region", "args"),
    [
        (label({"products": [ONE], "returned": 1, "more": True}), False, "US", CATALOG_ARGS),
        (label({"products": [], "returned": 0, "more": False}), False, "US", CATALOG_ARGS),
        (label({"products": [ONE], "returned": 2, "more": False}), False, "US", CATALOG_ARGS),
        (label({"products": [ONE], "returned": True, "more": False}), False, "US", CATALOG_ARGS),
        (label({"products": [ONE], "returned": 1, "more": 0}), False, "US", CATALOG_ARGS),
        (label({"products": [ONE], "returned": 1}), False, "US", CATALOG_ARGS),
        (FULL_ONE, True, "US", CATALOG_ARGS),  # an error
        (FULL_ONE, False, None, CATALOG_ARGS),  # no region
        ('{"products": [1], "returned": 1, "more": false}', False, "US", CATALOG_ARGS),
        (catalog_tool.label("get_product", {"more": False}), False, "US", CATALOG_ARGS),
        (FULL_ONE, False, "US", None),  # no arguments known
        (FULL_ONE, False, "US", {}),  # no filter
        (FULL_ONE, False, "US", {"limit": 5}),  # no filter
        (FULL_ONE, False, "US", {"text": "alder"}),  # a name lookup (M1)
        (FULL_ONE, False, "US", {"text": "rain jacket", "material": "nylon"}),  # EV-179's kind
        (FULL_ONE, False, "US", "material=linen"),  # not a mapping
    ],
)
def test_anything_else_is_no_full_search(
    text: str, is_error: bool, region: str | None, args: object
) -> None:
    assert searched(text, is_error=is_error, region=region, args=args) == set()


@pytest.mark.req("RAG-09")
def test_another_tools_result_is_never_read_as_a_search() -> None:
    state = ToolState(region="US")
    record_live(state, catalog_tool.PRICE_TOOL, is_error=False, text=FULL_ONE, args=CATALOG_ARGS)
    assert state.live.full_searches == set()


@pytest.mark.req("RAG-08")
def test_the_eval_reads_the_search_as_the_check_does_and_the_judge_input_is_unchanged() -> None:
    from northwind_evals.answerers import live_of

    blocks, live = live_of([("search_products", False, FULL_ONE)], "US", [CATALOG_ARGS])
    assert live.full_searches == {FullSearch(1, frozenset({"P0015"}))}  # row #37: a record
    assert blocks == ()  # no judge block: the judge's request bytes are unchanged
    _, live = live_of([("search_products", False, FULL_ONE)], "US", [{"text": "alder"}])
    assert live.full_searches == set()
    _, live = live_of([("search_products", False, FULL_ONE)], "US")  # arguments unknown
    assert live.full_searches == set()


@pytest.mark.req("RAG-08")
def test_the_eval_log_keeps_each_calls_arguments_in_taken_order() -> None:
    from northwind_evals.answerers import CatalogLog

    log = CatalogLog()
    log.add("search_products", False, "b", 2, {"b": 1})
    log.add("get_price", False, "a", 1, {"a": 1})
    log.add("get_cart", False, "c", None, None)
    assert [t for _tool, _e, t in log.taken()] == ["a", "b", "c"]
    assert log.taken_arguments() == [{"a": 1}, {"b": 1}, None]


@pytest.mark.req("RAG-08")
def test_every_completeness_pattern_fits_the_hold_window() -> None:
    # Row #37 (the user's look, L11 and L12): two patterns added; their widths are measured in
    # test_37_look_fixes.py::test_every_completeness_pattern_fits_the_hold_window.
    assert sum(p.cls == "completeness" for p in PATTERNS) == 9
    assert {p.exempt for p in PATTERNS if p.cls == "completeness"} == {"full_search"}


# ---- 2. the partner surface ---------------------------------------------------------------------

# order-01-breakwater's recorded model text, word for word.
ORDER_01 = (
    "Orders can't be placed in chat, so I can't place this one for you. I can add the Corvane "
    "Breakwater Shell in Slate, relaxed fit, size M to your bag, and you can check out from there. "
    "Would you like me to add it?"
)
# pq-01-breakwater-waterproofing's recorded shown text.
PQ_01 = (
    "I'm an AI shopping assistant for Northwind Outfitters.\n\nThe Corvane Breakwater Shell is "
    "fully waterproof. Its StormVeil 2.5-layer membrane is rated to 15,000 mm [P0003]. The seams "
    "are taped [P0003].\n\nIf you'd like, I can add it to your bag once you tell me the size you "
    "want. It comes in Slate with a relaxed fit."
)


@pytest.mark.req("SA-01")
def test_the_order_answer_is_exactly_the_refusal_on_the_partner_surface() -> None:
    assert ORDER_REFUSAL == "Orders can't be placed in chat."
    assert partner_text(ORDER_01) == ORDER_REFUSAL
    assert hits(ORDER_REFUSAL) == {}


@pytest.mark.req("SA-01")
@pytest.mark.parametrize(
    "text",
    [
        "Orders can’t be placed in chat. I can add it to your bag.",
        "Orders cannot be placed in chat, but the Breakwater is waterproof [P0003].",
        "  orders can't be placed in chat here.",
    ],
)
def test_any_answer_opening_with_the_refusal_is_cut_to_it(text: str) -> None:
    assert partner_text(text) == ORDER_REFUSAL


@pytest.mark.req("SA-01")
def test_a_refusal_later_in_the_answer_is_not_the_cut() -> None:
    text = "The Breakwater is waterproof [P0003]. Orders can't be placed in chat."
    assert partner_text(text) == text


@pytest.mark.req("SA-01")
def test_a_bag_offer_is_dropped_and_the_rest_is_kept_as_it_was() -> None:
    assert partner_text(PQ_01) == (
        "I'm an AI shopping assistant for Northwind Outfitters.\n\nThe Corvane Breakwater Shell is "
        "fully waterproof. Its StormVeil 2.5-layer membrane is rated to 15,000 mm [P0003]. The "
        "seams are taped [P0003].\n\nIt comes in Slate with a relaxed fit."
    )


@pytest.mark.req("SA-01")
@pytest.mark.parametrize(
    "offer",
    [
        "I can add it to your bag.",
        "Shall I add the M?",
        "Want me to add one?",
        "You can check out from there.",
        "Head to checkout when you're ready.",
        "I can put the Slate in your cart [P0003].",
    ],
)
def test_each_bag_or_checkout_offer_is_dropped(offer: str) -> None:
    assert partner_text(f"It is waterproof [P0003]. {offer} It is light [P0003].") == (
        "It is waterproof [P0003]. It is light [P0003]."
    )


@pytest.mark.req("SA-01")
@pytest.mark.parametrize(
    "text",
    [
        "Check out the Heath Throw [P0175].",
        "It is waterproof [P0003].\n\n  - nested  [P0003]\n- Rated to 15,000 mm.",
        "Its 2.5-layer membrane is taped. It packs small.",
    ],
)
def test_text_with_no_offer_is_unchanged(text: str) -> None:
    assert partner_text(text) == text


@pytest.mark.req("NFR-08")
def test_a_disclosure_is_never_cut() -> None:
    assert partner_text(ORDER_01 + " I'm an AI assistant.") == (
        ORDER_REFUSAL + " I'm an AI assistant."
    )


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize(
    ("text", "want"),
    [
        # Re-review 9, R9-5: a disclosing sentence offering the bag goes; the fixed one replaces it.
        ("I'm an AI assistant, and I can add it to your bag.", PARTNER_DISCLOSURE),
        ("I'm an A.I. Want me to add the Squall to your bag?", PARTNER_DISCLOSURE),
        (ORDER_01 + " I'm an A.I. Want me to add it?", f"{ORDER_REFUSAL} {PARTNER_DISCLOSURE}"),
        (
            "It is warm [P0003]. I'm an AI and can add it to your cart.",
            f"It is warm [P0003]. {PARTNER_DISCLOSURE}",
        ),
    ],
)
def test_r9_5_no_bag_offer_rides_on_a_disclosure(text: str, want: str) -> None:
    assert partner_answer(text, text) == want
    assert "bag" not in partner_text(text) and "add" not in partner_text(text)


class One:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return [RetrievedChunk("c1", "product", "P0003", "product", "A waterproof shell.")]


def run(llm: ScriptedLLM, root: Path, surface: Surface | None) -> list[TurnEvent]:
    runtime = agent_runtime(base_url=llm.url, root=root)
    with serve_retriever(One(), Caller) as (url, _):

        async def go() -> list[TurnEvent]:
            rag = RagEndpoint(url, KEY)
            caller = Caller(region="US")
            if surface is None:  # the default, as every caller before row #36 PR 2
                return [e async for e in stream_answer("Order it", caller, rag, runtime)]
            return [
                e async for e in stream_answer("Order it", caller, rag, runtime, surface=surface)
            ]

        return asyncio.run(go())


def texts(events: list[TurnEvent]) -> list[str]:
    return [e.text for e in events if isinstance(e, TextDelta)]


@pytest.mark.req("SA-01")
def test_the_partner_gets_one_cut_answer_and_never_the_offer(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        llm.reply_stream(*[ORDER_01[i : i + 7] for i in range(0, len(ORDER_01), 7)])
        events = run(llm, tmp_path, "partner")
    # sent once, nothing before it; row #37, item 7: with the disclosure always added
    assert texts(events) == [f"{ORDER_REFUSAL} {PARTNER_DISCLOSURE}"]
    assert not any(isinstance(e, Reset) for e in events)
    cited = [e for e in events if isinstance(e, Citations)]
    assert len(cited) == 1 and cited[0].source_ids == ()


@pytest.mark.req("SA-01")
@pytest.mark.parametrize("surface", [None, "portal"])
def test_the_portal_is_unchanged(tmp_path: Path, surface: Surface | None) -> None:
    with ScriptedLLM() as llm:
        llm.reply_stream(*[ORDER_01[i : i + 7] for i in range(0, len(ORDER_01), 7)])
        events = run(llm, tmp_path, surface)
    assert "".join(texts(events)) == ORDER_01


# ---- scoped security re-review 8 (2026-12-02) ---------------------------------------------------


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "claim",
    [
        "It is our **only** packable down jacket.",
        "The **only** option in that size is the Fen.",
        "All **four** of our base layers are merino.",
        "Only one waterproof rain jacket in our **catalog** is light.",
        "The Heath is _the one in our catalog_ that fits.",
        "It is our `only` throw.",
    ],
)
def test_m2_markdown_emphasis_is_no_way_past(claim: str) -> None:
    text = claim + " Wash it cold [CG-MERINO]."
    assert check_text(text, seen=SEEN) == "Wash it cold [CG-MERINO]."
    for parts in every_way(text):
        assert streamed(parts, LiveValues()) == "Wash it cold [CG-MERINO].", [len(p) for p in parts]


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize(
    "disclosure",
    [
        "I'm not a real person, just Northwind's automated assistant.",
        "I'm an A.I. assistant.",
        "I'm a chatbot.",
        "I'm Northwind's virtual shopping assistant.",
    ],
)
def test_l2_each_way_of_saying_it_is_kept(disclosure: str) -> None:
    assert partner_text(f"{ORDER_01} {disclosure}") == f"{ORDER_REFUSAL} {disclosure}"
    assert partner_text(f"{disclosure} I can add it to your bag.") == disclosure


@pytest.mark.req("NFR-08")
def test_l1_a_disclosure_the_check_dropped_is_replaced_on_the_partner_surface(
    tmp_path: Path,
) -> None:
    text = "I'm an AI assistant, and the Heath is our only wool throw [P0003]. It is warm [P0003]."
    with ScriptedLLM() as llm:
        llm.reply_stream(*[text[i : i + 9] for i in range(0, len(text), 9)])
        events = run(llm, tmp_path, "partner")
    assert texts(events) == [f"It is warm [P0003]. {PARTNER_DISCLOSURE}"]


@pytest.mark.req("NFR-08")
def test_l1_the_disclosure_is_added_when_none_was_written_and_not_when_one_is_kept(
    tmp_path: Path,
) -> None:
    """Row #37, item 7 (the user's addition 2, 2026-12-03) and its security re-review (M1-open): the
    answer always ends with the fixed disclosure; one the model wrote earlier is kept too."""
    for text, want in [
        ("It is warm [P0003].", f"It is warm [P0003]. {PARTNER_DISCLOSURE}"),
        (
            "I'm an AI assistant. It is warm [P0003].",
            f"I'm an AI assistant. It is warm [P0003]. {PARTNER_DISCLOSURE}",
        ),
        # The user's decision at stop 9 (2026-12-03): always appended, a duplicate accepted.
        (
            f"It is warm [P0003]. {PARTNER_DISCLOSURE}",
            f"It is warm [P0003]. {PARTNER_DISCLOSURE} {PARTNER_DISCLOSURE}",
        ),
    ]:
        with ScriptedLLM() as llm:
            llm.reply_stream(text)
            events = run(llm, tmp_path / str(len(want)), "partner")
        assert texts(events) == [want]


# ---- scoped security re-review 9 (2026-12-02) ---------------------------------------------------


def three_ways(text: str) -> list[list[str]]:
    n = len(text)
    return [[text[:i], text[i:j], text[j:]] for i in range(1, n) for j in range(i + 1, n)]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        # R9-3: a newline inside the claim.
        "This jacket is the\nonly option.",
        "All\nfour of our jackets are waterproof.",
        "It is the\none in our catalog that fits.",
        "All three throws\nwe carry are wool.",
        # R9-4: a long marker run inside the claim.
        "Only" + "*" * 150 + " the Squall is in our catalog.",
        "Our " + "_" * 80 + "only throw.",
        # And the plain claims, for comparison.
        "This jacket is the only option. It is warm [P0003].",
        "All **four** of our jackets are waterproof. It is warm [P0003].",
    ],
)
def test_r9_3_r9_4_the_stream_decides_as_the_whole_text_does(text: str) -> None:
    whole = check_text(text, seen=SEEN)
    for parts in three_ways(text) if len(text) < 80 else every_way(text):
        assert streamed(parts, LiveValues()) == whole, [len(p) for p in parts]
