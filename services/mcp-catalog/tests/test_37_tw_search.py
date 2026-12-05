"""Row #37, section 2, test-writer pass: `search_products`' word-by-word `text` (D2) and region
rule (D3). Written from the criteria; the oracle is the fixtures read through `FixtureCatalog`,
never the tool's own code. RAG-11 (hard rule 7), RAG-08.

- every word must match, over name, subcategory (`_` as a space), department or brand; a trailing
  s or es is tolerated; a whole-text name match still matches;
- only products with a visible variant priced in the token's region come back, and `returned` and
  `more` describe that set; internal products and variants stay hidden;
- the portal's `browse_products` keeps the old whole-text name match.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator, Sequence
from typing import Any

import pytest

from northwind_common.tool_scopes import BROWSE_PRODUCTS
from northwind_mcp_catalog.live import FixtureCatalog, Price, Variant
from northwind_mcp_catalog.server import CatalogServer
from northwind_mcp_catalog.testing import KEY, call, running, token
from northwind_mcp_catalog.tools import MAX_FILTER_CHARS, SEARCH_PRODUCTS, TOOLS

REGIONS = ("US", "CA", "UK", "EU")
STORE = FixtureCatalog()


class Drafted(FixtureCatalog):
    """P0016: priced in the UK only through an internal variant, and unpriced in the EU; P0015: its
    only public variant is unpriced in CA."""

    def variants_of(self, product_id: str) -> Sequence[Variant]:
        real = list(super().variants_of(product_id))
        if product_id == "P0016":
            real = [dataclasses.replace(v, visibility="internal") for v in real[:-1]] + real[-1:]
        return real

    def price(self, variant_id: str, region: str) -> Price | None:
        if variant_id.startswith("P0016") and region == "EU":
            return None
        if variant_id.startswith("P0016") and region == "UK":
            last = list(super().variants_of("P0016"))[-1].variant_id
            return None if variant_id == last else super().price(variant_id, region)
        if variant_id.startswith("P0015") and region == "CA":
            return None
        return super().price(variant_id, region)


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with running(CatalogServer(STORE, key=KEY, tools=TOOLS)) as live:
        yield live


@pytest.fixture(scope="module")
def drafted_url() -> Iterator[str]:
    with running(CatalogServer(Drafted(), key=KEY, tools=TOOLS)) as live:
        yield live


async def _search(url: str, args: dict[str, Any], region: str = "US") -> tuple[bool, Any]:
    result: tuple[bool, Any] = await call(
        url, token("shopper-assistant", region)[0], SEARCH_PRODUCTS, args
    )
    return result


def search(url: str, args: dict[str, Any], region: str = "US") -> tuple[bool, Any]:
    import asyncio

    return asyncio.run(_search(url, args, region))


def ids(body: Any) -> list[str]:
    return [p["product_id"] for p in body["products"]]


def public_products() -> list[Any]:
    return [p for p in STORE.products() if p.visibility == "public"]


def sold_in(store: FixtureCatalog, region: str) -> set[str]:
    return {
        p.product_id
        for p in store.products()
        if p.visibility == "public"
        and any(
            v.visibility == "public" and store.price(v.variant_id, region) is not None
            for v in store.variants_of(p.product_id)
        )
    }


# ---- D2: every word, over name, type, department and brand -------------------------------------


@pytest.mark.req("RAG-08")
def test_a_products_brand_and_type_words_find_it(url: str) -> None:
    for product in public_products()[:12]:
        if product.product_id not in sold_in(STORE, "US"):
            continue
        text = f"{product.brand} {product.subcategory.replace('_', ' ')}"
        _, body = search(url, {"text": text, "limit": 20})
        assert product.product_id in ids(body), (product.product_id, text)


@pytest.mark.req("RAG-08")
def test_a_products_department_and_name_word_find_it(url: str) -> None:
    for product in public_products()[:12]:
        if product.product_id not in sold_in(STORE, "US"):
            continue
        text = f"{product.department} {product.name.split()[-1]}"
        _, body = search(url, {"text": text, "limit": 20})
        assert product.product_id in ids(body), (product.product_id, text)


@pytest.mark.req("RAG-08")
def test_every_name_still_finds_its_product_in_every_region_it_is_sold(url: str) -> None:
    """The old whole-text name match is kept: the full name is every word of the name."""
    sold = {region: sold_in(STORE, region) for region in REGIONS}
    for product in public_products()[:25]:
        for region in REGIONS:
            _, body = search(url, {"text": product.name, "limit": 20}, region)
            found = product.product_id in ids(body)
            assert found is (product.product_id in sold[region]), (product.product_id, region)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    ["rain jacket zzzz", "zzzz", "jacket 12345", "rain  duvet", "jackets duvets"],
)
def test_one_word_that_matches_nothing_gives_an_empty_valid_result(url: str, text: str) -> None:
    is_error, body = search(url, {"text": text, "limit": 20})
    assert not is_error and body["products"] == [] and body["returned"] == 0
    assert body["more"] is False


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", ["  rain   jacket ", "RAIN\tJACKET", "rain\njacket"])
def test_whitespace_between_words_is_free(url: str, text: str) -> None:
    _, body = search(url, {"text": text, "limit": 20})
    assert "P0016" in ids(body)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", ["", " ", "\t\n", "x" * (MAX_FILTER_CHARS + 1), 7, None, ["rain"]])
def test_a_bad_text_is_a_validation_error_not_an_empty_result(url: str, text: Any) -> None:
    is_error, body = search(url, {"text": text})
    assert is_error is True
    assert body["errorCategory"] == "validation" and body["isError"] is True


@pytest.mark.req("RAG-08")
def test_the_longest_text_is_accepted(url: str) -> None:
    is_error, body = search(url, {"text": "a" * MAX_FILTER_CHARS})
    assert not is_error and body["products"] == []


@pytest.mark.req("RAG-08")
def test_text_combined_with_a_filter_needs_both(url: str) -> None:
    _, both = search(url, {"text": "jacket", "department": "Jackets", "limit": 20})
    _, only = search(url, {"text": "jacket", "limit": 20})
    _, wrong = search(url, {"text": "jacket", "department": "Rugs", "limit": 20})
    assert set(ids(both)) <= set(ids(only)) and wrong["products"] == []


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", ["qxs", "qxes", "qx"])
def test_a_plural_of_a_word_that_is_not_there_finds_nothing(url: str, text: str) -> None:
    _, body = search(url, {"text": text, "limit": 20})
    assert body["products"] == []


@pytest.mark.req("RAG-08")
def test_text_never_returns_a_product_the_old_match_and_the_new_one_both_miss(url: str) -> None:
    for text in ("brindlemoor duvet", "storm rug", "jacket rug"):
        _, body = search(url, {"text": text, "limit": 20})
        assert body["products"] == [], text


# ---- the portal keeps the old match ------------------------------------------------------------


@pytest.mark.req("RAG-08")
def test_the_portals_browse_still_reads_text_as_one_name_substring(url: str) -> None:
    _, found = asyncio_call(url, BROWSE_PRODUCTS, {"text": "rain jacket"})
    names = [p["name"].casefold() for p in found["products"]]
    assert all("rain jacket" in name for name in names)
    assert "P0016" not in [p["product_id"] for p in found["products"]]
    _, found = asyncio_call(url, BROWSE_PRODUCTS, {"text": "jacket rain"})
    assert found["products"] == []
    _, via_search = search(url, {"text": "jacket rain", "limit": 20})
    assert "P0016" in ids(via_search)


def asyncio_call(url: str, name: str, args: dict[str, Any]) -> tuple[bool, Any]:
    import asyncio

    result: tuple[bool, Any] = asyncio.run(call(url, token("shopper-portal", "US")[0], name, args))
    return result


# ---- D3: the caller's region -------------------------------------------------------------------


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", REGIONS)
def test_a_name_search_for_a_product_not_sold_there_finds_nothing(url: str, region: str) -> None:
    unsold = [p for p in public_products() if p.product_id not in sold_in(STORE, region)]
    for product in unsold[:15]:
        _, body = search(url, {"text": product.name, "limit": 20}, region)
        assert product.product_id not in ids(body), (product.product_id, region)


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", REGIONS)
def test_every_filter_search_lists_only_the_regions_products_with_a_true_count(
    url: str, region: str
) -> None:
    sold = sold_in(STORE, region)
    for args in ({"category": "apparel"}, {"category": "home"}, {"department": "Jackets"}):
        _, body = search(url, {**args, "limit": 20}, region)
        assert set(ids(body)) <= sold
        expected = [
            p.product_id
            for p in public_products()
            if p.product_id in sold and _filters_match(p, args)
        ]
        assert body["returned"] == len(body["products"]) == min(len(expected), 20)
        assert body["more"] is (len(expected) > 20)
        assert ids(body) == expected[:20]


def _filters_match(product: Any, args: dict[str, str]) -> bool:
    return all(getattr(product, key).casefold() == value.casefold() for key, value in args.items())


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("limit", [1, 2, 3])
def test_more_and_returned_follow_the_region_not_the_catalog(url: str, limit: int) -> None:
    sold = sold_in(STORE, "UK")
    expected = [
        p.product_id for p in public_products() if p.product_id in sold and p.category == "apparel"
    ]
    _, body = search(url, {"category": "apparel", "limit": limit}, "UK")
    assert body["returned"] == limit and body["more"] is (len(expected) > limit)
    assert ids(body) == expected[:limit]


@pytest.mark.req("RAG-11")
def test_a_region_with_nothing_sold_for_the_filter_is_an_empty_valid_result(url: str) -> None:
    us_only = sorted(sold_in(STORE, "US") - sold_in(STORE, "UK"))
    assert us_only
    product = STORE.product(us_only[0])
    assert product is not None
    is_error, body = search(url, {"text": product.name, "brand": product.brand, "limit": 20}, "UK")
    assert not is_error and body["products"] == [] and body["returned"] == 0
    assert body["more"] is False


@pytest.mark.req("RAG-11")
def test_a_variant_priced_only_through_a_hidden_variant_does_not_count_as_sold(
    drafted_url: str,
) -> None:
    """P0016 in the UK: every priced variant is internal, the one public variant has no price."""
    _, uk = search(drafted_url, {"text": "Quarry Storm", "limit": 20}, "UK")
    assert "P0016" not in ids(uk)
    _, us = search(drafted_url, {"text": "Quarry Storm", "limit": 20}, "US")
    assert "P0016" in ids(us)


@pytest.mark.req("RAG-11")
def test_a_product_with_no_price_in_the_region_is_not_returned_by_any_filter(
    drafted_url: str,
) -> None:
    for args in ({"text": "Quarry Storm"}, {"subcategory": "rain_shell"}, {"brand": "Brindlemoor"}):
        _, eu = search(drafted_url, {**args, "limit": 20}, "EU")
        assert "P0016" not in ids(eu), args
    _, ca = search(drafted_url, {"text": "Alder Rain", "limit": 20}, "CA")
    assert "P0015" not in ids(ca)
    _, us = search(drafted_url, {"text": "Alder Rain", "limit": 20}, "US")
    assert "P0015" in ids(us)


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", REGIONS)
def test_a_returned_variant_id_is_visible_and_priced_in_the_callers_region(
    url: str, region: str
) -> None:
    _, body = search(url, {"category": "apparel", "limit": 20}, region)
    assert body["products"]
    for product in body["products"]:
        assert product["variant_ids"], product["product_id"]
        for variant_id in product["variant_ids"]:
            variant = STORE.variant(variant_id)
            assert variant is not None and variant.visibility == "public"


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", REGIONS)
def test_a_price_bound_search_reads_the_callers_region_only(url: str, region: str) -> None:
    _, body = search(url, {"price_max": 100, "limit": 20}, region)
    for product in body["products"]:
        assert product["product_id"] in sold_in(STORE, region)
        for variant_id in product["variant_ids"]:
            price = STORE.price(variant_id, region)
            assert price is not None and price.minor_units <= 100 * 100


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", REGIONS)
def test_an_internal_product_never_comes_back_by_text_either(url: str, region: str) -> None:
    internal = [p for p in STORE.products() if p.visibility != "public"]
    assert internal
    for product in internal[:15]:
        _, body = search(url, {"text": product.name, "limit": 20}, region)
        assert product.product_id not in ids(body)
        _, body = search(url, {"text": product.brand, "limit": 20}, region)
        assert product.product_id not in ids(body)


@pytest.mark.req("RAG-11")
def test_a_result_holds_no_region_list_price_or_stock(url: str) -> None:
    _, body = search(url, {"text": "jacket", "limit": 5}, "UK")
    allowed = {
        "product_id",
        "name",
        "brand",
        "category",
        "department",
        "subcategory",
        "variant_ids",
    }
    for product in body["products"]:
        assert set(product) == allowed
    assert set(body) == {"products", "returned", "more"}
    assert "regions" not in json.dumps(body)
