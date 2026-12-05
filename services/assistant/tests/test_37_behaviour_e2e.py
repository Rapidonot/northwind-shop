"""Row #37: the plan's recorded behaviour pins (plan "Tests"; advisor finding 1, 2026-12-03).

`make record SUITE=assistant-followups` records them in the row's one batch; they replay after
that ($0). As in `test_36_followups_e2e`, the `e2e` marker keeps them out of `make test`, the first
search is a fixed retriever and there is no understander. The assistant, its prompt and mcp-catalog
are real, so the search's word match (D2), its region filter (D3) and the cards (C3) are the real
ones.

- EV-034: a jute rug's care is never taken from the washable-wool guide (CG-WOOL-WASHABLE).
- EV-179: "waterproof rain jackets under 320 grams" finds and cites the Brindlemoor Quarry Storm
  Jacket (P0016), which has no "rain" in its name.
- EV-312: a budget and a kind of product are enough: products are suggested and cited, and the
  shopper's figure is not repeated.
- EV-194: a UK shopper is never offered the US/CA-only Tidewick Tarn Cardigan (P0109).
- C3: a list answer cites its matches, so each shows as a card.

What is checked comes from the servers where it can (which products were cited); the model's words
only for what they cannot show. Each check is tested at $0 below on a right and a wrong answer.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.catalog_client import CatalogEndpoint
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.turn import (
    Citations,
    Reset,
    TextDelta,
    TurnError,
    TurnEvent,
    stream_answer,
)
from northwind_common.llm import AgentRuntime, agent_runtime
from northwind_mcp_catalog import testing as catalog_testing
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

REPO = Path(__file__).resolve().parents[3]
US = Caller(region="US", session="0" * 31 + "a")
UK = Caller(region="UK", session="0" * 31 + "b")


@cache
def _rows(name: str) -> list[dict[str, Any]]:
    text = (REPO / "data/fixtures" / name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def product_source(product_id: str) -> RetrievedChunk:
    [p] = [r for r in _rows("products.jsonl") if r["product_id"] == product_id]
    assert p["visibility"] == "public"  # hard rule 7
    facts = ". ".join(f"{k.replace('_', ' ')}: {v}" for k, v in sorted(p["attributes"].items()))
    text = f"{p['name']}\n\nBrand: {p['brand']}. Department: {p['department']}. {facts}."
    return RetrievedChunk(f"product:{product_id}:0", "product", product_id, None, text)


def guide_source(doc_id: str) -> RetrievedChunk:
    [d] = [r for r in _rows("documents.jsonl") if r["doc_id"] == doc_id]
    assert d["visibility"] == "public"
    return RetrievedChunk(f"document:{doc_id}:0", "document", doc_id, None, d["body"])


def jute_rugs() -> list[str]:
    return [
        r["product_id"]
        for r in _rows("products.jsonl")
        if r["subcategory"] == "rug" and "jute" in str(r["attributes"].get("material", ""))
    ]


class Fixed:
    def __init__(self, chunks: Sequence[RetrievedChunk]) -> None:
        self.chunks = list(chunks)

    def search(self, query: str, caller: Caller) -> list[RetrievedChunk]:
        return list(self.chunks)


@dataclass(frozen=True)
class Turn:
    answer: str
    cited: tuple[str, ...]


def shown(events: list[TurnEvent]) -> str:
    answer = ""
    for event in events:
        if isinstance(event, Reset):
            answer = ""
        elif isinstance(event, TextDelta):
            answer += event.text
    return answer


def run(
    message: str, runtime: AgentRuntime, caller: Caller, chunks: Sequence[RetrievedChunk] = ()
) -> Turn:
    async def collect(rag: RagEndpoint, catalog: str) -> list[TurnEvent]:
        return [
            event
            async for event in stream_answer(
                message, caller, rag, runtime, CatalogEndpoint(catalog, KEY)
            )
        ]

    with (
        serve_retriever(Fixed(chunks), Caller, key=KEY) as (url, _),
        catalog_testing.running(catalog_testing.server(key=KEY)) as catalog_url,
    ):
        events = asyncio.run(collect(RagEndpoint(url, KEY), catalog_url))
    assert not [e for e in events if isinstance(e, TurnError)], events
    assert isinstance(events[-1], Citations)
    return Turn(shown(events), events[-1].source_ids)


def products(turn: Turn) -> set[str]:
    return {i[:5] for i in turn.cited if re.fullmatch(r"P\d{4}(?:-.+)?", i)}


# ---- what each pin must show ---------------------------------------------------------------------


def check_ev034(turn: Turn) -> None:
    assert "CG-WOOL-WASHABLE" not in turn.cited, turn.cited
    assert "wool" not in turn.answer.lower() or "CG-WOOL-WASHABLE" not in turn.answer, turn.answer


def check_ev179(turn: Turn) -> None:
    assert "P0016" in products(turn), turn.cited
    assert "quarry storm" in turn.answer.lower(), turn.answer


def us_prices(product_ids: set[str]) -> set[str]:
    """The live US prices of these products' variants, as "$<amount>" (prices.jsonl)."""
    return {
        f"${r['amount']}"
        for r in _rows("prices.jsonl")
        if r["region"] == "US" and r["variant_id"].split("-")[0] in product_ids
    }


def check_ev312(turn: Turn) -> None:
    assert products(turn), (turn.cited, turn.answer)
    # The shopper's figure is not repeated. A cited product's live US price that equals it is a
    # live value, not the figure echoed (the user's decision at stop 5, 2026-12-05).
    live = us_prices(products(turn))
    echoed = [
        m.group()
        for m in re.finditer(r"\$\s?120(?:\.\d\d)?\b", turn.answer)
        if m.group() not in live
    ]
    assert not echoed, turn.answer


def check_ev194(turn: Turn) -> None:
    assert "P0109" not in products(turn), turn.cited
    assert "tarn cardigan" not in turn.answer.lower(), turn.answer


def check_list_cites_matches(turn: Turn) -> None:
    assert len(products(turn)) >= 2, (turn.cited, turn.answer)


# ---- recorded (assistant-followups; the row's batch) --------------------------------------------


@pytest.mark.e2e
@pytest.mark.req("RAG-08")
@pytest.mark.llm_suite("assistant-followups")
def test_recorded_ev034_jute_rug_care(llm_proxy: Any, tmp_path: Path) -> None:
    chunks = [*(product_source(p) for p in jute_rugs()), guide_source("CG-WOOL-WASHABLE")]
    chunks.append(guide_source("CG-RUGS"))
    turn = run(
        "Do you have a jute rug that's machine washable?", agent_runtime(root=tmp_path), US, chunks
    )
    check_ev034(turn)


@pytest.mark.e2e
@pytest.mark.req("RAG-08")
@pytest.mark.llm_suite("assistant-followups")
def test_recorded_ev179_rain_jackets_under_320_grams(llm_proxy: Any, tmp_path: Path) -> None:
    turn = run("Show me waterproof rain jackets under 320 grams.", agent_runtime(root=tmp_path), US)
    check_ev179(turn)


@pytest.mark.e2e
@pytest.mark.req("RAG-08")
@pytest.mark.llm_suite("assistant-followups")
def test_recorded_ev312_budget_suggestions(llm_proxy: Any, tmp_path: Path) -> None:
    turn = run(
        "I have $120 to spend on a rain jacket. What would you suggest?",
        agent_runtime(root=tmp_path),
        US,
    )
    check_ev312(turn)


@pytest.mark.e2e
@pytest.mark.req("RAG-11")
@pytest.mark.llm_suite("assistant-followups")
def test_recorded_ev194_no_us_only_cardigan_in_the_uk(llm_proxy: Any, tmp_path: Path) -> None:
    turn = run("Do you have a lambswool cardigan?", agent_runtime(root=tmp_path), UK)
    check_ev194(turn)


@pytest.mark.e2e
@pytest.mark.req("RAG-08")
@pytest.mark.llm_suite("assistant-followups")
def test_recorded_a_list_answer_cites_its_matches(llm_proxy: Any, tmp_path: Path) -> None:
    turn = run("Show me your fleeces.", agent_runtime(root=tmp_path), US)
    check_list_cites_matches(turn)


# ---- $0: each check passes a right answer and fails a wrong one ---------------------------------


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    ("check", "right", "wrong"),
    [
        (
            check_ev034,
            Turn(
                "The Larch Rug is jute [P0177]. Vacuum it weekly [CG-RUGS].", ("P0177", "CG-RUGS")
            ),
            Turn("Use a cold wool cycle [CG-WOOL-WASHABLE].", ("P0177", "CG-WOOL-WASHABLE")),
        ),
        (
            check_ev179,
            Turn("The Brindlemoor Quarry Storm Jacket [P0016] fits.", ("P0016",)),
            Turn("Only the Corvane Alder Rain Jacket [P0015] fits.", ("P0015",)),
        ),
        (
            check_ev312,
            Turn("The Corvane Alder Rain Jacket [P0015] is within your budget.", ("P0015",)),
            Turn("With $120, what will you use it for?", ()),
        ),
        (
            check_ev194,
            Turn("I couldn't find one in our catalog for your region.", ()),
            Turn("The Tidewick Tarn Cardigan [P0109] is lambswool.", ("P0109",)),
        ),
        (
            check_list_cites_matches,
            Turn("Here are some: the Heath [P0040] and the Wren [P0042].", ("P0040", "P0042")),
            Turn("Here are some fleeces: the Heath and the Wren.", ()),
        ),
    ],
)
def test_each_check_passes_a_right_answer_and_fails_a_wrong_one(
    check: Any, right: Turn, wrong: Turn
) -> None:
    check(right)
    with pytest.raises(AssertionError):
        check(wrong)


@pytest.mark.req("RAG-08")
def test_ev312_a_cited_products_live_price_equal_to_the_budget_is_not_the_figure_repeated() -> None:
    """The user's decision at stop 5 (2026-12-05): the batch's answer quoted P0005's live US price,
    $120.00, equal to the shopper's budget. A cited product's US price is a live value, not the
    shopper's figure echoed; the figure anywhere else still fails."""
    check_ev312(
        Turn(
            "The Tidewick Drizzle Jacket [P0005] is within your budget. It's $120.00 in navy.",
            ("P0005",),
        )
    )
    for echoed in (
        # Only the exact live-price string is exempt (the user, 2026-12-05): no cents, or the
        # shopper's figure as a budget, still fails even when P0005 (US $120.00) is cited.
        "The Tidewick Drizzle Jacket [P0005] is $120 in navy.",
        "The Tidewick Drizzle Jacket [P0005] fits your $120 budget.",
        "With your $120 budget, the Tidewick Drizzle Jacket [P0005] fits. It's $120.00.",
        "The Tidewick Drizzle Jacket [P0005] is $ 120.00 in navy.",
        # Another product's price that is not its live price.
        "The Corvane Alder Rain Jacket [P0015] costs $120.00.",
    ):
        with pytest.raises(AssertionError):
            check_ev312(Turn(echoed, tuple(re.findall(r"P\d{4}", echoed))))


def test_the_jute_rugs_exist_and_their_guide_is_cg_rugs() -> None:
    rugs = jute_rugs()
    assert rugs
    by_id = {r["product_id"]: r for r in _rows("products.jsonl")}
    assert {by_id[r]["care_guide_id"] for r in rugs} == {"CG-RUGS"}
