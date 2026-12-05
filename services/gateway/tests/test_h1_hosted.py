"""H-1: the hosted gateway's limits, Turnstile, status and session isolation (plan items 3-7; the
advisor's points 2, 3 and 5). $0: a fake Turnstile verifier, a scripted model, no Cloudflare.

Hosted cookies are `Secure`, so the hosted clients talk HTTPS (`https://testserver`).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

import northwind_gateway.hosted as hosted
from northwind_assistant.caller import Caller
from northwind_assistant.rag_client import RagEndpoint
from northwind_common.llm import agent_runtime
from northwind_common.mcp_token import KEY_ENV
from northwind_gateway.app import app
from northwind_gateway.chat import ChatServices, chat_services
from northwind_gateway.demo_orders import DemoOrders
from northwind_gateway.hosted import (
    IP_LIMIT,
    SESSION_LIMIT,
    TOO_LONG,
    TURNSTILE_FAILED,
    TURNSTILE_NEEDED,
    HostedState,
    SiteVerify,
    use_state,
)
from northwind_gateway.session import COOKIE
from northwind_gateway.signin import DEMO_SHOPPER
from northwind_gateway.staff.routes import STAFF_PREFIX
from northwind_hosting.proxy import STATUS_PATH as HOSTING_STATUS_PATH
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_catalog import testing as catalog_testing
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("H-1")

TOKEN_KEY = catalog_testing.KEY.decode()
IP_A, IP_B = "203.0.113.7", "198.51.100.9"  # documentation addresses
STATUS = "/api/demo-status"


@dataclass
class FakeVerifier:
    answer: bool | Exception = True
    seen: list[tuple[str, str]] = field(default_factory=list)

    async def check_token(self, token: str, client_ip: str) -> bool:
        self.seen.append((token, client_ip))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class Clock:
    def __init__(self) -> None:
        self.now = 1_765_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def verifier() -> FakeVerifier:
    return FakeVerifier()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture(autouse=True)
def fresh_state(verifier: FakeVerifier, clock: Clock) -> Iterator[HostedState]:
    state = HostedState(verifier=verifier, clock=clock)
    use_state(state)
    yield state
    use_state(HostedState())


@pytest.fixture
def hosted_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(KEY_ENV, TOKEN_KEY)
    monkeypatch.setenv("HOSTED", "1")


def client(ip: str | None = IP_A) -> TestClient:
    headers = {} if ip is None else {"CF-Connecting-IP": ip}
    return TestClient(app, base_url="https://testserver", headers=headers)


def chat(c: TestClient, message: str = " ", check: str | None = None) -> httpx.Response:
    """POST /api/chat, with `check` as the Turnstile token when given."""
    headers = {} if check is None else {"X-Turnstile-Token": check}
    return c.post("/api/chat", json={"message": message}, headers=headers)


def code(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("code") if isinstance(body, dict) else None


# -- with HOSTED off, nothing changes -----------------------------------------------------------


def test_demo_status_is_200_with_hosting_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """The advisor's point 5."""
    monkeypatch.delenv("HOSTED", raising=False)
    response = TestClient(app).get(STATUS)
    assert response.status_code == 200
    assert response.json() == {"hosted": False, "live": False, "turnstile_site_key": None}
    assert response.headers["cache-control"] == "no-store"


def test_hosting_off_needs_no_header_no_turnstile_and_keeps_the_2000_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(KEY_ENV, TOKEN_KEY)
    monkeypatch.delenv("HOSTED", raising=False)
    c = TestClient(app)
    response = chat(c, " ")  # blank: the app's own refusal, no model
    assert response.status_code == 422
    assert "Secure" not in response.headers["set-cookie"]
    long = chat(c, "a" * 600 + "?")
    assert code(long) != "too_long" and TOO_LONG.format(n=500) not in long.text


# -- HOSTED on: status, client IP -----------------------------------------------------------------


@pytest.mark.usefixtures("hosted_env")
def test_demo_status_and_healthz_need_no_client_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROXY_URL", "http://127.0.0.1:1")  # nothing answers: not live
    monkeypatch.setenv("TURNSTILE_SITE_KEY", "1x00000000000000000000AA")
    c = client(ip=None)
    status = c.get(STATUS)
    assert status.status_code == 200
    assert status.json() == {
        "hosted": True,
        "live": False,
        "turnstile_site_key": "1x00000000000000000000AA",
    }
    assert c.get("/api/healthz").status_code == 200


@pytest.mark.usefixtures("hosted_env")
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/chat"),
        ("GET", "/api/cart"),
        ("POST", "/api/cart/items"),
        ("POST", "/api/handoff"),
        ("GET", "/api/products"),
        ("GET", STAFF_PREFIX + "/overview"),
    ],
)
def test_a_limited_route_with_no_client_ip_is_refused(
    monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    """Fail-first (the advisor's point 3): HOSTED=1 and no CF-Connecting-IP is refused."""
    monkeypatch.setenv("DEMO_STAFF_DASHBOARD", "1")
    response = client(ip=None).request(method, path, json={"message": "hi"})
    assert response.status_code == 403
    assert code(response) == "no_client"


@pytest.mark.usefixtures("hosted_env")
@pytest.mark.parametrize("value", ["", "203.0.113.7, 198.51.100.9"])
def test_an_empty_or_listed_client_ip_is_refused(value: str) -> None:
    c = TestClient(app, base_url="https://testserver", headers={"CF-Connecting-IP": value})
    assert code(chat(c)) == "no_client"


@pytest.mark.usefixtures("hosted_env")
def test_two_client_ip_headers_are_refused() -> None:
    c = TestClient(app, base_url="https://testserver")
    response = c.post(
        "/api/chat",
        json={"message": "hi"},
        headers=[("CF-Connecting-IP", IP_A), ("CF-Connecting-IP", IP_B)],
    )
    assert code(response) == "no_client"


# -- Turnstile ------------------------------------------------------------------------------------


@pytest.mark.usefixtures("hosted_env")
def test_the_first_message_needs_a_turnstile_token(verifier: FakeVerifier) -> None:
    response = chat(client())
    assert response.status_code == 403
    assert response.json()["message"] == TURNSTILE_NEEDED
    assert code(response) == "turnstile_required"
    assert verifier.seen == []


@pytest.mark.usefixtures("hosted_env")
def test_a_passed_check_is_remembered_for_the_session(verifier: FakeVerifier) -> None:
    c = client()
    assert chat(c, check="tok-1").status_code == 422  # through to the app (a blank message)
    assert chat(c).status_code == 422  # no token needed again
    assert verifier.seen == [("tok-1", IP_A)]
    other = client()
    assert code(chat(other)) == "turnstile_required"  # another session is not verified


@pytest.mark.usefixtures("hosted_env")
def test_a_failed_check_is_refused_and_not_counted(
    verifier: FakeVerifier, fresh_state: HostedState
) -> None:
    verifier.answer = False
    response = chat(client(), check="bad")
    assert response.status_code == 403 and code(response) == "turnstile_failed"
    assert response.json()["message"] == TURNSTILE_FAILED
    assert fresh_state.ip_messages.used(IP_A, fresh_state.day()) == 0


@pytest.mark.usefixtures("hosted_env")
@pytest.mark.parametrize(
    "failure", [httpx.ConnectTimeout("timed out"), httpx.ConnectError("unreachable")]
)
def test_an_unreachable_or_timed_out_check_is_refused(
    verifier: FakeVerifier, failure: Exception
) -> None:
    """Fail-first (the advisor's point 3): siteverify unreachable or timed out -> refused."""
    verifier.answer = failure
    response = chat(client(), check="tok")
    assert response.status_code == 403 and code(response) == "turnstile_failed"


@pytest.mark.usefixtures("hosted_env")
def test_an_oversized_token_is_refused_unchecked(verifier: FakeVerifier) -> None:
    assert code(chat(client(), check="t" * 2049)) == "turnstile_failed"
    assert verifier.seen == []


def _siteverify(handler: Any) -> SiteVerify:
    return SiteVerify(transport=httpx.MockTransport(handler))


async def _verify(sv: SiteVerify) -> bool:
    return await sv.check_token("tok", IP_A)


@pytest.mark.parametrize(
    "reply",
    [
        lambda _r: httpx.Response(200, json={"success": False}),
        lambda _r: httpx.Response(200, json={"success": "true"}),
        lambda _r: httpx.Response(500, json={"success": True}),
        lambda _r: httpx.Response(200, text="not json"),
    ],
)
def test_siteverify_accepts_only_a_literal_success(
    monkeypatch: pytest.MonkeyPatch, reply: Any
) -> None:
    import asyncio

    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "secret")
    try:
        assert asyncio.run(_verify(_siteverify(reply))) is False
    except ValueError:
        pass  # unparseable: raised, which the middleware refuses


def test_siteverify_sends_the_secret_token_and_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from urllib.parse import parse_qs

    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "secret")
    sent: list[dict[str, list[str]]] = []

    def reply(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == hosted.SITEVERIFY_URL
        sent.append(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"success": True})

    assert asyncio.run(_verify(_siteverify(reply))) is True
    assert sent == [{"secret": ["secret"], "response": ["tok"], "remoteip": [IP_A]}]


def test_siteverify_with_no_secret_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    called: list[int] = []

    def reply(_r: httpx.Request) -> httpx.Response:
        called.append(1)
        return httpx.Response(200, json={"success": True})

    assert asyncio.run(_verify(_siteverify(reply))) is False
    assert called == []


# -- message limits


@pytest.mark.usefixtures("hosted_env")
def test_the_session_limit_answers_429_at_message_21() -> None:
    c = client()
    assert chat(c, check="t").status_code == 422
    for _ in range(19):
        assert chat(c).status_code == 422
    response = chat(c)
    assert response.status_code == 429
    assert code(response) == "session_limit" and response.json()["message"] == SESSION_LIMIT
    assert response.json()["isError"] is True and response.json()["isRetryable"] is False


@pytest.mark.usefixtures("hosted_env")
def test_the_ip_limit_answers_429_at_message_41_and_resets_next_utc_day(
    clock: Clock, fresh_state: HostedState
) -> None:
    for _ in range(2):
        c = client()
        assert chat(c, check="t").status_code == 422
        for _ in range(19):
            chat(c)
    third = client()
    response = chat(third, check="t")
    assert response.status_code == 429
    assert code(response) == "ip_limit" and response.json()["message"] == IP_LIMIT
    session = third.cookies.get(COOKIE).split(".")[0]  # type: ignore[union-attr]
    assert fresh_state.session_messages.used(session, 0) == 0  # given back, not spent
    assert chat(client(IP_B), check="t").status_code == 422  # another IP has its own budget
    clock.now += 86_400
    assert chat(third).status_code == 422  # the next day


@pytest.mark.usefixtures("hosted_env")
def test_a_scripted_answer_comes_through_under_the_limits(tmp_path: Path) -> None:
    class Retriever:
        def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
            return (RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold."),)

    with ScriptedLLM() as llm, serve_retriever(Retriever(), Caller) as (url, _):
        llm.reply_stream("Wash it cold [FAQ-001].")
        services = ChatServices(
            RagEndpoint(url, KEY), agent_runtime(base_url=llm.url, root=tmp_path / "rt")
        )
        app.dependency_overrides[chat_services] = lambda: services
        try:
            response = chat(client(), "How do I wash it?", check="t")
        finally:
            app.dependency_overrides.clear()
    assert response.status_code == 200
    assert "Wash it cold" in response.text


@pytest.mark.usefixtures("hosted_env")
def test_the_hosted_length_cap_is_500() -> None:
    c = client()
    over = chat(c, "a" * 500 + "?", check="t")
    assert over.status_code == 422
    assert (
        over.json()["message"]
        == TOO_LONG.format(n=500)
        == ("Please keep your message under 500 characters.")
    )
    assert "aaaa" not in over.text


# -- sessions, writes, staff


@pytest.mark.usefixtures("hosted_env")
def test_new_sessions_per_ip_per_hour(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    """SA-01 PR 2's F5: no cookie means a new session each time; churn is limited per IP."""
    monkeypatch.setenv("HOSTED_SESSIONS_PER_IP_HOUR", "3")
    statuses = [client().get("/api/cart").status_code for _ in range(4)]
    assert 429 not in statuses[:3] and statuses[3] == 429
    assert client(IP_B).get("/api/cart").status_code != 429
    clock.now += 3600
    assert client().get("/api/cart").status_code != 429


@pytest.mark.usefixtures("hosted_env")
def test_cart_writes_per_session_per_minute(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    monkeypatch.setenv("HOSTED_WRITES_PER_SESSION_MINUTE", "3")
    c = client()
    c.get("/api/cart")  # one session for every write below
    body = {"variant_id": "P0001-01", "quantity": 1, "key": "k" * 16}
    statuses = [c.post("/api/cart/items", json=body).status_code for _ in range(4)]
    assert 429 not in statuses[:3] and statuses[3] == 429
    clock.now += 60
    assert c.post("/api/cart/items", json=body).status_code != 429


@pytest.mark.usefixtures("hosted_env")
def test_staff_reads_per_ip_per_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    """OPS-1 L4 (3)."""
    monkeypatch.setenv("DEMO_STAFF_DASHBOARD", "1")
    monkeypatch.setenv("HOSTED_STAFF_PER_IP_MINUTE", "2")
    statuses = [client().get(STAFF_PREFIX + "/overview").status_code for _ in range(3)]
    assert statuses[:2] == [200, 200] and statuses[2] == 429


@pytest.mark.usefixtures("hosted_env")
def test_hosted_cookies_are_secure() -> None:
    response = client().get("/api/cart")
    assert "; Secure" in response.headers["set-cookie"]


# -- session isolation of Pay (demo) orders ------------------------------------------------------


def _order(store: DemoOrders, session: str | None, order_id: str, shopper: str = "S0001") -> None:
    store.record(
        shopper=shopper,
        session=session,
        order_id=order_id,
        placed_on="2026-12-04",
        status="confirmed",
        lines=[{"product_id": "P0001", "variant_id": "P0001-01", "quantity": 1}],
        total={"amount": "10.00", "currency": "USD"},
    )


@pytest.mark.usefixtures("hosted_env")
def test_hosted_demo_orders_are_kept_per_session() -> None:
    store = DemoOrders()
    _order(store, "a" * 32, "O000001")
    _order(store, "b" * 32, "O000002")
    assert [o["order_id"] for o in store.of("S0001", "a" * 32)] == ["O000001"]
    assert [o["order_id"] for o in store.of("S0001", "b" * 32)] == ["O000002"]
    assert store.of("S0001", "c" * 32) == []
    assert sorted((s, e["order_id"]) for s, e in store.everyone()) == [
        ("S0001", "O000001"),
        ("S0001", "O000002"),
    ]
    assert "a" * 32 not in json.dumps(store.everyone())


def test_with_hosting_off_demo_orders_are_kept_per_shopper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOSTED", raising=False)
    store = DemoOrders()
    _order(store, "a" * 32, "O000001")
    assert [o["order_id"] for o in store.of("S0001", "b" * 32)] == ["O000001"]
    assert [o["order_id"] for o in store.of("S0001")] == ["O000001"]


@pytest.mark.usefixtures("hosted_env")
def test_two_signed_in_sessions_see_only_their_own_orders(monkeypatch: pytest.MonkeyPatch) -> None:
    from northwind_gateway import demo_orders as demo_orders_module
    from northwind_gateway.orders import orders_lister

    monkeypatch.setenv("NORTHWIND_DEMO_SIGNIN", "1")
    monkeypatch.setenv("PORTAL_ALLOWED_HOSTS", "testserver")
    store = DemoOrders()
    monkeypatch.setattr(demo_orders_module, "demo_orders", lambda: store)
    import northwind_gateway.orders as orders_module

    monkeypatch.setattr(orders_module, "demo_orders", lambda: store)

    class NoSeeded:
        async def list(self, caller: Caller) -> list[dict[str, Any]]:
            return []

    app.dependency_overrides[orders_lister] = lambda: NoSeeded()
    try:
        first, second = client(), client(IP_B)
        for c in (first, second):
            signed = c.post(
                "/api/session/shopper",
                json={},
                headers={"X-Northwind-Portal": "1"},
            )
            assert signed.status_code < 300, signed.text
        session_a = first.cookies.get(COOKIE).split(".")[0]  # type: ignore[union-attr]
        _order(store, session_a, "O000001", shopper=DEMO_SHOPPER)
        mine = first.get("/api/orders").json()
        theirs = second.get("/api/orders").json()
    finally:
        app.dependency_overrides.clear()
    assert [o["order_id"] for o in mine["orders"]] == ["O000001"]
    assert theirs["orders"] == []


# -- pins


def test_the_prefix_and_proxy_path_match_their_owners() -> None:
    assert hosted.STAFF_PREFIX == STAFF_PREFIX
    assert hosted.PROXY_STATUS_PATH == HOSTING_STATUS_PATH
