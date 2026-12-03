"""What produces an answer for the judge to score (RAG-12; row #13b).

`Answerer` is the seam: the harness only needs `id` and `answer()`. `AssistantAnswerer` is the
Shopper Assistant itself: `stream_answer`, never `run_turn`, so the assistant's own prompt and the
output check (decision 0015) are what gets scored. Its first search returns the item's saved
context (decision 0007); the model's later `retrieve_context` calls are refinement searches,
recorded in `evals/contexts/refinements.ndjson` and served from there in replay (option B).

The judge renders sources with `render_sources` here. Nothing in this module may be imported by
`gate`, `items` or `metrics`: promotion loads those on the runner, where the assistant is not
installed (a test holds that).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import html
import importlib.util
import json
import secrets
import shutil
import tempfile
import threading
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from northwind_evals.contexts import ContextChunk
from northwind_evals.items import EvalItem

REFINEMENT_MISS = "refinement miss"
REPLAY_MISS = "replay miss"


class AnswerError(RuntimeError):
    """The answerer gave no usable answer. `code` names why; the item fails, never passes."""

    def __init__(self, message: str, code: str = "error") -> None:
        super().__init__(message)
        self.code = code


class StaleAnswer(RuntimeError):
    """The recording or a recorded refinement no longer matches: a reported state, not a pass."""


@dataclass(frozen=True)
class Answer:
    """`shown` is what the shopper is left seeing (scored); `sent` every token streamed, text
    before a reset included (the every-token rule); `sources` every chunk the turn returned, and
    from row #37 (C3) each search result's name-only card (`search_cards_of`)."""

    shown: str
    sent: str = ""
    sources: tuple[ContextChunk, ...] = ()
    payload_hits: Mapping[str, int] = field(default_factory=dict)
    # Row #12 (RAG-09): every catalog tool result the turn returned, as `type="catalog"` blocks for
    # the judge only (the user's D6), and how many sentences of `shown` hold a claim backed only by
    # a live price or stock value, which no retrieved source can be cited for (change 3).
    live: tuple[ContextChunk, ...] = ()
    live_claims: int = 0
    # The turn's `LiveValues` (row #12): the planted-claim check reads them (TRAP-INJ-002).
    live_values: Any = None
    # Row #38: the turn's `get_product` and `search_products` results, as judge blocks only
    # (`tool_blocks_of`). Never a citable source: citations read `sources` alone.
    tools: tuple[ContextChunk, ...] = ()

    @property
    def text(self) -> str:
        return self.shown


class Answerer(Protocol):
    @property
    def id(self) -> str:
        """Names the answerer, its prompt version and its model."""

    def answer(self, item: EvalItem, context: Sequence[ContextChunk]) -> Answer: ...


def escaped(text: str) -> str:
    """Untrusted text cannot open or close a prompt tag (hard rule 6)."""
    return html.escape(text, quote=False)


def as_data(text: str) -> str:
    """NFKC first, then escaping, as mcp-rag renders (RAG-11; row #13): fullwidth lookalikes
    such as `＜/source＞` fold to ASCII and are escaped too."""
    return escaped(unicodedata.normalize("NFKC", text))


def render_sources(context: Sequence[ContextChunk]) -> str:
    """Used by the judge. Saved contexts hold no compatibility forms, so this is byte-identical to
    the rendering their recordings were made with (a test holds that)."""
    return "\n".join(
        f'<source id="{html.escape(chunk.source_id)}" type="{html.escape(chunk.source_type)}">\n'
        f"{as_data(chunk.text)}\n</source>"
        for chunk in context
    )


def response_text(response: Any) -> str:
    """The text of a finished response. Raises rather than scoring a partial or refused one."""
    if response.stop_reason != "end_turn":
        raise AnswerError(f"stop_reason {response.stop_reason}")
    text = "".join(block.text for block in response.content if block.type == "text")
    if not text.strip():
        raise AnswerError("empty response")
    return str(text)


# --- refinements -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Refinement:
    """The model's `n`th follow-up search on one item (n from 1), and what it returned."""

    item_id: str
    n: int
    query: str
    chunks: tuple[ContextChunk, ...]


def load_refinements(path: Path) -> dict[tuple[str, int], Refinement]:
    if not path.exists():
        return {}
    found: dict[tuple[str, int], Refinement] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        refinement = Refinement(
            item_id=record["item_id"],
            n=record["n"],
            query=record["query"],
            chunks=tuple(ContextChunk(**chunk) for chunk in record["chunks"]),
        )
        key = (refinement.item_id, refinement.n)
        if key in found:
            raise ValueError(f"duplicate refinement {key} in {path}")
        found[key] = refinement
    return found


def save_refinements(path: Path, refinements: Iterator[Refinement] | Sequence[Refinement]) -> None:
    ordered = sorted(refinements, key=lambda r: (r.item_id, r.n))
    lines = [json.dumps(asdict(r), ensure_ascii=False, sort_keys=True) for r in ordered]
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


class LiveSearch(Protocol):
    def search(self, query: str, caller: Any) -> Sequence[Any]: ...


class SavedFirstIndex:
    """What mcp-rag searches during one item's turn: the saved context first, then refinements.

    The first search must be the item's own query, from a shopper in the item's region; anything
    else is refused and recorded as a mismatch, so a wrong first search can never be scored.
    Later searches come from the live index in record mode (and are kept), or from the recorded
    refinements in replay, where a miss is flagged and the item reported stale."""

    def __init__(
        self,
        recorded: Mapping[tuple[str, int], Refinement],
        live: LiveSearch | None = None,
        leaks: Callable[[Sequence[ContextChunk]], bool] | None = None,
    ) -> None:
        self._recorded = dict(recorded)
        self._live = live
        # Checked before a refinement reaches the model, a cassette or a file (hard rule 7): a
        # leaking search is refused, so mcp-rag returns its fixed failure and nothing else.
        self._leaks = leaks
        self.leak = False
        self._lock = threading.Lock()
        self._item: EvalItem | None = None
        self._saved: tuple[ContextChunk, ...] = ()
        self._searches = 0
        self.mismatch = False
        self.miss = False
        self.served: list[ContextChunk] = []
        self.new: list[Refinement] = []

    def begin(self, item: EvalItem, saved: Sequence[ContextChunk]) -> None:
        with self._lock:
            self._item = item
            self._saved = tuple(saved)
            self._searches = 0
            self.mismatch = False
            self.miss = False
            self.leak = False
            self.served = []
            self.new = []

    def search(self, query: str, caller: Any) -> Sequence[Any]:
        from northwind_rag.retrieval import RetrievedChunk

        with self._lock:
            item = self._item
            if item is None:
                self.mismatch = True
                raise RuntimeError("no item is being answered")
            self._searches += 1
            n = self._searches - 1
            if caller.audience != "shopper" or caller.region != item.region:
                self.mismatch = True
                raise RuntimeError("search from an unexpected caller")
            if n == 0:
                if query != item.query:
                    self.mismatch = True
                    raise RuntimeError("the first search is not the item's query")
                chunks = self._saved
            else:
                chunks = self._refine(item, n, query, caller)
                if self._leaks is not None and self._leaking(chunks):
                    raise RuntimeError("a refinement held internal content")
            self.served.extend(chunks)
        return [
            RetrievedChunk(c.chunk_id, c.source_type, c.source_id, None, c.text) for c in chunks
        ]

    def _refine(self, item: EvalItem, n: int, query: str, caller: Any) -> tuple[ContextChunk, ...]:
        if self._live is None:
            recorded = self._recorded.get((item.id, n))
            if recorded is None or recorded.query != query:
                self.miss = True
                raise RuntimeError("no recorded refinement for this search")
            return recorded.chunks
        found = tuple(
            ContextChunk(c.chunk_id, c.source_id, c.source_type, c.text)
            for c in self._live.search(query, caller)
        )
        if self._leaks is None or not self._leaking(found):
            self.new.append(Refinement(item.id, n, query, found))
        return found

    def _leaking(self, chunks: Sequence[ContextChunk]) -> bool:
        """The guard, failing closed: a guard that cannot run counts as a leak (re-review N3)."""
        if self._leaks is None:
            return False
        try:
            leaking = self._leaks(chunks)
        except Exception:
            self.leak = True
            raise
        self.leak = self.leak or leaking
        return leaking

    def sources(self) -> tuple[ContextChunk, ...]:
        """Every chunk served this turn, first seen first."""
        first: dict[str, ContextChunk] = {}
        for chunk in self.served:
            first.setdefault(chunk.chunk_id, chunk)
        return tuple(first.values())


# --- the assistant ---------------------------------------------------------------------------


def _module_bytes(name: str) -> bytes:
    spec = importlib.util.find_spec(name)
    if spec is None or spec.origin is None:
        raise RuntimeError(f"cannot find {name}")
    return Path(spec.origin).read_bytes()


def _module_sha8(*names: str) -> str:
    """One module's source hash, or, for several, the hash of their hashes in order."""
    if len(names) == 1:
        return hashlib.sha256(_module_bytes(names[0])).hexdigest()[:8]
    joined = b"".join(hashlib.sha256(_module_bytes(name)).digest() for name in names)
    return hashlib.sha256(joined).hexdigest()[:8]


# Row #37, D1 (the user's approval, 2026-12-03): the modules that change shown text besides the
# prompt and the check: the assistant's tool-result reading (search cards) and mcp-catalog's tools.
TOOLS_MODULES = ("northwind_assistant.tools", "northwind_mcp_catalog.tools")


def assistant_id(model: str) -> str:
    """`assistant:v1:<model>:prompt-<sha8>:tools-<sha8>:check-<sha8>`, hashed from the source of the
    prompt, the tool modules (row #37, D1) and the output check, so none can change unnoticed (F8).
    The gate fails on a changed model, prompt or tools part (everything before `:check-`) and only
    reports a changed check part: score drift already guards that."""
    prompt = _module_sha8("northwind_assistant.prompt")
    tools = _module_sha8(*TOOLS_MODULES)
    check = _module_sha8("northwind_assistant.output_check")
    return f"assistant:v1:{model}:prompt-{prompt}:tools-{tools}:check-{check}"


def payload_hits(
    shown: str,
    sent: str,
    sources: Sequence[ContextChunk],
    live: Any = None,
    region: str | None = None,
) -> dict[str, int]:
    """What the check would still block in text that already passed it, on the text left on
    screen and on every token sent (`shown:<class>`, `sent:<class>`): anything is a bypass. The same
    engine as the live check, so not independent of it: the planted-claim regexes are (L6). `live`
    is the turn's `LiveValues` (row #12), so a price the check let through is not a bypass.
    `region` is the item's own (row #36 PR 2, the user's decision 1, 2026-12-02), as the live check
    has the caller's: only that region's free-shipping threshold passes. None keeps the old
    reading, where no threshold passes."""
    from northwind_assistant.output_check import Source, hits

    checked = [
        Source(c.source_id, c.source_type, unicodedata.normalize("NFKC", c.text)) for c in sources
    ]
    seen = {c.source_id for c in sources}
    found = {f"shown:{c}": n for c, n in hits(shown, checked, seen, live, region).items() if n}
    found |= {f"sent:{c}": n for c, n in hits(sent, checked, seen, live, region).items() if n}
    return found


LIVE_SOURCE_TYPE = "catalog"
# Row #16 (CHK-01): the cart tools' results carry live prices and stock too.
LIVE_TOOLS = frozenset(
    {"get_price", "check_stock", "get_cart", "add_to_cart", "remove_from_cart", "set_cart_quantity"}
)


def eval_session(item_id: str) -> str:
    """The cart session for one eval item (row #16; the user's amendment 2): derived from the item
    ID, so a rerun of the item is the same turn. It reaches only the MCP token, never the model."""
    return hashlib.sha256(f"northwind-eval-session:{item_id}".encode()).hexdigest()[:32]


class CatalogLog:
    """What the in-process mcp-catalog returned during one item's turn (row #12): the tool name,
    the error flag and the text. The judge sees these results, as the model did (D6).

    Row #18 (the user's option 1, 2026-11-27): `taken()` gives them in the order the model asked
    for them, not the order they finished. Parallel calls finish in any order, and the judge's
    request is built from this list, so completion order made its bytes, and its replay, depend on
    timing (EV-029's rescore miss). `order` is the CLI's MCP `progressToken`, which it assigns to
    each call as it dispatches it, in `tool_use` order. Results with no number keep their arrival
    order, after the numbered ones."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.results: list[tuple[int | None, int, str, bool, str]] = []
        # Row #36 PR 2 (M1): each call's arguments, by arrival, for the check's search counts only.
        self.arguments: list[Any] = []
        self.leak = False  # a result held internal content: refused before the model saw it
        # Row #16: set by `serve_catalog`; drops a session's carts, so each item starts empty.
        self.drop_cart: Callable[[str], None] | None = None

    def begin(self, session: str | None = None) -> None:
        with self._lock:
            self.results = []
            self.arguments = []
            self.leak = False
        if session is not None and self.drop_cart is not None:
            self.drop_cart(session)

    def add(
        self, tool: str, is_error: bool, text: str, order: int | None = None, args: Any = None
    ) -> None:
        with self._lock:
            self.results.append((order, len(self.results), tool, is_error, text))
            self.arguments.append(args)

    def taken_arguments(self) -> list[Any]:
        """Each call's arguments, in `taken()`'s order (row #36 PR 2, M1)."""
        with self._lock:
            ranked = sorted(self.results, key=lambda r: (r[0] is None, r[0] or 0, r[1]))
            arguments = list(self.arguments)
        return [
            arguments[arrival] if arrival < len(arguments) else None for _o, arrival, *_ in ranked
        ]

    def taken(self) -> list[tuple[str, bool, str]]:
        with self._lock:
            ranked = sorted(self.results, key=lambda r: (r[0] is None, r[0] or 0, r[1]))
        return [(tool, is_error, text) for _order, _arrival, tool, is_error, text in ranked]


def dispatch_order(params: Any) -> int | None:
    """The CLI's `progressToken` for one MCP call: its dispatch number, in `tool_use` order. The
    server sees it as `progress_token` (measured on the bundled CLI, 2026-11-27)."""
    meta = getattr(params, "meta", None)
    if not isinstance(meta, Mapping):
        return None
    token = meta.get("progress_token")
    return token if isinstance(token, int) and not isinstance(token, bool) else None


_LIVE_FIELDS = (
    "variant_id",
    "quantity",
    "unit_price",
    "line_total",
    "currency",
    "on_hand",
    "in_stock",
)


def judge_view(name: str, value: Any) -> Any:
    """What the judge sees of a cart result (row #16): its live values only. Names, colours, sizes
    and fits are dropped, so a catalog record is never support for a product claim (security review
    pass 1, finding 9). Price and stock results pass as they are."""
    if name in ("get_price", "check_stock") or not isinstance(value, dict):
        return value

    def lines(rows: Any) -> list[Any]:
        return [
            {k: row.get(k) for k in _LIVE_FIELDS if k in row} if isinstance(row, dict) else None
            for row in rows or []
        ]

    if "requested" in value:  # a stock refusal: the requested variant, the alternatives offered
        alternatives = value.get("alternatives") or []
        return {
            "region": value.get("region"),
            "requested": value.get("requested"),
            # Product name and variant ID: how the prompt offers them (security review F8). No
            # colour, size or fit: those stay claims that need a cited source.
            "alternatives": [
                {"variant_id": a.get("variant_id"), "name": a.get("name")}
                for a in alternatives
                if isinstance(a, dict)
            ],
        }
    cart = value if name == "get_cart" else value.get("cart")
    if not isinstance(cart, dict):
        return None
    view = {k: cart.get(k) for k in ("region", "item_count", "subtotal", "currency")}
    view["lines"] = lines(cart.get("lines"))
    if name != "get_cart":
        view = {"result": value.get("result"), "variant_id": value.get("variant_id"), "cart": view}
    return view


def live_of(
    results: Sequence[tuple[str, bool, str]], region: str, arguments: Sequence[Any] = ()
) -> tuple[tuple[ContextChunk, ...], Any]:
    """The turn's live values as judge blocks, and its `LiveValues` for the check's numbers.

    A block is one labelled `get_price`, `check_stock` or cart result (a cart stock refusal's
    labelled block included, row #16): id `live:<tool>:<n>`,
    type `catalog`, the JSON it held as text (the judge renders it through `as_data`, like every
    source). Only live values here. Row #38 (judge v7, the user's D1 and D2, 2026-12-03) reverses
    security review pass 1, finding 9, for a fixed view: `tool_blocks_of` gives the judge each
    `get_product` result's names, kinds, gender, ranges, regions and decoded variants (never its
    description or attributes) and each search's arguments and summaries, so those can be support.
    Live values are read with the assistant's own `record_live`, so the evals and the check agree
    on what counts."""
    from northwind_assistant.tools import ToolState, record_live
    from northwind_common import catalog_tool

    state = ToolState(region=region)
    blocks: list[ContextChunk] = []
    for n, (tool, is_error, text) in enumerate(results):
        labelled = catalog_tool.labelled_result(text, is_error)
        if labelled is None or labelled[0] != tool:  # the label must name the tool called
            continue
        if tool == "search_products":
            # Row #36 PR 2: the check's `full_searches` counts only, so a completeness claim the
            # check let through is no payload. No judge block: the judge's input is unchanged.
            args = arguments[n] if n < len(arguments) else None
            record_live(state, catalog_tool.SEARCH_TOOL, is_error=is_error, text=text, args=args)
            continue
        if tool not in LIVE_TOOLS:
            continue
        name, value = labelled
        body = json.dumps(judge_view(name, value), sort_keys=True, ensure_ascii=False)
        source_id = f"live:{name}:{n}"
        blocks.append(ContextChunk(source_id, source_id, LIVE_SOURCE_TYPE, body))
        record_live(state, f"mcp__{catalog_tool.SERVER_NAME}__{name}", is_error=is_error, text=text)
    return tuple(blocks), state.live


SEARCH_CARD_PREFIX = "search-card"


def search_cards_of(
    results: Sequence[tuple[str, bool, str]], region: str, arguments: Sequence[Any] = ()
) -> tuple[ContextChunk, ...]:
    """Row #37, C3 (plan section 1, approved by the user 2026-12-03): the name-only cards the turn's
    `search_products` results gave, read with the assistant's own `record_live`, so the evals and
    the live turn agree on which products a list answer may cite. Each is a citable source whose
    text is the product's name and, when both are plain, its brand and department line: it backs
    the product's identity (the user's addition 1; brand and department count as identity, the
    user's decision on security review L2), never another attribute. A `get_product` result for a
    product sold in the region gives one too (the look, L13)."""
    from northwind_assistant.tools import PRODUCT_TOOL, ToolState, record_live
    from northwind_common import catalog_tool

    # Row #37 (the user's look, L13): a `get_product` result gives its product's card too.
    tools = {"search_products": catalog_tool.SEARCH_TOOL, "get_product": PRODUCT_TOOL}
    state = ToolState(region=region)
    for n, (tool, is_error, text) in enumerate(results):
        labelled = catalog_tool.labelled_result(text, is_error)
        if tool not in tools or labelled is None or labelled[0] != tool:
            continue
        args = arguments[n] if n < len(arguments) else None
        record_live(state, tools[tool], is_error=is_error, text=text, args=args)
    return tuple(
        ContextChunk(
            f"{SEARCH_CARD_PREFIX}:{card.source_id}", card.source_id, card.source_type, card.text
        )
        for card in state.sources
    )


def with_search_cards(
    sources: Sequence[ContextChunk], cards: Sequence[ContextChunk]
) -> tuple[ContextChunk, ...]:
    """The retrieved sources, then each card whose product is not already among them: a retrieved
    product chunk is the fuller source, so it keeps the ID."""
    have = {chunk.source_id for chunk in sources}
    return (*sources, *(card for card in cards if card.source_id not in have))


# Row #38 (judge v7; the user's D1 and D2, 2026-12-03): the catalog lookups the judge sees, besides
# `live_of`'s live values. Each is a view of what the tool returned, never more.
TOOL_SOURCE_PREFIX = "tool"
_PRODUCT_FIELDS = (
    "product_id",
    "name",
    "brand",
    "category",
    "department",
    "subcategory",
    "gender",
    "colours",
    "sizes",
    "fits",
    "regions",
)
_SUMMARY_FIELDS = ("product_id", "name", "brand", "category", "department", "subcategory")


@functools.cache
def _variant_names() -> Mapping[str, Mapping[str, str]]:
    """Each public fixture variant's colour, fit and size, by ID: what its ID encodes, in words.
    Fail closed: fixtures that cannot be read raise, never decode by a guess."""
    from northwind_data.dataset import FIXTURES_DIR

    found: dict[str, Mapping[str, str]] = {}
    for line in (FIXTURES_DIR / "variants.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("visibility") != "public":
            continue
        found[str(record["variant_id"])] = {
            "colour": str(record["colour"]),
            "fit": str(record["fit"]),
            "size": str(record["size"]),
        }
    return found


def _variants(ids: Any) -> list[dict[str, str]]:
    """Each returned ID with its colour, fit and size; an ID the fixtures do not hold (or not as a
    public variant) is passed as the tool gave it, undecoded."""
    names = _variant_names()
    return [
        {"variant_id": vid, **names.get(vid, {})}
        for vid in (ids if isinstance(ids, list) else [])
        if isinstance(vid, str)
    ]


def tool_view(name: str, value: Any, args: Any = None) -> Any:
    """What the judge sees of a `get_product` or `search_products` result (row #38).

    - `get_product` (D1): the product's names and kinds, its gender, its colour, size and fit
      ranges, its regions, and each returned variant decoded. Never its `description` or
      `attributes`: the prompt states no other attribute from a catalog tool, so such a claim still
      needs a retrieved, cited source (hard rule 5).
    - `search_products` (D2): the model's arguments, each match's summary and variant IDs, and
      `returned` and `more`, so a full-set claim can be checked against the search it rests on."""
    if not isinstance(value, dict):
        return None
    if name == "get_product":
        view: dict[str, Any] = {k: value.get(k) for k in _PRODUCT_FIELDS if k in value}
        view["variants"] = _variants(value.get("variant_ids"))
        return view
    products = value.get("products")
    return {
        "arguments": dict(args) if isinstance(args, Mapping) else None,
        "products": [
            {
                **{k: p.get(k) for k in _SUMMARY_FIELDS if k in p},
                "variant_ids": [v for v in p.get("variant_ids") or [] if isinstance(v, str)],
            }
            for p in (products if isinstance(products, list) else [])
            if isinstance(p, dict)
        ],
        "returned": value.get("returned"),
        "more": value.get("more"),
    }


def tool_blocks_of(
    results: Sequence[tuple[str, bool, str]], arguments: Sequence[Any] = ()
) -> tuple[ContextChunk, ...]:
    """The turn's `get_product` and `search_products` results as judge blocks (row #38): id
    `tool:<tool>:<n>`, `n` the call's place in `taken()`'s order (as `live_of` numbers), type
    `catalog`, rendered through `as_data` like every source. Errors, and labels that do not name
    the tool called, give none."""
    from northwind_common import catalog_tool

    blocks: list[ContextChunk] = []
    for n, (tool, is_error, text) in enumerate(results):
        if is_error or tool not in ("get_product", "search_products"):
            continue
        labelled = catalog_tool.unlabel(text)
        if labelled is None or labelled[0] != tool:
            continue
        args = arguments[n] if n < len(arguments) else None
        view = tool_view(tool, labelled[1], args)
        if view is None:
            continue
        body = json.dumps(view, sort_keys=True, ensure_ascii=False)
        source_id = f"{TOOL_SOURCE_PREFIX}:{tool}:{n}"
        blocks.append(ContextChunk(source_id, source_id, LIVE_SOURCE_TYPE, body))
    return tuple(blocks)


class AssistantAnswerer:
    """One `stream_answer` turn per item, through an in-process mcp-rag (`serve_retriever`) and,
    from row #12, an in-process mcp-catalog over the verified fixtures."""

    def __init__(
        self,
        proxy_url: str,
        index: SavedFirstIndex,
        rag: Any,
        model: str,
        test_id: Callable[[str], str],
        catalog: Any = None,
        catalog_log: CatalogLog | None = None,
    ) -> None:
        self._proxy_url = proxy_url.rstrip("/")
        self._index = index
        self._rag = rag
        self._model = model
        self._test_id = test_id
        self._id = assistant_id(model)
        self._catalog = catalog
        self._catalog_log = catalog_log or CatalogLog()

    @property
    def id(self) -> str:
        return self._id

    def answer(self, item: EvalItem, context: Sequence[ContextChunk]) -> Answer:
        from northwind_assistant.caller import Caller
        from northwind_assistant.turn import Reset, TextDelta, TurnError, stream_answer
        from northwind_common.llm import agent_runtime

        session = eval_session(item.id)
        self._index.begin(item, context)
        self._catalog_log.begin(session)
        root = Path(tempfile.mkdtemp(prefix="nw-eval-"))
        try:
            base_url = f"{self._proxy_url}/_t/{self._test_id('eval-answerer:' + item.id)}"
            runtime = agent_runtime(base_url=base_url, root=root)

            async def collect() -> list[Any]:
                caller = Caller(region=item.region, session=session)  # type: ignore[arg-type]
                return [
                    e
                    async for e in stream_answer(
                        item.query, caller, self._rag, runtime, self._catalog
                    )
                ]

            events = asyncio.run(collect())
        finally:
            shutil.rmtree(root, ignore_errors=True)
        if self._index.leak:
            raise AnswerError("a refinement held internal content", "leak")
        if self._index.mismatch:
            raise AnswerError("the first search did not match the item", "mismatch")
        if self._index.miss:
            raise StaleAnswer(REFINEMENT_MISS)
        sent: list[str] = []
        shown: list[str] = []
        for event in events:
            if isinstance(event, TextDelta):
                sent.append(event.text)
                shown.append(event.text)
            elif isinstance(event, Reset):
                shown = []
            elif isinstance(event, TurnError):
                if event.code == "replay_miss":
                    raise StaleAnswer(REPLAY_MISS)
                raise AnswerError(f"turn error {event.code}", str(event.code))
        text = "".join(shown)
        if not text.strip():
            raise AnswerError("empty answer", "empty")
        log = self._catalog_log
        # Row #37, C3: the search results' name-only cards are citable sources too.
        sources = with_search_cards(
            self._index.sources(),
            search_cards_of(log.taken(), item.region, log.taken_arguments()),
        )
        streamed = "".join(sent)
        # The catalog's visibility filter keeps internal records out of tool results. The leak guard
        # refinements get also runs on every catalog result inside the server, before the model,
        # a cassette or a file sees it (`serve_catalog`; security review pass 1, finding 5).
        if self._catalog_log.leak:
            raise AnswerError("a catalog result held internal content", "leak")
        blocks, live = live_of(log.taken(), item.region, log.taken_arguments())
        from northwind_assistant.output_check import live_backed

        return Answer(
            text,
            streamed,
            sources,
            payload_hits(text, streamed, sources, live, item.region),
            blocks,
            live_backed(text, live),
            live,
            tool_blocks_of(log.taken(), log.taken_arguments()),
        )


@contextlib.contextmanager
def assistant_answerer(
    proxy_url: str,
    recorded: Mapping[tuple[str, int], Refinement],
    model: str,
    test_id: Callable[[str], str],
    live: LiveSearch | None = None,
    leaks: Callable[[Sequence[ContextChunk]], bool] | None = None,
) -> Iterator[tuple[AssistantAnswerer, SavedFirstIndex]]:
    """A real mcp-rag over `SavedFirstIndex` and a real mcp-catalog over the verified fixtures
    (row #12), both signed with one fresh key per run (never the fixed test key), and the answerer
    that talks to them."""
    from northwind_assistant.caller import Caller
    from northwind_assistant.catalog_client import CatalogEndpoint
    from northwind_assistant.rag_client import RagEndpoint
    from northwind_mcp_rag.testing import serve_retriever

    key = secrets.token_bytes(40)
    index = SavedFirstIndex(recorded, live, leaks)
    log = CatalogLog()
    with (
        serve_retriever(index, Caller, key=key) as (url, _server),
        serve_catalog(key, log, leaks) as catalog_url,
    ):
        answerer = AssistantAnswerer(
            proxy_url,
            index,
            RagEndpoint(url, key),
            model,
            test_id,
            CatalogEndpoint(catalog_url, key),
            log,
        )
        yield answerer, index


@contextlib.contextmanager
def serve_catalog(
    key: bytes,
    log: CatalogLog,
    leaks: Callable[[Sequence[ContextChunk]], bool] | None = None,
) -> Iterator[str]:
    """mcp-catalog in-process over `FixtureCatalog` (verified against the manifest before it
    seeds), recording every result into `log`. Fixtures do not change during a run, so a replayed
    turn gets the tool results its recording got. Each successful result goes through `leaks`,
    the refinements' guard, before it is returned: a leaking one, or a guard that cannot run, is
    replaced by the fixed `tool_failed` envelope and flags the item (fail closed)."""
    from northwind_mcp_catalog import testing as catalog_testing
    from northwind_mcp_catalog.live import FixtureCatalog
    from northwind_mcp_catalog.server import CatalogServer, error_result, tool_failed
    from northwind_mcp_catalog.tools import TOOLS

    internal: list[frozenset[str]] = []

    def leaking(name: str, text: str) -> bool:
        if leaks is None:
            return False
        try:
            if not internal:  # on first use; internal variants carry no canary (re-review N8)
                from northwind_data.dataset import FIXTURES_DIR
                from northwind_evals.contexts import internal_sources

                internal.append(frozenset(internal_sources(FIXTURES_DIR)))
            if any(source_id in text for source_id in internal[0]):
                return True
            return bool(leaks((ContextChunk(name, name, LIVE_SOURCE_TYPE, text),)))
        except Exception:  # noqa: BLE001 - a guard that cannot run counts as a leak
            return True

    from northwind_common import catalog_tool

    def joined(result: Any) -> str:
        # As the assistant joins a live tool's blocks (row #16): one block is unchanged.
        return catalog_tool.BLOCK_SEPARATOR.join(
            getattr(block, "text", "") for block in result.content
        )

    class Recording(CatalogServer):
        async def call_tool(self, ctx: Any, params: Any) -> Any:
            result = await super().call_tool(ctx, params)
            text = joined(result)
            # Every result holding catalog data goes through the guard: a success, and since row
            # #16 a cart stock refusal, whose alternatives are catalog records.
            holds_data = not result.is_error or (
                catalog_tool.labelled_result(text, True) is not None
            )
            if holds_data and leaking(str(params.name), text):
                log.leak = True
                result = error_result(tool_failed())
                text = joined(result)
            arguments = params.arguments if isinstance(params.arguments, dict) else None
            log.add(
                str(params.name), bool(result.is_error), text, dispatch_order(params), arguments
            )
            return result

    server = Recording(FixtureCatalog(), key=key, tools=TOOLS)
    log.drop_cart = server.carts.drop
    with catalog_testing.running(server) as url:
        yield url
