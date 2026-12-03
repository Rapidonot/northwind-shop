"""OPS-1 part 2, Pin 2 (decision 0029 §1): the recorded `backend-care` runs replay with tracing on.

Each recorded SA-06 and BE-07 test runs again, unchanged, inside a trace written to `tmp_path`. The
proxy replays by request hash, so a single changed byte in any request would be a cassette miss and
fail the run: tracing changes nothing a model is sent. $0, no recording; a miss here is a stop
(scope), never a re-record.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from northwind_common import trace
from northwind_llm_replay.pytest_plugin import LLMProxyHandle

from . import test_be07_recorded, test_sa06_recorded

pytestmark = [pytest.mark.req("OPS-1"), pytest.mark.llm_suite("backend-care")]

RECORDED: list[Callable[..., Any]] = [
    fn
    for module in (test_sa06_recorded, test_be07_recorded)
    for name, fn in sorted(vars(module).items())
    if name.startswith("test_rec") and callable(fn)
]


def test_every_recorded_run_is_covered() -> None:
    assert len(RECORDED) == 9


@pytest.mark.parametrize("recorded", RECORDED, ids=lambda fn: fn.__name__)
def test_a_recorded_run_replays_inside_a_trace(
    recorded: Callable[[LLMProxyHandle, Path], None], llm_proxy: LLMProxyHandle, tmp_path: Path
) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    with trace.tracing("talk-to-person", sink) as current:
        assert current is not None
        recorded(llm_proxy, tmp_path)
    assert current.dropped == 0
    assert sink.read_tail(1)  # the trace was written, so the run was traced
