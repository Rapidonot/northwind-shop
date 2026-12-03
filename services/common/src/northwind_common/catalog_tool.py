"""The catalog tools' output contract between mcp-catalog and the assistant (row #12; hard rule 6).

The server (`northwind_mcp_catalog`) labels every successful result, and the assistant reads live
price and stock values back with the same code, so neither depends on the other (as with
`rag_tool`). What the model sees for a success is

    <catalog_data tool="get_price">
    {"amount":"89.00","currency":"USD",...}
    </catalog_data>

The JSON is ASCII (non-ASCII is `\\uXXXX`), its strings are NFKC-normalised first, and `<`, `>`
and `&` are escaped as `\\u003c`, `\\u003e` and `\\u0026`, so no value, however it was written,
can close the tag or open another one (#10b security review L6). Errors are not labelled: they
are the fixed structured envelope, which holds no free text.

Row #16 (CHK-01): the cart tools live on the same server and use the same label. One error carries a
second content block: an out-of-stock add is the fixed envelope, then one labelled block with the
server's alternatives (`cart` in `northwind_mcp_catalog`). The envelope stays first and alone in its
block.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, Literal

from northwind_common.errors import ENVELOPE_KEYS
from northwind_common.mcp_token import CATALOG_SERVER
from northwind_common.tool_scopes import CART_TOOLS, CATALOG_READ_TOOLS

SERVER_NAME = CATALOG_SERVER
TAG = "catalog_data"
TOOL_NAMES = tuple(sorted(CATALOG_READ_TOOLS | CART_TOOLS))  # cart: row #16
ALLOWED_TOOLS = tuple(f"mcp__{SERVER_NAME}__{name}" for name in TOOL_NAMES)
PRICE_TOOL = f"mcp__{SERVER_NAME}__get_price"
STOCK_TOOL = f"mcp__{SERVER_NAME}__check_stock"
SEARCH_TOOL = f"mcp__{SERVER_NAME}__search_products"  # row #36 PR 2: full-set counts only
CART_TOOL_NAMES = frozenset(f"mcp__{SERVER_NAME}__{name}" for name in CART_TOOLS)
# Row #16: the only error codes whose result carries a labelled block, after the envelope.
REFUSAL_CODES = frozenset({"out_of_stock", "insufficient_stock"})
# How a reader joins a result's text blocks before `labelled_result`: one block is unchanged.
BLOCK_SEPARATOR = "\n"

# Row #36 PR 2, item 31 (the user's decision, plan 2026-11-28): the stock level `check_stock`
# reports beside the count, from this code constant, never a model judgment, so the output check can
# verify "Low stock" with the same function. 1 to LOW_STOCK_AT units on hand is low; the user may
# change it (it changes the tool's results, so recorded turns that read a level go stale).
LOW_STOCK_AT = 5
StockLevel = Literal["in_stock", "low_stock", "out_of_stock"]


def stock_level(on_hand: int) -> StockLevel:
    if on_hand < 0:
        raise ValueError("no stock level for a negative count")
    if on_hand == 0:
        return "out_of_stock"
    return "low_stock" if on_hand <= LOW_STOCK_AT else "in_stock"


_LABELLED = re.compile(
    rf'\A<{TAG} tool="(?P<tool>[a-z_]{{1,32}})">\n(?P<body>[^<>&]*)\n</{TAG}>\Z', re.ASCII
)


def _normalised(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFKC", value)
    if isinstance(value, dict):
        return {_normalised(k): _normalised(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_normalised(v) for v in value]
    return value


def label(tool: str, value: Any) -> str:
    """A success result as the model sees it."""
    if tool not in TOOL_NAMES:
        raise ValueError("unknown catalog tool")
    body = json.dumps(_normalised(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    body = body.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<{TAG} tool="{tool}">\n{body}\n</{TAG}>'


def unlabel(text: str) -> tuple[str, Any] | None:
    """The tool name and value of a labelled result, or None for anything else (an error envelope,
    text that is not exactly one label, a body that is not JSON)."""
    found = _LABELLED.match(text)
    if found is None or found["tool"] not in TOOL_NAMES:
        return None
    try:
        return found["tool"], json.loads(found["body"])
    except ValueError:
        return None


def labelled_result(text: str, is_error: bool) -> tuple[str, Any] | None:
    """The labelled value in a catalog or cart result, read the same way by the assistant and the
    evals (row #16). A success is exactly one label (`unlabel`). An error carries one only when it
    is a cart stock refusal: the fixed envelope, alone on the first line, with a code in
    `REFUSAL_CODES`, then `BLOCK_SEPARATOR` and exactly one label. Anything else is None."""
    if not is_error:
        return unlabel(text)
    head, separator, rest = text.partition(BLOCK_SEPARATOR)
    if not separator:
        return None
    try:
        envelope = json.loads(head)
    except ValueError:
        return None
    if (
        not isinstance(envelope, dict)
        or set(envelope) != ENVELOPE_KEYS
        or envelope.get("isError") is not True
        or envelope.get("code") not in REFUSAL_CODES
    ):
        return None
    return unlabel(rest)
