"""OPS-1 part 2, Pin 2 for the chat path (decision 0029 §1): `assistant-smoke` replays with tracing
on.

Every smoke test (`test_smoke_e2e.py`) runs again, unchanged, with its own parameters and fixtures,
inside a trace written to `tmp_path`, with the demo staff console on and its store in `tmp_path`, so
a test that goes through the gateway's chat route is traced there too. The proxy replays by request
hash, so a changed byte in any request is a cassette miss and fails the run: tracing changes nothing
the model is sent. Each run that called the model must have recorded model-call events, so the pin
is not vacuous. $0; a miss is a stop (scope), never a re-record. Like the smoke tests it is `e2e`:
it needs the real index (`make up`, `make ingest`).
"""

from __future__ import annotations

import importlib.util
import inspect
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from northwind_common import trace
from northwind_gateway import demo_store
from northwind_gateway.staff.flag import DEMO_STAFF_ENV


def _load_smoke() -> ModuleType:
    """The smoke tests' module, from its file: the assistant's tests are not a package."""
    path = Path(__file__).with_name("test_smoke_e2e.py")
    spec = importlib.util.spec_from_file_location("ops1p2_smoke_source", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = _load_smoke()

pytestmark = [pytest.mark.e2e, pytest.mark.req("OPS-1"), pytest.mark.llm_suite("assistant-smoke")]


def _cases() -> Iterator[Any]:
    """Each smoke test with each of its parameter sets, as pytest would run it."""
    for name, fn in sorted(vars(smoke).items()):
        if not (name.startswith("test_") and callable(fn)):
            continue
        marks = [m for m in getattr(fn, "pytestmark", []) if m.name == "parametrize"]
        if not marks:
            yield pytest.param(fn, {}, id=name)
            continue
        [mark] = marks  # one parametrize per smoke test today; more would need a product
        spec = mark.args[0]
        names = [n.strip() for n in spec.split(",")] if isinstance(spec, str) else list(spec)
        for i, values in enumerate(mark.args[1]):
            values = values.values if hasattr(values, "values") else values
            row = values if len(names) > 1 else (values,)
            yield pytest.param(fn, dict(zip(names, row, strict=True)), id=f"{name}[{i}]")


CASES = list(_cases())


def test_every_smoke_test_is_covered() -> None:
    names = {p.values[0].__name__ for p in CASES}
    assert names == {n for n in vars(smoke) if n.startswith("test_")}
    assert len(CASES) >= 19


@pytest.mark.parametrize(("recorded", "params"), CASES)
def test_a_smoke_test_replays_inside_a_trace(
    recorded: Callable[..., None],
    params: dict[str, Any],
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = tmp_path / "demo-store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(store))
    demo_store.reset()
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    wanted = inspect.signature(recorded).parameters
    kwargs = {
        name: params[name] if name in params else request.getfixturevalue(name) for name in wanted
    }
    try:
        with trace.tracing("shopper-chat", sink) as current:
            assert current is not None
            recorded(**kwargs)
        assert current.dropped == 0
    finally:
        demo_store.reset()

    events = sink.read_tail(100_000)
    gateway = store / demo_store.TRACES
    if gateway.exists():
        events += [json.loads(x) for x in gateway.read_text("utf-8").splitlines() if x.strip()]
    if "llm_proxy" in wanted:
        assert any(e["kind"] == "model_call" for e in events), "the turn ran untraced"
