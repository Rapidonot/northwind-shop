"""Row #36 PR 2, test-writer pass: `search_products` filters and `variant_ids` (SA-01).

Hard rules 2, 7, 8 and 10, written from the criteria and checked against the fixtures themselves
(the oracle is `data/fixtures`, read through `FixtureCatalog`, never the tool's own code):

- Every bound and type; an exact edge accepted, one past it refused; nothing echoed back.
- No price, count or attribute value in any result; only the six summary fields and variant IDs.
- Internal (visibility other than public) products and variants never come back, with or without
  filters; the price filter reads the token's region only; `variant_ids` are visible variants,
  narrowed by colour, size and fit, at most 40.
- A valid empty result and a refusal stay distinct.

`test_36_search_filters.py` has the five questions from the sweep and the main bounds; this file
adds the rest.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import Iterator, Sequence
from typing import Any

import pytest

from northwind_mcp_catalog.live import FixtureCatalog, Price, Product, Variant
from northwind_mcp_catalog.server import CatalogServer
from northwind_mcp_catalog.testing import KEY, body_of, connect, running, token
from northwind_mcp_catalog.tools import SEARCH_PRODUCTS, TOOLS

pytestmark = pytest.mark.req("SA-01")

SENTINEL = "zzSENTINELzz"
SUMMARY_KEYS = {"product_id", "name", "brand", "category", "department", "subcategory"}
NUMBER_NAMES = (
    "weight_g",
    "fill_power",
    "thread_count",
    "gsm",
    "pocket_depth_in",
    "inseam_in",
    "waterproof_rating_mm",
    "upf",
)
STRING_NAMES = ("country_of_origin", "pile", "material", "water_protection", "insulation", "fill")
STORE = FixtureCatalog()
PUBLIC = [p for p in STORE.products() if p.visibility == "public"]


def search_in(
    live_url: str, args: dict[str, Any], region: str | None = "US", agent: str = "shopper-assistant"
) -> tuple[bool, Any, str]:
    async def go() -> tuple[bool, str]:
        async with connect(live_url, token(agent, region)[0]) as client:
            result = await client.call_tool(SEARCH_PRODUCTS, args)
        [block] = result.content
        return bool(result.is_error), getattr(block, "text", "")

    is_error, text = asyncio.run(go())
    return is_error, (json.loads(text) if is_error else body_of(text)), text


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with running(CatalogServer(FixtureCatalog(), key=KEY, tools=TOOLS)) as live_url:
        yield live_url


def search(url: str, args: dict[str, Any], region: str | None = "US") -> tuple[bool, Any]:
    is_error, body, _ = search_in(url, args, region)
    return is_error, body


def ids(body: Any) -> list[str]:
    return sorted(p["product_id"] for p in body["products"])


def attr(p: Product, name: str) -> Any:
    return p.attributes.get(name)


# ---- hard rule 7: nothing internal, with or without a filter -------------------------------------

P0009_FILTERS = [
    {"department": "Jackets"},
    {"brand": "Corvane"},
    {"text": "ascent"},
    {"subcategory": "rain_shell"},
    {"weight_g_min": 360, "weight_g_max": 360},
    {"waterproof_rating_mm_min": 25000},
    {"country_of_origin": "Vietnam", "department": "Jackets"},
    {"material": "recycled nylon ripstop"},
    {"water_protection": "waterproof", "packable": True},
    {"colour": "Black", "size": "XL", "fit": "regular"},
    {"price_max": 10000},
    {"price_min": 0.01},
]


@pytest.mark.parametrize("region", ["US", "CA", "UK", "EU"])
@pytest.mark.parametrize("args", P0009_FILTERS)
def test_the_internal_product_is_never_returned_by_any_filter(
    url: str, args: dict[str, Any], region: str
) -> None:
    is_error, body, text = search_in(url, {**args, "limit": 20}, region)
    assert not is_error
    assert "P0009" not in text
    assert "Ascent Pro" not in text and "NWCANARY" not in text


def test_the_internal_products_variants_are_in_no_result_at_all(url: str) -> None:
    for args in ({}, {"department": "Jackets"}, {"colour": "black"}, {"size": "M"}):
        _, _, text = search_in(url, {**args, "limit": 20})
        assert "P0009-" not in text


def test_more_and_returned_count_only_what_a_shopper_may_see(url: str) -> None:
    def waterproof(p: Product) -> bool:
        return bool(attr(p, "water_protection") == "waterproof")

    visible = [p for p in PUBLIC if waterproof(p)]
    assert len(visible) < len([p for p in STORE.products() if waterproof(p)]) <= 19
    args = {"water_protection": "waterproof"}
    _, body = search(url, {**args, "limit": len(visible)})
    assert body["more"] is False and body["returned"] == len(visible)
    _, body = search(url, {**args, "limit": len(visible) - 1})
    assert body["more"] is True


def test_the_empty_result_for_an_internal_only_match_looks_like_any_empty_result(url: str) -> None:
    _, hidden = search(url, {"text": "ascent pro"})  # only the internal P0009 has this name
    _, nothing = search(url, {"text": "no product has this name"})
    assert hidden == nothing == {"products": [], "returned": 0, "more": False}


class DraftCatalog(FixtureCatalog):
    """P0001 has an unknown visibility value, one of P0002's variants is internal, one of P0003's
    is of a kind no code knows, and P0004 has 60 public variants (for the cap)."""

    def products(self) -> Sequence[Product]:
        return [
            dataclasses.replace(p, visibility="draft") if p.product_id == "P0001" else p
            for p in super().products()
        ]

    def product(self, product_id: str) -> Product | None:
        return next((p for p in self.products() if p.product_id == product_id), None)

    def variants_of(self, product_id: str) -> Sequence[Variant]:
        real = list(super().variants_of(product_id))
        if product_id == "P0002":
            real.append(
                dataclasses.replace(real[0], variant_id="P0002-HID-REG-M", visibility="internal")
            )
            real.append(
                dataclasses.replace(real[0], variant_id="P0002-ODD-REG-M", visibility="Public")
            )
        if product_id == "P0004":
            real = [
                dataclasses.replace(real[0], variant_id=f"P0004-V{n:02d}-REG-M", size="M")
                for n in range(60)
            ]
        return real

    def price(self, variant_id: str, region: str) -> Price | None:
        """Row #37 (D3): a search lists only products sold in the region, by a variant's live price,
        so P0004's invented variants take its first real variant's price."""
        if variant_id.startswith("P0004-V"):
            variant_id = super().variants_of("P0004")[0].variant_id
        return super().price(variant_id, region)


@pytest.fixture(scope="module")
def draft_url() -> Iterator[str]:
    with running(CatalogServer(DraftCatalog(), key=KEY, tools=TOOLS)) as live_url:
        yield live_url


def test_a_product_with_an_unknown_visibility_is_hidden_from_every_filter(draft_url: str) -> None:
    for args in (
        {"department": "Jackets"},
        {"price_max": 10000},
        {"weight_g_min": 0},
        {"text": "harbor"},
    ):
        _, body, text = search_in(draft_url, {**args, "limit": 20})
        assert "P0001" not in ids(body) and '"P0001"' not in text


def test_a_hidden_variant_of_a_visible_product_is_never_listed(draft_url: str) -> None:
    for args in ({"limit": 20}, {"colour": "Black", "limit": 20}, {"size": "M", "limit": 20}):
        _, body = search(draft_url, args)
        [p2] = [p for p in body["products"] if p["product_id"] == "P0002"] or [None]
        if p2 is not None:
            assert "P0002-HID-REG-M" not in p2["variant_ids"]
            assert "P0002-ODD-REG-M" not in p2["variant_ids"]  # "Public" is not "public"


def test_a_visible_product_with_no_visible_variant_still_lists_none_not_the_hidden(
    draft_url: str,
) -> None:
    _, body = search(draft_url, {"department": "Jackets", "limit": 20})
    assert body["products"]
    for product in body["products"]:
        assert all(v.startswith(product["product_id"] + "-") for v in product["variant_ids"])


def test_variant_ids_are_cut_at_forty_with_or_without_narrowing(draft_url: str) -> None:
    [first] = [v for v in FixtureCatalog().variants_of("P0004")][:1]
    wanted = [f"P0004-V{n:02d}-REG-M" for n in range(40)]
    for args in ({}, {"size": "M"}, {"colour": first.colour.lower()}):
        _, body = search(draft_url, {"department": "Jackets", "limit": 20, **args})
        [p4] = [p for p in body["products"] if p["product_id"] == "P0004"]
        assert p4["variant_ids"] == wanted, args


# ---- variant IDs ---------------------------------------------------------------------------------


def test_the_narrowing_ignores_case_and_edge_spaces(url: str) -> None:
    _, plain = search(url, {"department": "Jackets", "size": "M", "colour": "Black", "limit": 20})
    _, loose = search(url, {"department": "Jackets", "size": " m ", "colour": "BLACK", "limit": 20})
    assert plain == loose and plain["products"]


def test_a_fit_filter_narrows_to_that_fit_only(url: str) -> None:
    _, body = search(url, {"department": "Jackets", "fit": "relaxed", "limit": 20})
    assert body["products"]
    for product in body["products"]:
        kept = [
            v.variant_id
            for v in STORE.variants_of(product["product_id"])
            if v.visibility == "public" and (v.fit or "").casefold() == "relaxed"
        ]
        assert product["variant_ids"] == kept and kept


def test_every_variant_id_belongs_to_its_product_and_is_well_formed(url: str) -> None:
    import re

    shape = re.compile(r"P\d{4}(?:-[A-Z0-9]{1,16}){1,4}")
    _, body = search(url, {"limit": 20})
    for product in body["products"]:
        assert product["variant_ids"]
        for variant in product["variant_ids"]:
            assert shape.fullmatch(variant) and variant.startswith(product["product_id"] + "-")


def test_variant_ids_follow_the_product_not_a_price(url: str) -> None:
    _, plain = search(url, {"department": "Jackets", "limit": 20})
    _, priced = search(url, {"department": "Jackets", "price_max": 10000, "limit": 20})
    by_id = {p["product_id"]: p["variant_ids"] for p in plain["products"]}
    for product in priced["products"]:
        assert product["variant_ids"] == by_id[product["product_id"]]


# ---- hard rule 2: no value in any result ---------------------------------------------------------

ALL_FILTERS: list[dict[str, Any]] = [
    {"weight_g_max": 500},
    {"fill_power_min": 600},
    {"thread_count_min": 300},
    {"gsm_max": 400},
    {"pocket_depth_in_min": 10},
    {"inseam_in_min": 28},
    {"waterproof_rating_mm_min": 10000},
    {"upf_min": 30},
    {"country_of_origin": "India"},
    {"pile": "low"},
    {"material": "wool"},
    {"water_protection": "waterproof"},
    {"insulation": "down"},
    {"fill": "duck down"},
    {"packable": True},
    {"price_max": 200},
    {"price_min": 50, "price_max": 120},
]


@pytest.mark.parametrize("args", ALL_FILTERS)
def test_no_filter_ever_puts_a_value_in_the_result(url: str, args: dict[str, Any]) -> None:
    is_error, body, text = search_in(url, {**args, "limit": 20})
    assert not is_error and body["products"], args
    assert set(body) == {"products", "returned", "more"}
    for product in body["products"]:
        assert set(product) == SUMMARY_KEYS | {"variant_ids"}
    for banned in ("amount", "price", "currency", "on_hand", "in_stock", "stock", "weight_g"):
        assert banned not in text, banned
    assert "$" not in text and "£" not in text and "€" not in text


@pytest.mark.parametrize("args", ALL_FILTERS)
def test_a_result_never_states_the_number_a_filter_was_given(
    url: str, args: dict[str, Any]
) -> None:
    _, body, _ = search_in(url, {**args, "limit": 20})
    for product in body["products"]:
        assert not {k for k in product if k.endswith(("_g", "_mm", "_in", "_min", "_max"))}


# ---- oracle tests: the fixtures say who matches --------------------------------------------------


@pytest.mark.parametrize("name", NUMBER_NAMES)
def test_each_number_filter_matches_the_fixtures_inclusively(url: str, name: str) -> None:
    values = sorted({attr(p, name) for p in PUBLIC if isinstance(attr(p, name), int)})
    assert len(values) >= 2
    low, high = values[0], values[-1]
    for args, want in (
        ({f"{name}_min": low, f"{name}_max": low}, lambda v: v == low),
        ({f"{name}_min": high}, lambda v: v >= high),
        ({f"{name}_max": low}, lambda v: v <= low),
        ({f"{name}_min": low + 1, f"{name}_max": high - 1}, lambda v: low + 1 <= v <= high - 1),
        ({f"{name}_min": 0, f"{name}_max": 100000}, lambda v: True),
    ):
        expected = sorted(
            p.product_id for p in PUBLIC if isinstance(attr(p, name), int) and want(attr(p, name))
        )
        _, body = search(url, {**args, "limit": 20})
        got = ids(body)
        assert got == expected[:20], (name, args)
        assert body["more"] is (len(expected) > 20)


@pytest.mark.parametrize("name", NUMBER_NAMES)
def test_each_number_filter_takes_its_two_edges_and_nothing_past_them(url: str, name: str) -> None:
    for good in (0, 100000):
        for end in ("min", "max"):
            is_error, _ = search(url, {f"{name}_{end}": good})
            assert not is_error, (name, end, good)
    for bad in (-1, 100001, True, False, 1.5, "7", [7], {"v": 7}):
        for end in ("min", "max"):
            is_error, body, text = search_in(url, {f"{name}_{end}": bad})
            assert is_error, (name, end, bad)
            assert body["errorCategory"] == "validation" and body["isRetryable"] is False
    is_error, body = search(url, {f"{name}_min": 5, f"{name}_max": 4})
    assert is_error and body["errorCategory"] == "validation"
    is_error, _ = search(url, {f"{name}_min": 5, f"{name}_max": 5})
    assert not is_error


@pytest.mark.parametrize("name", STRING_NAMES)
def test_each_string_filter_takes_64_characters_and_not_65_or_blank(url: str, name: str) -> None:
    assert not search(url, {name: "x" * 64})[0]
    for bad in ("x" * 65, "", "   ", "\t\n", 7, True, ["a"], {"a": "b"}):
        is_error, body = search(url, {name: bad})
        assert is_error and body["errorCategory"] == "validation", (name, bad)


@pytest.mark.parametrize("name", STRING_NAMES)
def test_a_refusal_never_echoes_the_value_or_the_name_of_a_bad_argument(
    url: str, name: str
) -> None:
    for args in (
        {name: [SENTINEL]},
        {name: {SENTINEL: SENTINEL}},
        {name: SENTINEL * 20},
        {SENTINEL: SENTINEL},
        {"weight_g_max": SENTINEL},
        {"price_max": SENTINEL},
        {"limit": SENTINEL},
    ):
        is_error, body, text = search_in(url, args)
        assert is_error, args
        assert SENTINEL not in text, args
        assert set(body) >= {"isError", "errorCategory", "isRetryable", "message"}
        assert body["isError"] is True and isinstance(body["message"], str)


def test_a_string_filter_ignores_case_and_edge_spaces_and_material_is_contained(url: str) -> None:
    _, plain = search(url, {"material": "wool", "limit": 20})
    _, loud = search(url, {"material": "  WOOL ", "limit": 20})
    assert plain == loud and plain["products"]
    expected = sorted(p.product_id for p in PUBLIC if "wool" in str(attr(p, "material")).casefold())
    assert ids(plain) == expected[:20]
    _, exact = search(url, {"pile": " LOW ", "limit": 20})
    assert ids(exact) == sorted(
        p.product_id for p in PUBLIC if str(attr(p, "pile")).casefold() == "low"
    )


def test_an_exact_filter_is_not_a_substring_filter(url: str) -> None:
    _, body = search(
        url, {"fill": "down", "limit": 20}
    )  # "duck down" and "down alternative" differ
    assert ids(body) == sorted(p.product_id for p in PUBLIC if attr(p, "fill") == "down")
    _, body = search(url, {"water_protection": "water", "limit": 20})
    assert body["products"] == []


def test_packable_is_a_strict_boolean_and_a_missing_attribute_matches_neither(url: str) -> None:
    for wanted in (True, False):
        _, body = search(url, {"packable": wanted, "limit": 20})
        expected = sorted(p.product_id for p in PUBLIC if attr(p, "packable") is wanted)
        assert ids(body) == expected[:20]
    assert any("packable" not in p.attributes for p in PUBLIC)
    for bad in ("true", "false", 1, 0, "yes", [True]):
        is_error, _ = search(url, {"packable": bad})
        assert is_error, bad


def test_filters_are_anded(url: str) -> None:
    _, a = search(url, {"department": "Jackets", "limit": 20})
    _, b = search(url, {"water_protection": "waterproof", "limit": 20})
    _, both = search(url, {"department": "Jackets", "water_protection": "waterproof", "limit": 20})
    assert set(ids(both)) == set(ids(a)) & set(ids(b))


def test_a_valid_empty_result_is_no_error(url: str) -> None:
    is_error, body = search(url, {"material": "unobtainium"})
    assert not is_error and body == {"products": [], "returned": 0, "more": False}


def test_limit_edges(url: str) -> None:
    for good in (1, 20):
        is_error, body = search(url, {"limit": good})
        assert not is_error and body["returned"] == good
    for bad in (0, -1, 21, True, 5.5, "5", [5]):
        is_error, body = search(url, {"limit": bad})
        assert is_error and body["errorCategory"] == "validation", bad


def test_more_is_false_when_the_set_is_exactly_the_limit(url: str) -> None:
    _, two = search(url, {"fill_power_min": 800, "limit": 2})
    assert two["returned"] == 2 and two["more"] is False
    _, one = search(url, {"fill_power_min": 800, "limit": 1})
    assert one["returned"] == 1 and one["more"] is True


# ---- the caller cannot widen what it sees --------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {"region": "UK"},
        {"currency": "GBP"},
        {"visibility": "internal"},
        {"audience": "staff"},
        {"include_internal": True},
        {"product_id": "P0009"},
        {"price": 100},
        {"in_stock": True},
        {"on_hand_min": 1},
    ],
)
def test_there_is_no_argument_for_region_visibility_or_audience(
    url: str, extra: dict[str, Any]
) -> None:
    is_error, body, text = search_in(url, {"price_max": 150, **extra})
    assert is_error and body["errorCategory"] == "validation"
    assert body["isRetryable"] is False
    for value in extra.values():
        assert str(value) not in body["message"]


def test_the_price_filter_uses_the_region_of_the_token_only() -> None:
    store = FixtureCatalog()
    for v in store.variants_of("P0001"):
        store.set_price(v.variant_id, "US", "1.00", "USD")
        store.set_price(v.variant_id, "UK", "500.00", "GBP")
    with running(CatalogServer(store, key=KEY, tools=TOOLS)) as live_url:
        _, us = search(live_url, {"price_max": 2, "limit": 20}, region="US")
        _, uk = search(live_url, {"price_max": 2, "limit": 20}, region="UK")
        _, uk_high = search(live_url, {"price_min": 400, "limit": 20}, region="UK")
    assert "P0001" in ids(us)
    assert "P0001" not in ids(uk)
    assert "P0001" in ids(uk_high)


def test_the_price_bounds_are_inclusive_to_the_cent_and_exact() -> None:
    store = FixtureCatalog()
    for v in store.variants_of("P0001"):
        store.set_price(v.variant_id, "US", "89.99", "USD")
    with running(CatalogServer(store, key=KEY, tools=TOOLS)) as live_url:
        for args, expected in (
            ({"price_min": 89.99, "price_max": 89.99}, True),
            ({"price_max": 89.99}, True),
            ({"price_min": 89.99}, True),
            ({"price_max": 89.98}, False),
            ({"price_min": 90}, False),
            ({"price_min": 90.0}, False),
            ({"price_max": 90}, True),
        ):
            is_error, body = search(live_url, {**args, "limit": 20})
            assert not is_error
            assert ("P0001" in ids(body)) is expected, args


def test_a_whole_number_price_as_int_or_float_means_the_same(url: str) -> None:
    _, as_int = search(url, {"price_max": 150, "limit": 20})
    _, as_float = search(url, {"price_max": 150.0, "limit": 20})
    assert as_int == as_float and as_int["products"]


@pytest.mark.parametrize(
    "bad",
    [0, -1, -0.01, 10000.01, 10001, 1.005, 0.001, 1e-9, 1e9, "150", "1e2", True, False, [150]],
)
def test_a_bad_price_is_refused_for_either_bound(url: str, bad: Any) -> None:
    for key in ("price_min", "price_max"):
        is_error, body, text = search_in(url, {key: bad})
        assert is_error, (key, bad)
        assert body["errorCategory"] == "validation" and body["isRetryable"] is False
        assert str(bad) not in body["message"] or str(bad) in ("0", "-1", "True", "False")


@pytest.mark.parametrize("good", [0.01, 1, 99.99, 150, 10000, 10000.0])
def test_a_good_price_is_accepted_for_either_bound(url: str, good: float) -> None:
    for key in ("price_min", "price_max"):
        assert not search(url, {key: good})[0], (key, good)


def test_a_price_filter_without_a_price_in_the_region_does_not_match() -> None:
    store = FixtureCatalog()
    with running(CatalogServer(store, key=KEY, tools=TOOLS)) as live_url:
        _, body = search(live_url, {"price_max": 10000, "limit": 20}, region="US")
    assert "P0009" not in ids(body)
    assert body["products"]


def test_a_price_bound_that_is_not_a_finite_number_is_refused() -> None:
    """JSON null is how a transport may carry inf or nan, so this pins the check itself."""
    from northwind_common.errors import ToolError
    from northwind_mcp_catalog.tools import _price_bound

    for bad in (float("inf"), float("-inf"), float("nan")):
        with pytest.raises(ToolError) as refused:
            _price_bound({"price_max": bad}, "price_max")
        assert refused.value.category == "validation"


def test_card_data_in_any_filter_is_refused_and_never_echoed(url: str) -> None:
    for name in ("text", "brand", "colour", "pile", "material", "fill", "country_of_origin"):
        for card in ("4242 4242 4242 4242", "4242424242424242", "4242-4242-4242-4242"):
            is_error, body, text = search_in(url, {name: f"x {card}"})
            assert is_error, (name, card)
            assert "4242" not in text, (name, card)
