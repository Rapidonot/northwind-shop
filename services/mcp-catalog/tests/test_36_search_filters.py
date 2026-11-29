"""Row #36 PR 2 (the user's stop 5 yes after the advisor's RAG sweep, 2026-11-28): `search_products`
gains read-only filters over product attributes and the live price (hard rules 2, 7, 8, 10).

The five list questions the sweep found answered wrong are pinned as filtered searches over the
real fixtures. The result holds product summaries only: never a price, a stock count or an
attribute value. Every argument is bounded and checked; a product without the attribute matches
no filter on it; and the price filter reads the live store in the token's region.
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

pytestmark = pytest.mark.req("SA-01")


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with running(CatalogServer(FixtureCatalog(), key=KEY, tools=TOOLS)) as live_url:
        yield live_url


def search(url: str, args: dict[str, Any], region: str | None = "US") -> tuple[bool, Any]:
    async def go() -> tuple[bool, str]:
        async with connect(url, token("shopper-assistant", region)[0]) as client:
            result = await client.call_tool(SEARCH_PRODUCTS, args)
        [block] = result.content
        return bool(result.is_error), getattr(block, "text", "")

    is_error, text = asyncio.run(go())
    return is_error, body_of(text) if not is_error else json.loads(text)


def ids(body: Any) -> list[str]:
    return sorted(p["product_id"] for p in body["products"])


# ---- the five questions from the sweep -----------------------------------------------------------


def test_rain_jackets_under_320_grams(url: str) -> None:
    _, body = search(url, {"subcategory": "rain_shell", "weight_g_max": 319, "limit": 20})
    assert ids(body) == ["P0005", "P0015", "P0016"] and body["more"] is False


def test_800_fill_power(url: str) -> None:
    _, body = search(url, {"fill_power_min": 800, "limit": 20})
    assert ids(body) == ["P0028", "P0030"] and body["more"] is False


def test_500_thread_count(url: str) -> None:
    _, body = search(url, {"thread_count_min": 500, "limit": 20})
    assert ids(body) == ["P0130", "P0135"] and body["more"] is False


def test_a_low_pile_wool_area_rug(url: str) -> None:
    _, body = search(url, {"pile": "low", "material": "wool", "limit": 20})
    assert ids(body) == ["P0179"] and body["more"] is False


def test_waterproof_jackets_under_150_dollars_from_the_live_price(url: str) -> None:
    """The sweep's "2 of 7": the price bound is inclusive, so the Breakwater at $150.00 is one."""
    from northwind_mcp_catalog.live import eligible_products

    store = FixtureCatalog()
    under = set(eligible_products(store, "US", currency="USD", price_max=15000))
    jackets = {p.product_id for p in store.products() if p.department == "Jackets"}
    args = {"department": "Jackets", "water_protection": "waterproof", "price_max": 150}
    _, body = search(url, {**args, "limit": 20})
    assert ids(body) == ["P0001", "P0002", "P0003", "P0006", "P0007", "P0008", "P0014"]
    assert set(ids(body)) <= under & jackets and body["more"] is False
    _, every = search(url, {"department": "Jackets", "price_max": 150, "limit": 20})
    assert set(ids(every)) == under & jackets  # P0005 too: water resistant


# ---- what a result holds -------------------------------------------------------------------------


def test_a_filtered_result_holds_no_price_count_or_attribute(url: str) -> None:
    _, body = search(url, {"department": "Jackets", "price_max": 150, "weight_g_max": 500})
    text = json.dumps(body)
    for word in ("amount", "price", "on_hand", "stock", "weight", "currency", "$"):
        assert word not in text, word
    assert set(body) == {"products", "returned", "more"}


def test_more_says_when_the_set_was_cut(url: str) -> None:
    _, body = search(url, {"department": "Jackets", "limit": 3})
    assert body["returned"] == 3 and body["more"] is True


def test_the_price_filter_follows_the_tokens_region() -> None:
    store = FixtureCatalog()
    store.set_price("P0001-BLK-REG-M", "UK", "1.00", "GBP")
    with running(CatalogServer(store, key=KEY, tools=TOOLS)) as live_url:
        _, uk = search(live_url, {"price_max": 2}, region="UK")
        _, us = search(live_url, {"price_max": 2}, region="US")
    assert ids(uk) == ["P0001"]
    assert ids(us) == []


def test_a_product_without_the_attribute_matches_no_filter_on_it(url: str) -> None:
    _, body = search(url, {"department": "Jackets", "thread_count_max": 100000, "limit": 20})
    assert body["products"] == []
    _, body = search(url, {"department": "Jackets", "packable": False, "limit": 20})
    assert body["products"] and all(p["department"] == "Jackets" for p in body["products"])


# ---- bounds and refusals -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        {"weight_g_max": -1},
        {"weight_g_max": 100001},
        {"weight_g_max": True},
        {"weight_g_max": 1.5},
        {"weight_g_max": "300"},
        {"weight_g_min": 400, "weight_g_max": 300},
        {"price_max": 0},
        {"price_max": 10000.01},
        {"price_max": 1.234},
        {"price_max": "150"},
        {"price_max": True},
        {"price_min": 200, "price_max": 100},
        {"pile": ""},
        {"pile": "x" * 65},
        {"pile": 3},
        {"packable": "yes"},
        {"material": ["wool"]},
    ],
)
def test_a_bad_value_is_invalid_argument_and_is_not_echoed(url: str, args: dict[str, Any]) -> None:
    is_error, body = search(url, args)
    assert is_error
    assert body["errorCategory"] == "validation" and body["isRetryable"] is False
    assert all(str(v) not in body["message"] for v in args.values() if str(v) not in ("", "True"))


def test_an_unknown_filter_is_refused(url: str) -> None:
    is_error, body = search(url, {"weight_kg_max": 1})
    assert is_error and body["errorCategory"] == "validation"


def test_card_data_in_a_filter_is_refused(url: str) -> None:
    is_error, body = search(url, {"material": "4242 4242 4242 4242"})
    assert is_error and "4242" not in json.dumps(body)


def test_the_price_filter_needs_a_region() -> None:
    """A shopper token always has a region; this pins the branch for any caller without one."""
    from types import SimpleNamespace

    from northwind_common.errors import ToolError
    from northwind_mcp_catalog.tools import _priced

    server = CatalogServer(FixtureCatalog(), key=KEY, tools=TOOLS)
    with pytest.raises(ToolError) as refused:
        _priced(server, SimpleNamespace(region=None), {"price_max": 150})  # type: ignore[arg-type]
    assert refused.value.code == "region_required"
    assert _priced(server, SimpleNamespace(region=None), {}) is None  # type: ignore[arg-type]


def test_the_schema_is_closed_bounded_and_described() -> None:
    schema = SCHEMAS[SEARCH_PRODUCTS]
    assert schema["additionalProperties"] is False
    props = schema["properties"]
    for name in ("weight_g", "fill_power", "thread_count", "gsm", "pocket_depth_in", "inseam_in"):
        for end in ("_min", "_max"):
            assert props[name + end] == {
                "type": "integer",
                "minimum": 0,
                "maximum": 100000,
                "description": props[name + end]["description"],
            }
    for name in ("waterproof_rating_mm", "upf"):
        assert props[name + "_min"]["maximum"] == props[name + "_max"]["maximum"] == 100000
    assert props["price_max"]["type"] == "number" and props["price_max"]["maximum"] == 10000
    assert props["packable"]["type"] == "boolean"
    for name in ("country_of_origin", "pile", "material", "water_protection", "insulation", "fill"):
        assert props[name]["type"] == "string" and props[name]["maxLength"] == 64
    text = DESCRIPTIONS[SEARCH_PRODUCTS]
    assert "no prices" in text and "get_price" in text and "more" in text


# ---- the re-look (2026-11-28, item 3): each match's variant IDs, a list takes one round less ----


def test_each_match_carries_its_visible_variant_ids(url: str) -> None:
    store = FixtureCatalog()
    _, body = search(url, {"fill_power_min": 800, "limit": 20})
    for product in body["products"]:
        expected = [
            v.variant_id
            for v in store.variants_of(product["product_id"])
            if v.visibility == "public"
        ]
        assert product["variant_ids"] == expected and expected
    assert "amount" not in json.dumps(body) and "on_hand" not in json.dumps(body)


def test_a_size_colour_or_fit_filter_narrows_the_variant_ids(url: str) -> None:
    store = FixtureCatalog()
    _, body = search(url, {"department": "Jackets", "size": "M", "colour": "Black", "limit": 20})
    assert body["products"]
    for product in body["products"]:
        kept = [
            v.variant_id
            for v in store.variants_of(product["product_id"])
            if v.visibility == "public" and v.size == "M" and v.colour.casefold() == "black"
        ]
        assert product["variant_ids"] == kept and kept


def test_the_variant_ids_are_bounded() -> None:
    from northwind_mcp_catalog.tools import MAX_VARIANT_IDS

    assert MAX_VARIANT_IDS == 40


def test_l4_with_a_price_filter_the_variant_ids_are_only_those_within_it() -> None:
    """security-reviewer L4: a product matches if any variant is within the bound; its variant IDs
    are then only the ones whose live price is within it too."""
    store = FixtureCatalog()
    [low, high, *_] = [v.variant_id for v in store.variants_of("P0001")]
    store.set_price(low, "US", "140.00", "USD")
    store.set_price(high, "US", "165.00", "USD")
    with running(CatalogServer(store, key=KEY, tools=TOOLS)) as live_url:
        _, body = search(live_url, {"text": "Tidewick Harbor", "price_max": 150})
    [product] = body["products"]
    assert low in product["variant_ids"] and high not in product["variant_ids"]
    for vid in product["variant_ids"]:
        price = store.price(vid, "US")
        assert price is not None and price.minor_units <= 15000


def test_r4_price_and_colour_must_hold_for_one_variant() -> None:
    """The scoped re-review R4: a product whose only variant within the price is another colour is
    no match for that colour and price together."""
    store = FixtureCatalog()
    variants = list(store.variants_of("P0001"))
    for v in variants:
        store.set_price(v.variant_id, "US", "165.00", "USD")
    other = next(v for v in variants if v.colour.casefold() != variants[0].colour.casefold())
    store.set_price(other.variant_id, "US", "140.00", "USD")
    with running(CatalogServer(store, key=KEY, tools=TOOLS)) as live_url:
        _, body = search(
            live_url, {"text": "Tidewick Harbor", "colour": variants[0].colour, "price_max": 150}
        )
        _, either = search(live_url, {"text": "Tidewick Harbor", "price_max": 150})
    assert body["products"] == []
    assert [p["variant_ids"] for p in either["products"]] == [[other.variant_id]]
