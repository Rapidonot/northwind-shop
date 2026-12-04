"""OPS-1 part 2, the security re-review's N1 and N5
(docs/reviews/2026-12-03-OPS-1p2-security-rereview.raw.md), hard rule 1.

- N1: a tool call's arguments are checked raw, before they are JSON-encoded: JSON writes a newline
  or tab between digit groups as `\\n` or `\\t`, which hides a split card number.
- N5: arguments and a source's text are checked whole, before they are cut for the console.

Sandbox test card numbers only; DEMO_STORE_DIR is not used (a sink in tmp_path).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant import trace_events
from northwind_common import trace

pytestmark = pytest.mark.req("OPS-1")

DIGITS = "4242424242424242"


@dataclass
class Call:
    name: str
    id: str
    input: Any


def _file_digits(path: Path) -> str:
    return "".join(c for c in path.read_text(encoding="utf-8") if c.isdigit())


@pytest.mark.parametrize("sep", ["\n", "\t", "\r\n"])
def test_a_card_split_by_a_control_character_in_tool_arguments_never_reaches_the_file(
    tmp_path: Path, sep: str
) -> None:
    path = tmp_path / "traces.jsonl"
    with trace.tracing("shopper-chat", trace.JsonlTraceSink(path)):
        trace_events.tool_calls(
            [
                Call(
                    "mcp__northwind-catalog__search_products",
                    "c1",
                    {"text": sep.join(["4242"] * 4)},
                )
            ]
        )
    assert "4242" not in path.read_text(encoding="utf-8")
    # Since the user's stop-9 decision no value is kept, and since their N10 decision no length
    # either: only the key.
    [call] = _tool_call_events(path)
    assert "args" not in call
    assert call["arg_keys"] == ["text"]


def test_a_card_across_the_arguments_cut_never_reaches_the_file(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    # '{"text": "' is 10 characters and the old cut kept 399, so 15 digits straddled it.
    # A sandbox number none of whose 13-15 digit prefixes passes the card check on its own, so
    # only the check on the whole value, before the cut, can withhold it.
    card = "6011111111111117"
    padding = "x" * (400 - 1 - 10 - 15)  # the 400-character cut values had before stop 9
    with trace.tracing("shopper-chat", trace.JsonlTraceSink(path)):
        trace_events.tool_calls(
            [Call("mcp__northwind-catalog__search_products", "c1", {"text": padding + card})]
        )
    assert card[:13] not in _file_digits(path)


def test_a_card_across_a_sources_cut_never_reaches_the_file(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    text = "y" * 590 + " " + " ".join([DIGITS[i : i + 4] for i in range(0, 16, 4)])
    result = f'<source id="P0001" type="product">\n{text}\n</source>'
    with trace.tracing("shopper-chat", trace.JsonlTraceSink(path)):
        trace_events.searched(result, first=True)
    assert "424242424242" not in _file_digits(path)
    assert trace.CARD_WITHHELD in path.read_text(encoding="utf-8")


# --- the user's stop-9 decision (2026-12-03): no argument values in the store at all ---


def _tool_call_events(path: Path) -> list[dict[str, Any]]:
    import json

    lines = path.read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, lines) if e.get("kind") == "tool_call"]


def test_n7_a_card_split_across_fields_past_the_cut_never_reaches_the_file(tmp_path: Path) -> None:
    """The second re-review's N7: a number split across two fields, newlines inside each, keys in
    reverse of sorted order, and padding past the 400-character cut."""
    path = tmp_path / "traces.jsonl"
    split = {"b": "242\n42424242", "a": "424\n24", "c": "x" * 400}
    with trace.tracing("shopper-chat", trace.JsonlTraceSink(path)):
        trace_events.tool_calls([Call("mcp__northwind-catalog__search_products", "c1", split)])
    raw = path.read_text(encoding="utf-8")
    assert "42424242" not in raw and "424\\n24" not in raw
    [call] = _tool_call_events(path)
    assert call["arg_keys"] == ["a", "b", "c"]


def test_no_argument_value_is_kept_only_the_tool_and_its_keys(
    tmp_path: Path,
) -> None:
    path = tmp_path / "traces.jsonl"
    with trace.tracing("shopper-chat", trace.JsonlTraceSink(path)):
        trace_events.tool_calls(
            [
                Call(
                    "mcp__northwind-catalog__search_products",
                    "c1",
                    {"text": "rain jacket", "weight_g_max": 320, "filters": {"colour": "slate"}},
                )
            ]
        )
    raw = path.read_text(encoding="utf-8")
    assert "rain jacket" not in raw and "slate" not in raw and "320" not in raw
    [call] = _tool_call_events(path)
    assert call["tool"] == "mcp__northwind-catalog__search_products"
    assert "args" not in call
    assert call["arg_keys"] == ["filters", "text", "weight_g_max"]


def test_n10_lengths_the_model_chooses_never_spell_a_card_in_the_file(tmp_path: Path) -> None:
    """The third re-review's N10 (the user's decision A, keys only): value lengths are numbers the
    model controls; read in key order, 424, 242, 424, 242, 424, 1 spell a sandbox card."""
    path = tmp_path / "traces.jsonl"
    spelled = {k: "x" * n for k, n in zip("abcdef", (424, 242, 424, 242, 424, 1), strict=True)}
    with trace.tracing("shopper-chat", trace.JsonlTraceSink(path)):
        trace_events.tool_calls([Call("mcp__northwind-catalog__search_products", "c1", spelled)])
    assert "4242424242424241" not in _file_digits(path)
    [call] = _tool_call_events(path)
    assert call["arg_keys"] == ["a", "b", "c", "d", "e", "f"]


def test_a_key_with_digits_in_it_is_not_kept_either(tmp_path: Path) -> None:
    """Keys are the model's text too: only a key with no digit is kept."""
    path = tmp_path / "traces.jsonl"
    keys = {"4242": 1, "4242 4242": 2, "text": "x"}
    with trace.tracing("shopper-chat", trace.JsonlTraceSink(path)):
        trace_events.tool_calls([Call("mcp__northwind-catalog__search_products", "c1", keys)])
    assert "4242" not in path.read_text(encoding="utf-8")


def test_n8_an_argument_that_cannot_be_measured_is_withheld_and_the_turn_goes_on(
    tmp_path: Path,
) -> None:
    deep: dict[str, Any] = {}
    node = deep
    for _ in range(5_000):
        node["n"] = {}
        node = node["n"]

    class Unreadable(dict[str, Any]):
        """Arguments whose keys cannot be read: any failure is withheld (N8)."""

        def __iter__(self) -> Any:
            raise RuntimeError("unreadable")

    unmeasurable = Unreadable(text="x")
    path = tmp_path / "traces.jsonl"
    with trace.tracing("shopper-chat", trace.JsonlTraceSink(path)):
        trace_events.tool_calls(
            [
                Call("mcp__northwind-catalog__search_products", "c1", deep),
                Call("mcp__northwind-catalog__search_products", "c2", unmeasurable),
            ]
        )
    first, second = _tool_call_events(path)
    assert isinstance(first["arg_keys"], list)
    assert second["arg_keys"] == trace.CARD_WITHHELD
