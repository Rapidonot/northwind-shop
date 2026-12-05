"""H-1: the gateway side of the security review's fixes (`2026-12-04-H-1-security-review.md`).

- M2: hosted, `POST /api/handoff` needs a session that passed Turnstile, counts as one message
  against the session's and the IP's budgets, and caps shopper turns at the hosted length.
- L2: an IPv6 client is counted by its /64; a value that is not an IP address is refused;
  siteverify still gets the visitor's own address.
- L3: hosted, a signed-in visitor's handoff is the session's own, not the shared demo shopper's.
- L5: `/api/demo-status` asks the proxy at most once per few seconds.
$0: a fake verifier, a spy desk, no Cloudflare and no model.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

import northwind_gateway.hosted as hosted
from northwind_assistant.caller import Caller
from northwind_backend.errors import Ok
from northwind_backend.handoff import HandoffReceipt, HandoffRequest
from northwind_common.mcp_token import KEY_ENV
from northwind_gateway.app import app
from northwind_gateway.handoff import MAX_HOSTED_TRANSCRIPT_CHARS, cart_reader, handoff_desk
from northwind_gateway.hosted import LIVE_CACHE_SECONDS, HostedState, client_key, use_state
from northwind_gateway.settings import shopper_caller
from northwind_gateway.signin import DEMO_SHOPPER
from northwind_mcp_catalog import testing as catalog_testing

pytestmark = pytest.mark.req("H-1")

IP_A = "203.0.113.7"
V6_A, V6_A2, V6_B = "2001:db8::1", "2001:db8::ffff:2", "2001:db8:0:1::1"  # documentation range
APP_SESSION = "0123456789abcdef0123456789abcdef"


@dataclass
class FakeVerifier:
    seen: list[tuple[str, str]] = field(default_factory=list)

    async def check_token(self, token: str, client_ip: str) -> bool:
        self.seen.append((token, client_ip))
        return True


class Clock:
    def __init__(self) -> None:
        self.now = 1_765_000_000.0

    def __call__(self) -> float:
        return self.now


class SpyDesk:
    def __init__(self) -> None:
        self.requests: list[HandoffRequest] = []

    def known(self, identity: Any) -> bool:
        return any(r.identity == identity for r in self.requests)

    async def request(self, request: HandoffRequest, *, dry_run: bool = False) -> Any:
        self.requests.append(request)
        return Ok(HandoffReceipt("H000007"))


class NoCart:
    async def read(self, caller: Caller) -> Any:
        return None


@pytest.fixture
def verifier() -> FakeVerifier:
    return FakeVerifier()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture(autouse=True)
def fresh_state(
    verifier: FakeVerifier, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    monkeypatch.setenv(KEY_ENV, catalog_testing.KEY.decode())
    use_state(HostedState(verifier=verifier, clock=clock))
    yield
    use_state(HostedState())
    app.dependency_overrides.clear()


@pytest.fixture
def hosted_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOSTED", "1")


@pytest.fixture
def desk() -> SpyDesk:
    spy = SpyDesk()
    app.dependency_overrides[handoff_desk] = lambda: spy
    app.dependency_overrides[cart_reader] = lambda: NoCart()
    app.dependency_overrides[shopper_caller] = lambda: Caller(region="US", session=APP_SESSION)
    return spy


def client(ip: str = IP_A) -> TestClient:
    return TestClient(app, base_url="https://testserver", headers={"CF-Connecting-IP": ip})


def chat(c: TestClient, check: str | None = None) -> httpx.Response:
    headers = {} if check is None else {"X-Turnstile-Token": check}
    return c.post("/api/chat", json={"message": " "}, headers=headers)


def handoff(c: TestClient, turns: list[dict[str, str]] | None = None) -> httpx.Response:
    return c.post("/api/handoff", json={"turns": turns or [], "trigger": "button"})


def code(response: httpx.Response) -> str | None:
    body = response.json()
    return body.get("code") if isinstance(body, dict) else None


# -- M2: the handoff ---------------------------------------------------------------------------


@pytest.mark.usefixtures("hosted_on")
def test_a_handoff_from_an_unchecked_session_is_refused(desk: SpyDesk) -> None:
    c = client()
    response = handoff(c)
    assert response.status_code == 403
    assert code(response) == "turnstile_required"
    body = response.json()
    assert body["isError"] is True and body["errorCategory"] == "permission"
    assert desk.requests == []


@pytest.mark.usefixtures("hosted_on")
def test_a_turnstile_token_on_the_handoff_itself_is_not_taken(
    desk: SpyDesk, verifier: FakeVerifier
) -> None:
    response = client().post(
        "/api/handoff",
        json={"turns": [], "trigger": "button"},
        headers={"X-Turnstile-Token": "tok"},
    )
    assert code(response) == "turnstile_required"
    assert verifier.seen == []
    assert desk.requests == []


@pytest.mark.usefixtures("hosted_on")
def test_a_checked_session_can_ask_for_a_person(desk: SpyDesk) -> None:
    c = client()
    assert chat(c, check="tok").status_code == 422  # verified; a blank message
    assert handoff(c).status_code == 202
    assert len(desk.requests) == 1


@pytest.mark.usefixtures("hosted_on")
def test_a_handoff_spends_one_message_from_the_session_budget(
    desk: SpyDesk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOSTED_MESSAGES_PER_SESSION", "2")
    c = client()
    assert chat(c, check="tok").status_code == 422  # 1
    assert handoff(c).status_code == 202  # 2
    over = handoff(c)
    assert over.status_code == 429 and code(over) == "session_limit"
    assert code(chat(c)) == "session_limit"
    assert len(desk.requests) == 1


@pytest.mark.usefixtures("hosted_on")
def test_a_handoff_spends_one_message_from_the_ip_budget(
    desk: SpyDesk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOSTED_MESSAGES_PER_IP_DAY", "2")
    c = client()
    assert chat(c, check="tok").status_code == 422  # 1
    assert handoff(c).status_code == 202  # 2
    other = client()  # another session, same IP
    assert code(chat(other, check="tok")) == "ip_limit"


@pytest.mark.usefixtures("hosted_on")
def test_a_hosted_shopper_turn_is_capped_at_the_hosted_length(desk: SpyDesk) -> None:
    c = client()
    chat(c, check="tok")
    long_turn = [{"role": "shopper", "text": "a" * 501}]
    response = handoff(c, long_turn)
    assert response.status_code == 422
    assert "500" in response.json()["message"]
    assert desk.requests == []
    fits = [{"role": "shopper", "text": "a" * 500}, {"role": "assistant", "text": "b" * 2000}]
    assert handoff(c, fits).status_code == 202


@pytest.mark.usefixtures("hosted_on")
def test_a_hosted_transcript_is_capped_in_total_whatever_the_roles_say(desk: SpyDesk) -> None:
    """Re-review N1: the role is the client's word, so the turns together are bounded too."""
    assert MAX_HOSTED_TRANSCRIPT_CHARS == 8000
    c = client()
    chat(c, check="tok")
    over = [{"role": "assistant", "text": "b" * 2000} for _ in range(4)]
    over.append({"role": "shopper", "text": "a"})
    response = handoff(c, over)
    assert response.status_code == 422
    assert "8000" in response.json()["message"]
    assert desk.requests == []
    assert handoff(c, over[:4]).status_code == 202  # exactly 8,000


def test_with_hosting_off_the_handoff_is_as_before(desk: SpyDesk) -> None:
    turns = [{"role": "shopper", "text": "a" * 2000}]
    assert TestClient(app).post("/api/handoff", json={"turns": turns}).status_code == 202
    assert len(desk.requests) == 1


# -- L3: a hosted signed-in handoff is the session's own ----------------------------------------


@pytest.mark.parametrize(("hosted_value", "kind"), [("1", "session"), (None, "shopper")])
def test_a_signed_in_handoff_identity(
    desk: SpyDesk, monkeypatch: pytest.MonkeyPatch, hosted_value: str | None, kind: str
) -> None:
    if hosted_value is None:
        monkeypatch.delenv("HOSTED", raising=False)
    else:
        monkeypatch.setenv("HOSTED", hosted_value)
    caller = Caller(region="US", session=APP_SESSION, shopper_id=DEMO_SHOPPER)
    app.dependency_overrides[shopper_caller] = lambda: caller
    c = client()
    if hosted_value:
        chat(c, check="tok")
    assert handoff(c).status_code == 202
    assert desk.requests[0].identity.kind == kind


@pytest.mark.usefixtures("hosted_on")
def test_two_hosted_signed_in_sessions_get_their_own_case(desk: SpyDesk) -> None:
    for session in ("a" * 32, "b" * 32):
        caller = Caller(region="US", session=session, shopper_id=DEMO_SHOPPER)
        app.dependency_overrides[shopper_caller] = lambda caller=caller: caller
        c = client()
        chat(c, check="tok")
        response = handoff(c)
        assert response.status_code == 202
        assert response.json()["repeat"] is False
    first, second = desk.requests
    assert first.identity != second.identity


# -- L2: IPv6 by /64 ----------------------------------------------------------------------------


def test_client_key() -> None:
    assert client_key("203.0.113.7") == "203.0.113.7"
    assert client_key("2001:db8::1") == "2001:db8::/64"
    assert client_key("2001:db8::ffff:2") == "2001:db8::/64"
    assert client_key("2001:db8:0:1::1") == "2001:db8:0:1::/64"
    assert client_key("::ffff:203.0.113.7") == "203.0.113.7"
    for bad in ("", "not-an-ip", "203.0.113.7:443", "2001:db8::/64", "1.2.3"):
        assert client_key(bad) is None, bad


@pytest.mark.usefixtures("hosted_on")
def test_one_ipv6_64_shares_one_daily_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOSTED_MESSAGES_PER_IP_DAY", "1")
    assert chat(client(V6_A), check="tok").status_code == 422
    assert code(chat(client(V6_A2), check="tok")) == "ip_limit"
    assert chat(client(V6_B), check="tok").status_code == 422  # another /64


@pytest.mark.usefixtures("hosted_on")
def test_a_client_header_that_is_not_an_ip_is_refused() -> None:
    response = chat(client("not-an-ip"), check="tok")
    assert response.status_code == 403
    assert code(response) == "no_client"


@pytest.mark.usefixtures("hosted_on")
def test_siteverify_gets_the_visitors_own_address(verifier: FakeVerifier) -> None:
    chat(client(V6_A2), check="tok")
    assert verifier.seen == [("tok", V6_A2)]


# -- L5: the status is cached ------------------------------------------------------------------


@pytest.mark.usefixtures("hosted_on")
def test_the_status_asks_the_proxy_at_most_once_per_window(
    monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    calls: list[int] = []
    answers = iter([True, False])

    async def proxy_live() -> bool:
        calls.append(1)
        return next(answers)

    monkeypatch.setattr(hosted, "_proxy_live", proxy_live)
    c = TestClient(app)
    for _ in range(20):
        assert c.get("/api/demo-status").json()["live"] is True
    assert len(calls) == 1
    clock.now += LIVE_CACHE_SECONDS + 0.1
    assert c.get("/api/demo-status").json()["live"] is False
    assert len(calls) == 2


@pytest.mark.usefixtures("hosted_on")
def test_status_requests_at_once_share_one_proxy_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-review N2: requests that arrive while a read is in flight wait on it."""
    calls: list[int] = []
    gate = asyncio.Event()

    async def proxy_live() -> bool:
        calls.append(1)
        await gate.wait()
        return True

    monkeypatch.setattr(hosted, "_proxy_live", proxy_live)

    async def run() -> list[bool]:
        waiting = [asyncio.create_task(hosted._cached_live()) for _ in range(25)]
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        gate.set()
        return await asyncio.gather(*waiting)

    assert asyncio.run(run()) == [True] * 25
    assert len(calls) == 1


@pytest.mark.usefixtures("hosted_on")
def test_a_failed_shared_read_does_not_stick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-review N2: one read in flight per loop; a read that raised is not reused."""
    answers: list[object] = [RuntimeError("down"), True]

    async def proxy_live() -> bool:
        answer = answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return bool(answer)

    monkeypatch.setattr(hosted, "_proxy_live", proxy_live)

    async def run() -> bool:
        with pytest.raises(RuntimeError):
            await hosted._cached_live()
        return await hosted._cached_live()

    assert asyncio.run(run()) is True
