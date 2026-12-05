"""Row #37, section 2 (plan `docs/reviews/2026-12-03-37-plan.md`, D2 and D3, approved 2026-12-03).

- D2 (EV-179): `text` matches word by word. Each word must appear in the product's name, subcategory
  (`_` read as a space), department or brand, a trailing "s" or "es" tolerated. Every match of the
  old whole-text name match is still a match.
- D3 (EV-182, EV-194; RAG-11): a caller with a region gets only products sold there, by
`get_price`'s
  rule (a visible variant with a live price in that region). No caller without a region can call
  `search_products` (a shopper token needs one; the catalog subagent has no catalog read tools).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest

from northwind_mcp_catalog.live import FixtureCatalog
from northwind_mcp_catalog.server import CatalogServer
from northwind_mcp_catalog.testing import KEY, body_of, connect, running, token
from northwind_mcp_catalog.tools import DESCRIPTIONS, SCHEMAS, SEARCH_PRODUCTS, TOOLS

REGIONS = ("US", "CA", "UK", "EU")


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with running(CatalogServer(FixtureCatalog(), key=KEY, tools=TOOLS)) as live_url:
        yield live_url


def search(url: str, args: dict[str, Any], region: str = "US") -> tuple[bool, Any]:
    async def go() -> tuple[bool, str]:
        async with connect(url, token("shopper-assistant", region)[0]) as client:
            result = await client.call_tool(SEARCH_PRODUCTS, args)
        [block] = result.content
        return bool(result.is_error), getattr(block, "text", "")

    is_error, text = asyncio.run(go())
    return is_error, body_of(text) if not is_error else json.loads(text)


def ids(body: Any) -> list[str]:
    return sorted(p["product_id"] for p in body["products"])


def sold_in(region: str) -> set[str]:
    store = FixtureCatalog()
    return {
        p.product_id
        for p in store.products()
        if p.visibility == "public"
        and any(
            v.visibility == "public" and store.price(v.variant_id, region) is not None
            for v in store.variants_of(p.product_id)
        )
    }


# ---- D2: text, word by word -------------------------------------------------------------------


@pytest.mark.req("RAG-08")
def test_ev179_rain_jacket_finds_the_quarry_storm_jacket(url: str) -> None:
    """EV-179's own search: the Brindlemoor Quarry Storm Jacket (P0016, 290 g, waterproof) has no
    "rain" in its name, but its subcategory is `rain_shell`."""
    args = {"water_protection": "waterproof", "weight_g_max": 320, "text": "rain jacket"}
    _, body = search(url, {**args, "limit": 20})
    assert "P0016" in ids(body)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text", ["rain jackets", "Rain Jacket", "jacket rain", "brindlemoor jacket"]
)
def test_word_order_case_plural_and_brand(url: str, text: str) -> None:
    _, body = search(url, {"text": text, "limit": 20})
    assert "P0016" in ids(body)


@pytest.mark.req("RAG-08")
def test_every_word_must_match(url: str) -> None:
    _, body = search(url, {"text": "rain duvet", "limit": 20})
    assert body["products"] == [] and body["more"] is False


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", ["quarry storm", "storm jac", "Quarry Storm Jacket", "rm ja"])
def test_a_name_substring_still_matches(url: str, text: str) -> None:
    """The old match (the whole text inside the name) is kept: every word of it is in the name."""
    _, body = search(url, {"text": text, "limit": 20})
    assert "P0016" in ids(body)


@pytest.mark.req("RAG-08")
def test_the_description_says_name_or_type() -> None:
    assert "name or type" in DESCRIPTIONS[SEARCH_PRODUCTS]
    assert "name or type" in SCHEMAS[SEARCH_PRODUCTS]["properties"]["text"]["description"]


# ---- D3: the caller's region --------------------------------------------------------------------


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize(
    ("region", "args", "absent"),
    [
        ("UK", {"text": "cardigan"}, "P0109"),  # EV-194: the Tidewick Tarn Cardigan, US/CA only
        ("UK", {"material": "lambswool"}, "P0109"),
        ("EU", {"subcategory": "rug", "material": "wool"}, "P0187"),  # EV-182: Juniper Area Rug
        ("EU", {"text": "juniper"}, "P0187"),
    ],
)
def test_a_product_not_sold_in_the_region_is_not_returned(
    url: str, region: str, args: dict[str, Any], absent: str
) -> None:
    _, body = search(url, {**args, "limit": 20}, region)
    assert absent not in ids(body)


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", REGIONS)
def test_every_result_is_sold_in_the_callers_region(url: str, region: str) -> None:
    sold = sold_in(region)
    for args in ({"category": "home"}, {"category": "apparel"}, {"text": "juniper"}):
        _, body = search(url, {**args, "limit": 20}, region)
        assert set(ids(body)) <= sold, (region, args)


@pytest.mark.req("RAG-11")
def test_a_us_caller_still_gets_the_us_only_products(url: str) -> None:
    _, body = search(url, {"text": "juniper", "limit": 20}, "US")
    assert "P0187" in ids(body)


@pytest.mark.req("RAG-11")
def test_the_count_and_more_flag_are_after_the_region_filter(url: str) -> None:
    """`returned` and `more` describe the region's set, so a completeness count is the region's."""
    _, us = search(url, {"subcategory": "knitwear", "limit": 20}, "US")
    _, uk = search(url, {"subcategory": "knitwear", "limit": 20}, "UK")
    us_only = set(ids(us)) - sold_in("UK")
    assert "P0109" in us_only and us["more"] is False
    assert uk["returned"] == len(uk["products"]) == us["returned"] - len(us_only)


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", REGIONS)
def test_an_internal_product_is_still_hidden_from_a_shopper(url: str, region: str) -> None:
    store = FixtureCatalog()
    internal = {p.product_id for p in store.products() if p.visibility != "public"}
    assert internal
    for category in ("home", "apparel"):
        _, body = search(url, {"category": category, "limit": 20}, region)
        assert not internal & set(ids(body))
