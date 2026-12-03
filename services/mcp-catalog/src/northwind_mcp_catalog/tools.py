"""The five catalog tools (CC-10, row #10b; PRD §7; hard rules 1, 2, 7, 10), and the registry that
also holds the four cart tools (row #16, CHK-01: `northwind_mcp_catalog.cart`).

All five catalog tools are read-only. The caller comes only from the token: the audience decides
what is visible, and the region decides price and stock. No schema takes a caller key.

**Visibility (hard rule 7, RAG-11).** A shopper sees only `public` records. A variant is visible
only when its product is too. For a shopper, an internal product or variant gets exactly the result
an unknown ID gets, so a refusal reveals nothing (P0009 and its canary never appear). Search leaves
internal products out. A staff caller sees them; no staff agent is scoped to these tools yet.

**Live values (hard rule 2).** `get_price` and `check_stock` read the live store on every call,
never the index.

**Arguments (decision D3).**
- Card data anywhere in them is refused first, before any lookup or log.
- An unknown key is refused, unlike mcp-rag, where extra keys stay ignored.
- Every value is type- and length-checked.
- No error text echoes an argument.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

import mcp.types as t

from northwind_common import catalog_tool
from northwind_common.cards import holds_card_data
from northwind_common.errors import ToolError
from northwind_common.mcp_token import Claims
from northwind_mcp_catalog.live import Product, Variant
from northwind_mcp_catalog.server import CatalogServer, ToolSpec, json_result

SEARCH_PRODUCTS = "search_products"
GET_PRODUCT = "get_product"
GET_VARIANT = "get_variant"
CHECK_STOCK = "check_stock"
GET_PRICE = "get_price"

PRODUCT_ID = re.compile(r"P\d{4}", re.ASCII)
VARIANT_ID = re.compile(r"P\d{4}(?:-[A-Z0-9]{1,16}){1,4}", re.ASCII)
MAX_FILTER_CHARS = 64
MAX_LIMIT = 20
DEFAULT_LIMIT = 10
SEARCH_FILTERS = (
    "text",
    "category",
    "department",
    "subcategory",
    "brand",
    "gender",
    "colour",
    "size",
    "fit",
)
# Row #36 PR 2 (the user's stop 5 yes after the advisor's RAG sweep, 2026-11-28): read-only filters
# over product attributes and the live price, so a list question with a condition gets the whole
# matching set. Numbers are `<name>_min` / `<name>_max` bounds, inclusive; strings match exactly,
# case folded, except `material`, which is contained text; `packable` is a boolean. A product
# without the attribute matches no filter on it. The result never holds a value of any of them.
NUMBER_ATTRIBUTES = (
    "weight_g",
    "fill_power",
    "thread_count",
    "gsm",
    "pocket_depth_in",
    "inseam_in",
    "waterproof_rating_mm",
    "upf",
)
MAX_ATTRIBUTE_NUMBER = 100_000
_EXTREME = {"min": "lowest", "max": "highest"}
NUMBER_FILTERS = tuple(f"{name}_{end}" for name in NUMBER_ATTRIBUTES for end in ("min", "max"))
EXACT_ATTRIBUTES = ("country_of_origin", "pile", "water_protection", "insulation", "fill")
CONTAINED_ATTRIBUTES = ("material",)
BOOLEAN_ATTRIBUTES = ("packable",)
# The live price in the token's region's currency (hard rule 2), as a shopper writes it: at most
# 10,000.00 with at most two decimals. Read through `live.eligible_products`, never the index.
PRICE_FILTERS = ("price_min", "price_max")
MAX_PRICE = 10_000
ATTRIBUTE_FILTERS = frozenset(
    {*NUMBER_FILTERS, *EXACT_ATTRIBUTES, *CONTAINED_ATTRIBUTES, *BOOLEAN_ATTRIBUTES, *PRICE_FILTERS}
)


def _error(category: Any, code: str, message: str) -> ToolError:
    return ToolError(category, False, code, message)


def card_data_refused() -> ToolError:
    return _error(
        "validation",
        "card_data_refused",
        "Card details cannot be sent to a catalog tool. Payment happens only in the secure "
        "payment form.",
    )


def unknown_argument() -> ToolError:
    return _error(
        "validation", "unknown_argument", "The request has an argument this tool does not take."
    )


def invalid_argument() -> ToolError:
    return _error("validation", "invalid_argument", "An argument has the wrong type or length.")


def invalid_product_id() -> ToolError:
    return _error("validation", "invalid_product_id", "The product ID is malformed.")


def invalid_variant_id() -> ToolError:
    return _error("validation", "invalid_variant_id", "The variant ID is malformed.")


def product_not_found() -> ToolError:
    return _error("validation", "not_found", "No product with that ID.")


def variant_not_found() -> ToolError:
    return _error("validation", "not_found", "No variant with that ID.")


def not_sold_in_region() -> ToolError:
    return _error("business", "not_sold_in_region", "This variant is not sold in your region.")


def region_required() -> ToolError:
    return _error(
        "validation", "region_required", "This caller has no region to price or stock in."
    )


# ---- argument checks ---------------------------------------------------------------------------


def _checked(args: Mapping[str, Any], allowed: frozenset[str]) -> Mapping[str, Any]:
    if holds_card_data(args):
        raise card_data_refused()
    if any(not isinstance(key, str) or key not in allowed for key in args):
        raise unknown_argument()
    return args


def _id(args: Mapping[str, Any], key: str, pattern: re.Pattern[str], bad: ToolError) -> str:
    value = args.get(key)
    if not isinstance(value, str) or len(value) > 80 or not pattern.fullmatch(value):
        raise bad
    return value


def _sees(claims: Claims, visibility: str) -> bool:
    """Only `public` passes for a shopper; any other value, known or not, is hidden."""
    return visibility == "public" or claims.aud == "staff"


def _visible_product(server: CatalogServer, claims: Claims, product_id: str) -> Product | None:
    product = server.catalog.product(product_id)
    return product if product is not None and _sees(claims, product.visibility) else None


def _visible_variant(server: CatalogServer, claims: Claims, variant_id: str) -> Variant | None:
    variant = server.catalog.variant(variant_id)
    if variant is None or not _sees(claims, variant.visibility):
        return None
    if _visible_product(server, claims, variant.product_id) is None:
        return None
    return variant


# ---- views -------------------------------------------------------------------------------------


def _summary(product: Product) -> dict[str, Any]:
    return {
        "product_id": product.product_id,
        "name": product.name,
        "brand": product.brand,
        "category": product.category,
        "department": product.department,
        "subcategory": product.subcategory,
    }


def _variant_view(variant: Variant) -> dict[str, Any]:
    return {
        "variant_id": variant.variant_id,
        "product_id": variant.product_id,
        "sku": variant.sku,
        "colour": variant.colour,
        "colour_family": variant.colour_family,
        "fit": variant.fit,
        "size": variant.size,
    }


def _fold(value: str) -> str:
    return value.strip().casefold()


def _word_in(word: str, haystack: str) -> bool:
    """Row #37, D2: a word, or its singular ("jackets", "dresses"), is part of the haystack."""
    if word in haystack:
        return True
    if word.endswith("es") and len(word) > 3 and word[:-2] in haystack:
        return True
    return word.endswith("s") and len(word) > 2 and word[:-1] in haystack


def _text_matches(product: Product, text: str) -> bool:
    """Row #37, D2 (EV-179): every word of `text` is part of the product's name, subcategory (`_`
    read
    as a space), department or brand. The old whole-text name match is kept: each word of a part of
    the name is a part of the name."""
    haystack = " ".join(
        _fold(value or "").replace("_", " ")
        for value in (product.name, product.subcategory, product.department, product.brand)
    )
    words = text.split()
    return bool(words) and all(_word_in(word, haystack) for word in words)


def _sold_in_region(server: CatalogServer, claims: Claims, product: Product) -> bool:
    """Row #37, D3 (EV-182, EV-194; RAG-11): sold in the token's region by `get_price`'s rule, a
    visible variant with a live price there. A caller with no region is not narrowed (none can
    call `search_products` today)."""
    region = claims.region
    if region is None:
        return True
    return any(
        _sees(claims, v.visibility) and server.catalog.price(v.variant_id, region) is not None
        for v in server.catalog.variants_of(product.product_id)
    )


def _matches(product: Product, filters: Mapping[str, str], *, text_words: bool = False) -> bool:
    """Every filter must match; a field the product does not have (null, as `gender` is for home
    goods) matches no filter value. `text_words` (row #37, D2, `search_products` only): `text` is
    read word by word over the name and type; otherwise, as the portal's browse reads it, the whole
    text is part of the name."""
    fields: dict[str, str | None] = {
        "category": product.category,
        "department": product.department,
        "subcategory": product.subcategory,
        "brand": product.brand,
        "gender": product.gender,
    }
    lists = {"colour": product.colours, "size": product.sizes, "fit": product.fits}
    for key, wanted in filters.items():
        if key == "text":
            found = _text_matches(product, wanted) if text_words else wanted in _fold(product.name)
            if not found:
                return False
        elif key in fields:
            value = fields[key]
            if value is None or _fold(value) != wanted:
                return False
        elif wanted not in {_fold(v) for v in lists[key]}:
            return False
    return True


# Row #36 PR 2 (the advisor's re-look, 2026-11-28): each match's visible variant IDs, so a list
# answer prices one per product without a `get_product` round. IDs only, never a price or a count;
# narrowed to the colour, size and fit filters when given; at most this many per product.
MAX_VARIANT_IDS = 40


def _variant_ids(
    server: CatalogServer,
    claims: Claims,
    product: Product,
    filters: Mapping[str, str],
    bounds: tuple[int | None, int | None] = (None, None),
) -> list[str]:
    """security-reviewer L4 (2026-11-29): with a price filter, only the variants whose live price in
    the token's region is within it, as `eligible_products` reads a price."""
    from northwind_common.tool_scopes import REGION_CURRENCY

    wanted = {key: filters[key] for key in ("colour", "size", "fit") if key in filters}
    low, high = bounds
    currency = REGION_CURRENCY.get(claims.region or "")

    def priced(variant_id: str) -> bool:
        if low is None and high is None:
            return True
        price = server.catalog.price(variant_id, claims.region or "")
        if price is None or price.currency != currency:
            return False
        return (low is None or price.minor_units >= low) and (
            high is None or price.minor_units <= high
        )

    kept = [
        v.variant_id
        for v in server.catalog.variants_of(product.product_id)
        if _sees(claims, v.visibility)
        and all(_fold(getattr(v, key) or "") == value for key, value in wanted.items())
        and priced(v.variant_id)
    ]
    return kept[:MAX_VARIANT_IDS]


def _attribute_filters(args: Mapping[str, Any]) -> dict[str, Any]:
    """The attribute filters, each checked and bounded; any bad value is `invalid_argument`, which
    never echoes it."""
    wanted: dict[str, Any] = {}
    for name in NUMBER_ATTRIBUTES:
        low, high = args.get(f"{name}_min"), args.get(f"{name}_max")
        for value in (low, high):
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= MAX_ATTRIBUTE_NUMBER
            ):
                raise invalid_argument()
        if low is not None and high is not None and low > high:
            raise invalid_argument()
        if low is not None or high is not None:
            wanted[name] = (low, high)
    for name in (*EXACT_ATTRIBUTES, *CONTAINED_ATTRIBUTES):
        if name not in args:
            continue
        value = args[name]
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_FILTER_CHARS:
            raise invalid_argument()
        wanted[name] = _fold(value)
    for name in BOOLEAN_ATTRIBUTES:
        if name in args:
            if not isinstance(args[name], bool):
                raise invalid_argument()
            wanted[name] = args[name]
    return wanted


def _has_attributes(product: Product, wanted: Mapping[str, Any]) -> bool:
    attributes = product.attributes
    for name, condition in wanted.items():
        value = attributes.get(name)
        if name in NUMBER_ATTRIBUTES:
            if isinstance(value, bool) or not isinstance(value, int):
                return False
            low, high = condition
            if (low is not None and value < low) or (high is not None and value > high):
                return False
        elif name in BOOLEAN_ATTRIBUTES:
            if value is not condition:
                return False
        elif not isinstance(value, str):
            return False
        elif name in CONTAINED_ATTRIBUTES:
            if condition not in _fold(value):
                return False
        elif _fold(value) != condition:
            return False
    return True


def _price_bound(args: Mapping[str, Any], key: str) -> int | None:
    """A price as the shopper writes it, in minor units: above 0, at most `MAX_PRICE`, at most two
    decimals; never a boolean or a string."""
    value = args.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise invalid_argument()
    try:
        cents = Decimal(str(value)) * 100  # the number as written, not its binary float
    except InvalidOperation:
        raise invalid_argument() from None
    if cents != cents.to_integral_value() or not 0 < cents <= MAX_PRICE * 100:
        raise invalid_argument()
    return int(cents)


def _priced(server: CatalogServer, claims: Claims, args: Mapping[str, Any]) -> set[str] | None:
    """The products with a variant whose live price in the token's region is within the bounds,
    or None with no price filter (hard rule 2: the live store, read on this call)."""
    from northwind_common.tool_scopes import REGION_CURRENCY
    from northwind_mcp_catalog.live import eligible_products as live_eligible

    low, high = _price_bound(args, "price_min"), _price_bound(args, "price_max")
    if low is None and high is None:
        return None
    if low is not None and high is not None and low > high:
        raise invalid_argument()
    region = claims.region
    if region is None or region not in REGION_CURRENCY:
        raise region_required()
    return set(
        live_eligible(
            server.catalog,
            region,
            currency=REGION_CURRENCY[region],
            price_min=low,
            price_max=high,
        )
    )


# ---- handlers ----------------------------------------------------------------------------------


async def search_products(
    server: CatalogServer, claims: Claims, args: Mapping[str, Any]
) -> t.CallToolResult:
    _checked(args, frozenset({*SEARCH_FILTERS, *ATTRIBUTE_FILTERS, "limit"}))
    filters: dict[str, str] = {}
    for key in SEARCH_FILTERS:
        if key not in args:
            continue
        value = args[key]
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_FILTER_CHARS:
            raise invalid_argument()
        filters[key] = _fold(value)
    limit = args.get("limit", DEFAULT_LIMIT)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise invalid_argument()
    wanted = _attribute_filters(args)
    priced = _priced(server, claims, args)
    bounds = (_price_bound(args, "price_min"), _price_bound(args, "price_max"))
    found = [
        p
        for p in server.catalog.products()
        if _sees(claims, p.visibility)
        and _matches(p, filters, text_words=True)
        and _sold_in_region(server, claims, p)
        and _has_attributes(p, wanted)
        and (priced is None or p.product_id in priced)
    ]
    if priced is not None:
        # The scoped re-review R4: the price and the colour, size or fit hold for one variant.
        found = [p for p in found if _variant_ids(server, claims, p, filters, bounds)]
    return json_result(
        SEARCH_PRODUCTS,
        {
            "products": [
                {**_summary(p), "variant_ids": _variant_ids(server, claims, p, filters, bounds)}
                for p in found[:limit]
            ],
            "returned": min(len(found), limit),
            "more": len(found) > limit,
        },
    )


async def get_product(
    server: CatalogServer, claims: Claims, args: Mapping[str, Any]
) -> t.CallToolResult:
    _checked(args, frozenset({"product_id"}))
    product_id = _id(args, "product_id", PRODUCT_ID, invalid_product_id())
    product = _visible_product(server, claims, product_id)
    if product is None:
        raise product_not_found()
    variants = [
        v.variant_id
        for v in server.catalog.variants_of(product.product_id)
        if _sees(claims, v.visibility)
    ]
    return json_result(
        GET_PRODUCT,
        {
            **_summary(product),
            "gender": product.gender,
            "description": product.description,
            "attributes": dict(product.attributes),
            "colours": list(product.colours),
            "sizes": list(product.sizes),
            "fits": list(product.fits),
            "regions": list(product.regions),
            "care_guide_id": product.care_guide_id,
            "size_guide_id": product.size_guide_id,
            "variant_ids": variants,
        },
    )


async def get_variant(
    server: CatalogServer, claims: Claims, args: Mapping[str, Any]
) -> t.CallToolResult:
    _checked(args, frozenset({"variant_id"}))
    variant_id = _id(args, "variant_id", VARIANT_ID, invalid_variant_id())
    variant = _visible_variant(server, claims, variant_id)
    if variant is None:
        raise variant_not_found()
    return json_result(GET_VARIANT, _variant_view(variant))


def _priced_variant(server: CatalogServer, claims: Claims, args: Mapping[str, Any]) -> str:
    """The variant ID, once it is visible to the caller and the caller has a region."""
    _checked(args, frozenset({"variant_id"}))
    variant_id = _id(args, "variant_id", VARIANT_ID, invalid_variant_id())
    if _visible_variant(server, claims, variant_id) is None:
        raise variant_not_found()
    if claims.region is None:
        raise region_required()
    return variant_id


async def get_price(
    server: CatalogServer, claims: Claims, args: Mapping[str, Any]
) -> t.CallToolResult:
    variant_id = _priced_variant(server, claims, args)
    region = claims.region or ""
    price = server.catalog.price(variant_id, region)  # live, on every call
    if price is None:
        raise not_sold_in_region()
    return json_result(
        GET_PRICE,
        {
            "variant_id": variant_id,
            "region": region,
            "amount": price.amount,
            "currency": price.currency,
        },
    )


async def check_stock(
    server: CatalogServer, claims: Claims, args: Mapping[str, Any]
) -> t.CallToolResult:
    variant_id = _priced_variant(server, claims, args)
    region = claims.region or ""
    # Sold in a region means priced there; stock with no row there is zero.
    if server.catalog.price(variant_id, region) is None:
        raise not_sold_in_region()
    on_hand = server.on_hand(variant_id, region)  # live, less live holds, on every call
    return json_result(
        CHECK_STOCK,
        {
            "variant_id": variant_id,
            "region": region,
            "on_hand": on_hand,
            "in_stock": on_hand > 0,
            # Row #36 PR 2, item 31: from the code constant, so the output check can verify it.
            "stock_level": catalog_tool.stock_level(on_hand),
        },
    )


# ---- registry ----------------------------------------------------------------------------------


def _string(description: str, max_length: int = MAX_FILTER_CHARS) -> dict[str, Any]:
    return {"type": "string", "minLength": 1, "maxLength": max_length, "description": description}


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


VARIANT_SCHEMA = _schema(
    {"variant_id": _string("A variant ID, e.g. P0001-BLK-REG-M.", 80)}, ["variant_id"]
)

_READ_ONLY = t.ToolAnnotations(read_only_hint=True, open_world_hint=False)

DESCRIPTIONS = {
    SEARCH_PRODUCTS: (
        "Find products sold in the shopper's region by structured filters: text (words from the "
        "product's name or type; every word must match), category, department, subcategory, "
        "brand, gender, colour, size, fit; attribute "
        "bounds as <name>_min and <name>_max for weight_g, fill_power, thread_count, gsm, "
        "pocket_depth_in, inseam_in, waterproof_rating_mm and upf; country_of_origin, pile, "
        "water_protection, insulation and fill (exact), material (contained text) and packable "
        "(true or false); price_min and price_max in the shopper's own currency, from the live "
        "price; limit 1-20 (default 10). Filters match exactly, ignoring case, and a product "
        "without an attribute matches no filter on it. Returns product summaries with IDs and each "
        "product's variant_ids (narrowed by colour, size and fit), no prices and no attribute "
        "values, and more: true when there are more matches than limit. "
        "Use it first for a list question with a condition, and to find candidates before "
        "get_product. Do not use it to quote prices or stock (use get_price and check_stock) or "
        "for questions about care, fit or policies (use retrieve_context). Example: "
        '{"subcategory": "rain_shell", "weight_g_max": 320, "price_max": 150}.'
    ),
    GET_PRODUCT: (
        "Get one product's catalog record by product ID: name, brand, description, attributes, "
        "colours, sizes, fits, regions sold in, guide IDs and variant IDs. Use it after "
        "search_products. Do not use it for prices or stock, which it never returns. Example: "
        '{"product_id": "P0001"}.'
    ),
    GET_VARIANT: (
        "Get one variant (a product in one colour, fit and size) by variant ID: SKU, colour, fit "
        "and size. Use it to confirm which variant a shopper means. Do not use it for prices or "
        'stock. Example: {"variant_id": "P0001-BLK-REG-M"}.'
    ),
    CHECK_STOCK: (
        "Check live stock for one variant in the shopper's own region: units on hand, whether it "
        "is in stock, and stock_level (in_stock, low_stock or out_of_stock). Tell the shopper the "
        "level as In stock, Low stock or Out of stock, never the units on hand; use the units only "
        "to answer whether a quantity they ask for is there. Always use this for availability; "
        "never answer stock from memory or retrieved text. Not for other regions: the region comes "
        "from the session. Example: "
        '{"variant_id": "P0001-BLK-REG-M"}.'
    ),
    GET_PRICE: (
        "Get the live price of one variant in the shopper's own region: amount and currency. "
        "Always use this for prices; never quote a price from memory or retrieved text. Not for "
        "other regions: the region comes from the session. Example: "
        '{"variant_id": "P0001-BLK-REG-M"}.'
    ),
}

SCHEMAS = {
    SEARCH_PRODUCTS: _schema(
        {
            "text": _string("Words from the product's name or type, e.g. 'rain jacket'."),
            "category": _string("e.g. 'apparel' or 'home'."),
            "department": _string("e.g. 'Jackets'."),
            "subcategory": _string("e.g. 'rain_shell'."),
            "brand": _string("e.g. 'Tidewick'."),
            "gender": _string("e.g. 'unisex'."),
            "colour": _string("e.g. 'Black'."),
            "size": _string("e.g. 'M'."),
            "fit": _string("e.g. 'regular'."),
            **{
                f"{name}_{end}": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": MAX_ATTRIBUTE_NUMBER,
                    "description": f"The {_EXTREME[end]} {name}, inclusive.",
                }
                for name in NUMBER_ATTRIBUTES
                for end in ("min", "max")
            },
            "country_of_origin": _string("e.g. 'Portugal'."),
            "pile": _string("e.g. 'low'."),
            "material": _string("Part of the material, e.g. 'wool'."),
            "water_protection": _string("e.g. 'waterproof'."),
            "insulation": _string("e.g. 'down'."),
            "fill": _string("e.g. 'duck down'."),
            "packable": {"type": "boolean"},
            "price_min": {
                "type": "number",
                "exclusiveMinimum": 0,
                "maximum": MAX_PRICE,
                "description": "The lowest live price, in the shopper's own currency.",
            },
            "price_max": {
                "type": "number",
                "exclusiveMinimum": 0,
                "maximum": MAX_PRICE,
                "description": "The highest live price, in the shopper's own currency.",
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT},
        },
        [],
    ),
    GET_PRODUCT: _schema({"product_id": _string("A product ID, e.g. P0001.", 16)}, ["product_id"]),
    GET_VARIANT: VARIANT_SCHEMA,
    CHECK_STOCK: VARIANT_SCHEMA,
    GET_PRICE: VARIANT_SCHEMA,
}

_HANDLERS = {
    SEARCH_PRODUCTS: search_products,
    GET_PRODUCT: get_product,
    GET_VARIANT: get_variant,
    CHECK_STOCK: check_stock,
    GET_PRICE: get_price,
}

READ_TOOLS: Mapping[str, ToolSpec] = {
    name: ToolSpec(
        tool=t.Tool(
            name=name,
            description=DESCRIPTIONS[name],
            input_schema=SCHEMAS[name],
            annotations=_READ_ONLY,
        ),
        handler=handler,
        reads_stock=name == CHECK_STOCK,
    )
    for name, handler in _HANDLERS.items()
}

# ---- row #11 (RAG-04): the server's own live filter, never offered to a model -------------------

ELIGIBLE_PRODUCTS = "eligible_products"
MAX_MINOR_UNITS = 1_000_000  # the query plan's own price range (row #11, MAX_MINOR)


def _bound(args: Mapping[str, Any], key: str) -> int | None:
    value = args.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= MAX_MINOR_UNITS:
        raise invalid_argument()
    return value


async def eligible_products(
    server: CatalogServer, claims: Claims, args: Mapping[str, Any]
) -> t.CallToolResult:
    """Which public products a price or stock filter keeps, in the token's region, from the live
    store (hard rule 2). Product IDs only. Scoped to `shopper-query`, the assistant server's own
    agent: no model holds a token for it (`tool_scopes`)."""
    from northwind_common.tool_scopes import REGION_CURRENCY
    from northwind_mcp_catalog.live import eligible_products as live_eligible

    _checked(args, frozenset({"price_min", "price_max", "in_stock"}))
    low, high = _bound(args, "price_min"), _bound(args, "price_max")
    if low is not None and high is not None and low > high:
        raise invalid_argument()
    in_stock = args.get("in_stock", False)
    if not isinstance(in_stock, bool):
        raise invalid_argument()
    region = claims.region
    if region is None or region not in REGION_CURRENCY:
        raise region_required()
    products = live_eligible(
        server.catalog,
        region,
        currency=REGION_CURRENCY[region],
        price_min=low,
        price_max=high,
        in_stock=in_stock,
        held=server.held(region) if in_stock else None,
    )
    # Plain JSON, not a `<catalog_data>` label: that format is for the model's own tools
    # (`catalog_tool.TOOL_NAMES`), and this one is never in a model's tool list.
    body = json.dumps({"region": region, "products": products}, separators=(",", ":"))
    return t.CallToolResult(content=[t.TextContent(type="text", text=body)], is_error=False)


QUERY_TOOLS: Mapping[str, ToolSpec] = {
    ELIGIBLE_PRODUCTS: ToolSpec(
        tool=t.Tool(
            name=ELIGIBLE_PRODUCTS,
            description=(
                "Product IDs whose live price in the caller's region is within the bounds (minor "
                "units) and, with in_stock, that have stock. IDs only, never a price or a count. "
                "Do not use it to quote a price or stock level: it is the server's own search "
                'filter, never offered to a model. Example: {"price_max": 5000, "in_stock": true}.'
            ),
            input_schema=_schema(
                {
                    "price_min": {"type": "integer", "minimum": 1, "maximum": MAX_MINOR_UNITS},
                    "price_max": {"type": "integer", "minimum": 1, "maximum": MAX_MINOR_UNITS},
                    "in_stock": {"type": "boolean"},
                },
                [],
            ),
            annotations=_READ_ONLY,
        ),
        handler=eligible_products,
        reads_stock=True,
    )
}

# Row #16 (CHK-01): the cart tools, on this server beside the live store whose stock they check
# (decision 0019). Imported last: `cart` uses the checks above.
from northwind_mcp_catalog.cart import CART_SPECS  # noqa: E402

# SA-01 PR 1: the portal's own reads for the shop pages, scoped to `shopper-portal` only.
from northwind_mcp_catalog.portal import PORTAL_SPECS  # noqa: E402

TOOLS: Mapping[str, ToolSpec] = {**READ_TOOLS, **CART_SPECS, **QUERY_TOOLS, **PORTAL_SPECS}
