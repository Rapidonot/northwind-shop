"""Row #36 PR 1, item 27 (docs/reviews/2026-11-28-sa01-followups-input.md): a second handoff in
the same session repeated the first notice as if a new one had opened. The desk already returns
the first reference for a known identity; the 202 now says so (`repeat`), with its own fixed
notice, so the portal can say the request is already with the care team. Failing first on base
60959b7."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_assistant.caller import Caller
from northwind_backend.errors import Ok
from northwind_backend.handoff import HandoffReceipt, HandoffRequest
from northwind_common.mcp_token import KEY_ENV
from northwind_gateway.app import app
from northwind_gateway.handoff import ALREADY_NOTICE, NOTICE, cart_reader, handoff_desk
from northwind_gateway.settings import shopper_caller
from northwind_mcp_catalog import testing as catalog_testing

pytestmark = pytest.mark.req("SA-06")

SESSION = "0123456789abcdef0123456789abcdef"


class SpyDesk:
    """As the real desk: a known identity gets its first reference back."""

    def __init__(self) -> None:
        self.requests: list[HandoffRequest] = []

    def known(self, identity: Any) -> bool:
        return any(r.identity == identity for r in self.requests)

    async def request(self, request: HandoffRequest, *, dry_run: bool = False) -> Any:
        self.requests.append(request)
        return Ok(HandoffReceipt("H000007"))


class SpyCart:
    async def read(self, caller: Caller) -> Any:
        return None


def use(desk: SpyDesk, caller: Caller) -> None:
    app.dependency_overrides[handoff_desk] = lambda: desk
    app.dependency_overrides[cart_reader] = lambda: SpyCart()
    app.dependency_overrides[shopper_caller] = lambda: caller


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv(KEY_ENV, catalog_testing.KEY.decode())
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_the_first_request_is_new_and_the_second_says_it_is_a_repeat(client: TestClient) -> None:
    desk = SpyDesk()
    use(desk, Caller(region="US", session=SESSION))
    first = client.post("/api/handoff", json={"turns": [], "trigger": "button"})
    second = client.post("/api/handoff", json={"turns": [], "trigger": "message"})
    assert first.status_code == second.status_code == 202
    assert first.json() == {
        "status": "queued",
        "reference": "H000007",
        "notice": NOTICE,
        "repeat": False,
    }
    assert second.json() == {
        "status": "queued",
        "reference": "H000007",
        "notice": ALREADY_NOTICE,
        "repeat": True,
    }


def test_the_repeat_notice_is_fixed_text_that_still_says_it_is_an_ai() -> None:
    """NFR-08: until a person replies, the shopper is still told it is an AI assistant."""
    assert "already" in ALREADY_NOTICE and "AI assistant" in ALREADY_NOTICE
    assert "{" not in ALREADY_NOTICE and ALREADY_NOTICE != NOTICE


def test_a_different_session_is_not_a_repeat(client: TestClient) -> None:
    desk = SpyDesk()
    use(desk, Caller(region="US", session=SESSION))
    client.post("/api/handoff", json={"turns": []})
    use(desk, Caller(region="US", session="f" * 32))
    other = client.post("/api/handoff", json={"turns": []})
    assert other.json()["repeat"] is False and other.json()["notice"] == NOTICE
