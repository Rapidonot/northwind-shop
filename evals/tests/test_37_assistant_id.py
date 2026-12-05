"""Row #37, D1 (plan section 1, approved by the user 2026-12-03): `assistant_id` gains a
`tools-<sha8>`
part, hashed from `northwind_assistant.tools` and `northwind_mcp_catalog.tools`, which both change
the
text a shopper is shown (search cards, search results) but were in no part. It sits before `check-`,
so the gate fails on a changed tools part as on a changed prompt part, and a check-only change is
still only reported."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from northwind_evals import answerers
from northwind_evals.answerers import assistant_id
from northwind_evals.gate import Baseline, identity_mismatches

pytestmark = pytest.mark.req("RAG-12")

FORMAT = re.compile(
    r"assistant:v1:(?P<model>[^:]+):prompt-(?P<prompt>[0-9a-f]{8}):tools-(?P<tools>[0-9a-f]{8})"
    r":check-(?P<check>[0-9a-f]{8})"
)
MODULES = (
    "northwind_assistant.prompt",
    "northwind_assistant.output_check",
    "northwind_assistant.tools",
    "northwind_mcp_catalog.tools",
)


def parts(monkeypatch: pytest.MonkeyPatch, changed: str | None) -> dict[str, str]:
    real = answerers._module_bytes

    def edited(name: str) -> bytes:
        data = real(name)
        return data + b"\n# edited\n" if name == changed else data

    monkeypatch.setattr(answerers, "_module_bytes", edited)
    found = FORMAT.fullmatch(assistant_id("claude-sonnet-5-5"))
    assert found is not None
    return found.groupdict()


def test_the_id_has_the_tools_part_before_the_check_part() -> None:
    assert FORMAT.fullmatch(assistant_id("claude-sonnet-5-5"))


@pytest.mark.parametrize(
    ("module", "part"),
    [
        ("northwind_assistant.tools", "tools"),
        ("northwind_mcp_catalog.tools", "tools"),
        ("northwind_assistant.prompt", "prompt"),
        ("northwind_assistant.output_check", "check"),
    ],
)
def test_an_edit_to_a_module_changes_its_part_alone(
    monkeypatch: pytest.MonkeyPatch, module: str, part: str
) -> None:
    before = parts(monkeypatch, None)
    after = parts(monkeypatch, module)
    assert {name for name in before if before[name] != after[name]} == {part}


def test_each_module_is_a_real_file() -> None:
    for name in MODULES:
        assert answerers._module_bytes(name)


def baseline(answerer: str) -> Baseline:
    return Baseline("b", "r", "i", answerer, "j", {}, {}, {})


PROMPT, TOOLS, CHECK = "aaaaaaaa", "bbbbbbbb", "cccccccc"


def ident(prompt: str = PROMPT, tools: str = TOOLS, check: str = CHECK) -> str:
    return f"assistant:v1:m:prompt-{prompt}:tools-{tools}:check-{check}"


def test_the_gate_fails_on_a_changed_tools_part() -> None:
    problems, notes = identity_mismatches(
        baseline(ident()), {"answerer_id": ident(tools="dddddddd")}
    )
    assert problems and not notes


def test_the_gate_only_reports_a_changed_check_part() -> None:
    problems, notes = identity_mismatches(
        baseline(ident()), {"answerer_id": ident(check="dddddddd")}
    )
    assert not problems and notes


def test_a_baseline_from_before_the_tools_part_fails_the_gate() -> None:
    old = f"assistant:v1:m:prompt-{PROMPT}:check-{CHECK}"
    problems, _ = identity_mismatches(baseline(old), {"answerer_id": ident()})
    assert problems


def test_an_a2a_fixture_from_before_the_tools_part_is_stale_not_malformed() -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).parent))
    from test_a2a05_partner import skip_if_stale

    fixture = {"name": "pq-01", "assistant_id": f"assistant:v1:m:prompt-{PROMPT}:check-{CHECK}"}
    with pytest.raises(pytest.skip.Exception):
        skip_if_stale(fixture, ident())


def test_integrity_reads_the_prompt_part_of_the_new_id() -> None:
    """Advisor finding 5: `integrity._prompt_part` (the refinement-replacement rule) reads the
    prompt part of the six-part ID, and still only that part (widening it to the tools part would
    loosen integrity, so it is unchanged on purpose)."""
    import json

    from northwind_evals.integrity import _prompt_part

    six = json.dumps({"answerer_id": ident(prompt="12345678")})
    assert _prompt_part(six) == "12345678"
    assert _prompt_part(json.dumps({"answerer_id": ident(tools="dddddddd")})) == PROMPT
    assert _prompt_part(json.dumps({"answerer_id": assistant_id("claude-sonnet-5-5")}))
