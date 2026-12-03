"""OPS-1 part 2: Pay (demo) traced for the console, with hard rule 9 unchanged (CHK-02, CHK-05).

The route is now `pay_route`, which opens the Pay trace and calls `pay`, the one confirmation issuer
outside the backend (BE-05's pin), whose body is unchanged. These pins hold that:
- `POST /api/checkout/pay` is `pay_route` and nothing else; `pay` is called from `pay_route` only,
  once, and `pay_route` does nothing before it but open the trace;
- with the console on and tracing, a confirmation is still issued only after the portal's Pay
  control (a request from anywhere else is refused) and only within the order limit;
- the trace's read of Pay's outcome runs after the payment and can never fail the response.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.routing import APIRoute
from starlette.responses import Response

from northwind_gateway import checkout as checkout_module
from northwind_gateway import demo_store, live_trace
from northwind_gateway.app import app
from northwind_gateway.checkout import PAY_PATH
from northwind_gateway.staff.flag import DEMO_STAFF_ENV

from ._portal_world import World, pay, signed_in, world
from .test_sa01_pr2_checkout import bag_then_summary, book_size, effects

pytestmark = [pytest.mark.req("OPS-1"), pytest.mark.req("CHK-02")]

SRC = Path(checkout_module.__file__).resolve().parent
A = "a" * 32


@pytest.fixture
def traced(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[World, Path]]:
    """The checkout world with the console on and its store in `tmp_path`."""
    store = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(store))
    demo_store.reset()
    with world(monkeypatch) as made:
        yield made, store
    demo_store.reset()


def _events(store: Path) -> list[dict[str, Any]]:
    path = store / demo_store.TRACES
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]


def _function(tree: ast.AST, name: str) -> ast.AsyncFunctionDef:
    return next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == name)


# --- structure -----------------------------------------------------------------------------------


def _routes(routes: Any = app.routes) -> Iterator[Any]:
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _routes(inner.routes)
        else:
            yield route


def test_the_pay_path_is_pay_route_alone_post_only() -> None:
    found = [r for r in _routes() if isinstance(r, APIRoute) and r.path == PAY_PATH]
    assert [(r.endpoint.__name__, set(r.methods or ())) for r in found] == [("pay_route", {"POST"})]


def test_pay_is_called_only_from_pay_route_and_only_once() -> None:
    calls = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id == "pay":
                        calls.append((path.name, fn.name))
    assert calls == [("checkout.py", "pay_route")]


def test_pay_route_does_nothing_before_pay_but_open_the_trace() -> None:
    tree = ast.parse((SRC / "checkout.py").read_text("utf-8"))
    route = _function(tree, "pay_route")
    body = [
        s for s in route.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
    ]
    [with_] = body
    assert isinstance(with_, ast.With)
    assert [ast.unparse(i.context_expr) for i in with_.items] == ["live_trace.pay(caller)"]
    first = with_.body[0]
    assert ast.unparse(first) == "response = await pay(request, body, caller, reader, writer)"


# --- hard rule 9 with tracing on -----------------------------------------------------------------


def test_traced_no_confirmation_before_pay_and_one_after(traced: tuple[World, Path]) -> None:
    w, store = traced
    cookie = signed_in(A)

    async def go(c: httpx.AsyncClient) -> httpx.Response:
        shown = await bag_then_summary(c, cookie)
        assert book_size() == 0  # the summary issues nothing
        return await pay(c, cookie, shown["digest"])

    paid = w.run(go)
    assert paid.status_code == 200, paid.text
    assert book_size() == 1 and effects("capture") == 1
    [end] = [e for e in _events(store) if e["kind"] == "end"]
    assert end["outcome"] == "ok" and end["refs"] == [paid.json()["order_id"]]
    actions = [e["action"] for e in _events(store) if e["kind"] == "audit"]
    assert actions.index("payment.authorize") < actions.index("payment.capture")


@pytest.mark.parametrize(
    "headers",
    [
        {"content-type": "application/json"},
        {
            "content-type": "application/json",
            "x-northwind-portal": "1",
            "origin": "https://evil.example",
        },
    ],
    ids=["no-portal-header", "foreign-origin"],
)
def test_traced_pay_from_anywhere_but_the_portal_is_refused(
    traced: tuple[World, Path], headers: dict[str, str]
) -> None:
    w, store = traced
    cookie = signed_in(A)

    async def go(c: httpx.AsyncClient) -> httpx.Response:
        shown = await bag_then_summary(c, cookie)
        return await c.post(
            PAY_PATH,
            headers={**headers, "cookie": cookie},
            content=b'{"digest": "%s", "idempotency_key": "payabcdefghijklmnopqrstu"}'
            % shown["digest"].encode(),
        )

    refused = w.run(go)
    assert refused.status_code in {403, 422}
    assert book_size() == 0 and effects("authorize") == 0
    assert not any(
        e["kind"] == "audit" and e["action"].startswith("payment.") for e in _events(store)
    )


def test_traced_over_the_order_limit_is_refused_before_issue(
    traced: tuple[World, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    w, store = traced
    monkeypatch.setattr(checkout_module, "DEFAULT_ORDER_LIMITS", {"USD": 10_000})
    cookie = signed_in(A)

    async def go(c: httpx.AsyncClient) -> httpx.Response:
        shown = await bag_then_summary(c, cookie)
        return await pay(c, cookie, shown["digest"])

    paid = w.run(go)
    assert paid.status_code == 409 and paid.json()["code"] == "over_order_limit"
    assert book_size() == 0 and effects("authorize") == 0
    [end] = [e for e in _events(store) if e["kind"] == "end"]
    assert end["outcome"] == "error" and end["code"] == "over_order_limit"


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b""])
def test_reading_pays_outcome_never_raises(raw: bytes, tmp_path: Path) -> None:
    from northwind_common import trace

    sink = trace.JsonlTraceSink(tmp_path / "t.jsonl")
    with trace.tracing("pay-demo", sink):
        live_trace.paid(Response(content=raw, status_code=200))
        live_trace.paid(object())  # not a response at all
    [end] = [e for e in sink.read_tail(10) if e["kind"] == "end"]
    assert end["refs"] == []
