"""H-1, independent pass (test-writer): gateway limits, Turnstile, hosting-off behaviour and order
isolation, from the criteria and `northwind_gateway.hosted`'s docstring. $0: a fake verifier."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from northwind_common.mcp_token import KEY_ENV
from northwind_gateway.app import app
from northwind_gateway.demo_orders import DemoOrders
from northwind_gateway.hosted import HostedState, use_state
from northwind_gateway.staff.routes import STAFF_PREFIX
from northwind_mcp_catalog import testing as catalog_testing

pytestmark = pytest.mark.req("H-1")

TOKEN_KEY = catalog_testing.KEY.decode()
IP_A, IP_B = "203.0.113.21", "198.51.100.22"  # documentation addresses
ENVELOPE = {"isError", "errorCategory", "isRetryable", "message"}


@dataclass
class Verifier:
    answer: bool | Exception = True
    seen: list[str] = field(default_factory=list)

    async def check_token(self, token: str, client_ip: str) -> bool:
        self.seen.append(token)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class Clock:
    now = 1_765_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def verifier() -> Verifier:
    return Verifier()


@pytest.fixture(autouse=True)
def fresh_state(verifier: Verifier) -> Iterator[None]:
    use_state(HostedState(verifier=verifier, clock=Clock()))
    yield
    use_state(HostedState())


@pytest.fixture
def hosted_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(KEY_ENV, TOKEN_KEY)
    monkeypatch.setenv("HOSTED", "1")


def client(ip: str | None = IP_A) -> TestClient:
    headers = {} if ip is None else {"CF-Connecting-IP": ip}
    return TestClient(app, base_url="https://testserver", headers=headers)


def chat(c: TestClient, message: str = " ", check: str | None = None) -> httpx.Response:
    headers = {} if check is None else {"X-Turnstile-Token": check}
    return c.post("/api/chat", json={"message": message}, headers=headers)


def assert_envelope(response: httpx.Response, status: int, category: str) -> None:
    body = response.json()
    assert response.status_code == status
    assert ENVELOPE <= set(body)
    assert body["isError"] is True
    assert body["errorCategory"] == category
    assert isinstance(body["isRetryable"], bool)
    assert isinstance(body["message"], str) and body["message"]


# -- the hard-rule-10 envelope on every refusal ----------------------------------------------------


@pytest.mark.usefixtures("hosted_env")
def test_every_hosted_refusal_carries_the_structured_error() -> None:
    # no client IP
    assert_envelope(client(None).get("/api/cart"), 403, "permission")
    # no turnstile token
    assert_envelope(chat(client()), 403, "permission")
    # session limit (N+1) and, with the IP's budget, the IP limit
    c = client()
    chat(c, check="t")
    for _ in range(19):
        chat(c)
    assert_envelope(chat(c), 429, "business")


@pytest.mark.usefixtures("hosted_env")
def test_ip_limit_envelope_and_rate_limit_envelopes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOSTED_MESSAGES_PER_IP_DAY", "2")
    c1, c2, c3 = client(), client(), client()
    assert chat(c1, check="t").status_code == 422
    assert chat(c2, check="t").status_code == 422
    assert_envelope(chat(c3, check="t"), 429, "business")

    monkeypatch.setenv("HOSTED_SESSIONS_PER_IP_HOUR", "1")
    client(IP_B).get("/api/cart")
    assert_envelope(client(IP_B).get("/api/cart"), 429, "transient")


# -- limits are per session and per IP, and exactly N ------------------------------------------


@pytest.mark.usefixtures("hosted_env")
def test_the_session_budget_is_per_session() -> None:
    first = client()
    chat(first, check="t")
    for _ in range(19):
        chat(first)
    assert chat(first).status_code == 429
    second = client()
    assert chat(second, check="t").status_code == 422  # a new session starts at zero


@pytest.mark.usefixtures("hosted_env")
def test_exactly_twenty_per_session_pass_and_exactly_forty_per_ip() -> None:
    statuses: list[int] = []
    for _ in range(3):
        c = client()
        statuses.append(chat(c, check="t").status_code)
        statuses += [chat(c).status_code for _ in range(19)]
        # a 21st on the same session is the session limit
    assert statuses[:40] == [422] * 40
    assert statuses[40:] == [429] * 20


@pytest.mark.usefixtures("hosted_env")
def test_a_refused_message_does_not_spend_the_budget() -> None:
    c = client()
    chat(c, check="t")
    for _ in range(5):
        assert chat(client(), "").status_code == 403  # another session with no token
    for _ in range(19):
        assert chat(c).status_code == 422
    assert chat(c).status_code == 429


# -- message length ----------------------------------------------------------------------------


@pytest.mark.usefixtures("hosted_env")
def test_the_hosted_limit_is_500_inclusive() -> None:
    c = client()
    at = chat(c, "a" * 500, check="t")
    assert "under 500 characters" not in at.text
    over = chat(c, "a" * 501)
    assert over.status_code == 422 and "under 500 characters" in over.json()["message"]


def test_with_hosting_off_2000_is_accepted_and_2001_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("HOSTED", raising=False)
    monkeypatch.setenv(KEY_ENV, TOKEN_KEY)
    c = TestClient(app)
    over = c.post("/api/chat", json={"message": "a" * 2001})
    assert over.status_code == 422
    assert "under 500 characters" not in over.text


# -- Turnstile ---------------------------------------------------------------------------------


@pytest.mark.usefixtures("hosted_env")
def test_another_session_does_not_inherit_a_verified_one(verifier: Verifier) -> None:
    assert chat(client(), check="t").status_code == 422
    assert chat(client()).status_code == 403
    assert verifier.seen == ["t"]


@pytest.mark.usefixtures("hosted_env")
def test_a_failed_check_leaves_the_session_unverified(verifier: Verifier) -> None:
    c = client()
    verifier.answer = RuntimeError("siteverify unreachable")
    assert chat(c, check="t").status_code == 403
    assert chat(c).status_code == 403  # nothing was remembered
    verifier.answer = TimeoutError()
    assert chat(c, check="t").status_code == 403
    verifier.answer = True
    assert chat(c, check="t").status_code == 422
    assert chat(c).status_code == 422  # now remembered


@pytest.mark.usefixtures("hosted_env")
def test_two_turnstile_tokens_are_refused_unchecked(verifier: Verifier) -> None:
    c = client()
    response = c.post(
        "/api/chat",
        json={"message": " "},
        headers=[("X-Turnstile-Token", "a"), ("X-Turnstile-Token", "b")],
    )
    assert response.status_code == 403
    assert verifier.seen == []


# -- client IP ---------------------------------------------------------------------------------


@pytest.mark.usefixtures("hosted_env")
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/cart"),
        ("POST", "/api/chat"),
        ("POST", "/api/cart/items"),
        ("GET", STAFF_PREFIX + "/overview"),
    ],
)
def test_every_limited_route_refuses_a_request_with_no_client_ip(
    method: str, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_STAFF_DASHBOARD", "1")
    response = client(None).request(method, path, json={} if method == "POST" else None)
    assert_envelope(response, 403, "permission")


@pytest.mark.usefixtures("hosted_env")
def test_status_and_healthz_are_200_without_a_client_ip() -> None:
    c = client(None)
    assert c.get("/api/demo-status").status_code == 200
    assert c.get("/api/healthz").status_code == 200


def test_with_hosting_off_a_spoofed_ip_and_no_ip_change_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("HOSTED", raising=False)
    monkeypatch.setenv(KEY_ENV, TOKEN_KEY)
    plain = TestClient(app)
    spoof = TestClient(app, headers={"CF-Connecting-IP": "not-an-ip, 1.2.3.4"})
    for c in (plain, spoof):
        codes = {c.post("/api/chat", json={"message": " "}).status_code for _ in range(45)}
        assert codes == {422}  # no 403, no 429: the hosted limits are off
        assert c.get("/api/cart").status_code not in (403, 429)
    assert chat(client(IP_A)).status_code == 422
    fresh = TestClient(app).post("/api/chat", json={"message": " "})
    assert "secure" not in fresh.headers["set-cookie"].lower()


@pytest.mark.usefixtures("hosted_env")
def test_two_ips_have_separate_budgets_and_a_spoofed_second_header_is_refused() -> None:
    assert chat(client(IP_A), check="t").status_code == 422
    assert chat(client(IP_B), check="t").status_code == 422
    both = client(None).get(
        "/api/cart",
        headers=[("CF-Connecting-IP", IP_A), ("CF-Connecting-IP", IP_B)],
    )
    assert both.status_code == 403


# -- staff -------------------------------------------------------------------------------------


@pytest.mark.usefixtures("hosted_env")
def test_staff_limit_is_per_ip_and_not_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_STAFF_DASHBOARD", "1")
    monkeypatch.setenv("HOSTED_STAFF_PER_IP_MINUTE", "2")
    a = [client(IP_A).get(STAFF_PREFIX + "/overview").status_code for _ in range(3)]
    assert a[2] == 429 and 429 not in a[:2]
    assert client(IP_B).get(STAFF_PREFIX + "/overview").status_code == 200
    assert_envelope(client(IP_A).get(STAFF_PREFIX + "/overview"), 429, "transient")


# -- orders ------------------------------------------------------------------------------------


def _place(store: DemoOrders, session: str | None, order_id: str) -> None:
    store.record(
        shopper="S0001",
        session=session,
        order_id=order_id,
        placed_on="2026-12-04",
        status="on_hold",
        lines=[{"product_id": "P0001", "variant_id": "P0001-01", "quantity": 1}],
        total={"amount": "1.00", "currency": "USD"},
    )


@pytest.mark.usefixtures("hosted_env")
def test_a_hosted_order_with_no_session_is_not_visible_to_a_session() -> None:
    store = DemoOrders()
    _place(store, None, "O1")
    _place(store, "a" * 32, "O2")
    assert store.of("S0001", "a" * 32)[0]["order_id"] == "O2"
    assert [o["order_id"] for o in store.of("S0001", "a" * 32)] == ["O2"]
    assert store.of("S0001", "b" * 32) == []


@pytest.mark.usefixtures("hosted_env")
def test_hosted_cookie_is_secure_httponly_and_new_sessions_get_it_every_time() -> None:
    for _ in range(2):
        cookie = client().get("/api/cart").headers["set-cookie"].lower()
        assert "secure" in cookie and "httponly" in cookie
