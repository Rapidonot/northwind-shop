"""Row #37, D1, test-writer pass: `assistant_id` and the gate's reading of it. Written from the
criteria: `assistant:v1:<model>:prompt-x:tools-y:check-z`; an edit to a tools module changes only
the tools part; the gate fails on a changed model, prompt or tools part, and only notes a changed
check part (RAG-12)."""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest

from northwind_evals import answerers
from northwind_evals.answerers import assistant_id
from northwind_evals.gate import Baseline, identity_mismatches

pytestmark = pytest.mark.req("RAG-12")

PARTS = re.compile(
    r"assistant:v1:(?P<model>[^:]+):prompt-(?P<prompt>[0-9a-f]{8}):tools-(?P<tools>[0-9a-f]{8})"
    r":check-(?P<check>[0-9a-f]{8})"
)
MODULES = {
    "prompt": ("northwind_assistant.prompt",),
    "tools": ("northwind_assistant.tools", "northwind_mcp_catalog.tools"),
    "check": ("northwind_assistant.output_check",),
}


def parsed(model: str = "claude-sonnet-5-5") -> dict[str, str]:
    found = PARTS.fullmatch(assistant_id(model))
    assert found is not None
    return found.groupdict()


def edit(monkeypatch: pytest.MonkeyPatch, changes: dict[str, Callable[[bytes], bytes]]) -> None:
    real = answerers._module_bytes
    monkeypatch.setattr(
        answerers,
        "_module_bytes",
        lambda name: changes[name](real(name)) if name in changes else real(name),
    )


def appended(extra: bytes) -> Callable[[bytes], bytes]:
    return lambda data: data + extra


def test_the_id_is_stable_and_names_the_model() -> None:
    assert assistant_id("m1") == assistant_id("m1")
    assert parsed("m1")["model"] == "m1"
    first, second = parsed("m1"), parsed("m2")
    assert {k for k in first if first[k] != second[k]} == {"model"}


@pytest.mark.parametrize("extra", [b"\n", b" ", b"\n# x\n", b"\x00"])
@pytest.mark.parametrize("module", ["northwind_assistant.tools", "northwind_mcp_catalog.tools"])
def test_any_byte_added_to_a_tools_module_changes_the_tools_part_only(
    monkeypatch: pytest.MonkeyPatch, module: str, extra: bytes
) -> None:
    before = parsed()
    edit(monkeypatch, {module: appended(extra)})
    after = parsed()
    assert {k for k in before if before[k] != after[k]} == {"tools"}


def test_editing_both_tools_modules_gives_a_third_value_and_still_only_the_tools_part(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = parsed()
    edit(monkeypatch, {"northwind_assistant.tools": appended(b"\n#a\n")})
    one = parsed()["tools"]
    edit(monkeypatch, {"northwind_mcp_catalog.tools": appended(b"\n#a\n")})
    other = parsed()["tools"]
    edit(
        monkeypatch,
        {
            "northwind_assistant.tools": appended(b"\n#a\n"),
            "northwind_mcp_catalog.tools": appended(b"\n#a\n"),
        },
    )
    both = parsed()
    assert len({before["tools"], one, other, both["tools"]}) == 4
    assert both["prompt"] == before["prompt"] and both["check"] == before["check"]


def test_the_same_edit_to_the_two_tools_modules_is_not_a_no_op_swap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hash covers each module in order: the same bytes moved from one module to the other
    changes the part."""
    real = answerers._module_bytes
    first, second = (real(name) for name in MODULES["tools"])
    before = parsed()["tools"]
    swapped = {MODULES["tools"][0]: second, MODULES["tools"][1]: first}
    monkeypatch.setattr(answerers, "_module_bytes", lambda name: swapped.get(name, real(name)))
    if first != second:
        assert parsed()["tools"] != before


@pytest.mark.parametrize("part", ["prompt", "check"])
def test_the_other_parts_do_not_move_with_a_tools_edit_and_the_reverse(
    monkeypatch: pytest.MonkeyPatch, part: str
) -> None:
    before = parsed()
    edit(monkeypatch, {MODULES[part][0]: appended(b"\n#x\n")})
    after = parsed()
    assert {k for k in before if before[k] != after[k]} == {part}


def baseline(answerer: str) -> Baseline:
    return Baseline("b", "r", "i", answerer, "j", {}, {}, {})


def ident(
    prompt: str = "aaaaaaaa", tools: str = "bbbbbbbb", check: str = "cccccccc", model: str = "m"
) -> str:
    return f"assistant:v1:{model}:prompt-{prompt}:tools-{tools}:check-{check}"


@pytest.mark.parametrize(
    "now",
    [
        ident(tools="dddddddd"),
        ident(prompt="dddddddd"),
        ident(model="n"),
        ident(tools="dddddddd", check="eeeeeeee"),
        ident(prompt="dddddddd", check="eeeeeeee"),
        ident(prompt="dddddddd", tools="eeeeeeee", check="ffffffff"),
    ],
)
def test_the_gate_fails_whenever_anything_but_the_check_part_changed(now: str) -> None:
    problems, _ = identity_mismatches(baseline(ident()), {"answerer_id": now})
    assert problems


def test_the_gate_only_notes_a_check_only_change_and_is_silent_on_no_change() -> None:
    problems, notes = identity_mismatches(
        baseline(ident()), {"answerer_id": ident(check="dddddddd")}
    )
    assert not problems and len(notes) == 1 and "check" in notes[0]
    assert identity_mismatches(baseline(ident()), {"answerer_id": ident()}) == ([], [])


@pytest.mark.parametrize(
    "now",
    [
        "assistant:v1:m:prompt-aaaaaaaa:check-cccccccc",
        "assistant:v1:m:tools-bbbbbbbb:prompt-aaaaaaaa:check-cccccccc",
        "assistant:v1:m:prompt-aaaaaaaa:tools-bbbbbbbb",
        "",
    ],
)
def test_the_gate_does_not_pass_an_id_of_another_shape_as_a_check_only_change(now: str) -> None:
    problems, _ = identity_mismatches(baseline(ident()), {"answerer_id": now})
    assert problems


def test_a_changed_retriever_or_judge_still_fails_even_with_the_same_answerer() -> None:
    base = Baseline("b", "r", "i", ident(), "j", {}, {}, {})
    problems, _ = identity_mismatches(
        base, {"answerer_id": ident(), "judge_id": "other", "retriever_id": "other"}
    )
    assert len(problems) == 2
