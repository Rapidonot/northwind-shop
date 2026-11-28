"""Row #36 PR 1, test-writer pass: edge cases for item 27 (handoff repeat, SA-06) and the chat
card photo flag (item 2, SA-01). Written from the criteria and the public interface."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_assistant.caller import Caller
from northwind_assistant.source_cards import SourceCard
from northwind_assistant.turn import Citations
from northwind_backend.errors import Ok
from northwind_backend.handoff import HandoffReceipt, HandoffRequest
from northwind_common.mcp_token import KEY_ENV
from northwind_gateway.app import app
from northwind_gateway.chat import _event
from northwind_gateway.handoff import ALREADY_NOTICE, NOTICE, cart_reader, handoff_desk
from northwind_gateway.settings import shopper_caller
from northwind_mcp_catalog import testing as catalog_testing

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


# -- item 27 ----------------------------------------------------------------------------------


@pytest.mark.req("SA-06")
def test_27_every_request_after_the_first_stays_a_repeat_with_the_same_reference(
    client: TestClient,
) -> None:
    use(SpyDesk(), Caller(region="US", session=SESSION))
    bodies = [
        client.post("/api/handoff", json={"turns": [], "trigger": t}).json()
        for t in ("button", "message", "button", "message")
    ]
    assert [b["repeat"] for b in bodies] == [False, True, True, True]
    assert {b["reference"] for b in bodies} == {"H000007"}
    assert [b["notice"] for b in bodies] == [NOTICE, ALREADY_NOTICE, ALREADY_NOTICE, ALREADY_NOTICE]


@pytest.mark.req("SA-06")
def test_27_a_known_identity_is_a_repeat_on_its_first_request_after_a_reload(
    client: TestClient,
) -> None:
    caller = Caller(region="US", session=SESSION)
    earlier = SpyDesk()
    use(earlier, caller)
    client.post("/api/handoff", json={"turns": []})
    # A new process (a reload of the portal): the desk already knows the identity.
    desk = SpyDesk()
    desk.requests.extend(earlier.requests)
    use(desk, caller)
    body = client.post("/api/handoff", json={"turns": []}).json()
    assert body["repeat"] is True and body["notice"] == ALREADY_NOTICE


@pytest.mark.req("SA-06")
def test_27_the_response_carries_only_the_known_fields(client: TestClient) -> None:
    use(SpyDesk(), Caller(region="US", session=SESSION))
    body = client.post("/api/handoff", json={"turns": []}).json()
    assert set(body) == {"status", "reference", "notice", "repeat"}
    assert isinstance(body["repeat"], bool)


@pytest.mark.req("SA-06")
def test_27_both_notices_are_fixed_text_and_disclose_the_ai() -> None:
    """NFR-08: the repeat notice never drops the AI disclosure; neither carries a placeholder or
    markup from a request."""
    for notice in (NOTICE, ALREADY_NOTICE):
        assert "AI assistant" in notice
        assert "{" not in notice and "<" not in notice


@pytest.mark.req("SA-06")
def test_27_the_trigger_text_cannot_change_the_notice(client: TestClient) -> None:
    use(SpyDesk(), Caller(region="US", session=SESSION))
    client.post("/api/handoff", json={"turns": []})
    body = client.post("/api/handoff", json={"turns": [], "trigger": "message"}).json()
    assert body["notice"] == ALREADY_NOTICE


# -- chat card photo flag (item 2) -------------------------------------------------------------


def cards(*sources: SourceCard) -> list[dict[str, object]]:
    event = _event(Citations(tuple(s.source_id for s in sources), sources))
    data = event.data
    assert isinstance(data, dict)
    return list(data["sources"])


@pytest.fixture
def photos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "P0004.webp").write_bytes(b"x")
    monkeypatch.setenv("PORTAL_PHOTO_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.req("SA-01")
@pytest.mark.parametrize(
    ("source_id", "expected"),
    [
        ("P0004", True),
        ("P0004-RST-REL-M", True),
        ("P0004-RST-REL-XL", True),
        ("P00041", False),
        ("P0004x", False),
        ("P0040", False),
        ("P0005", False),
        ("p0004", False),
    ],
)
def test_photo_flag_follows_the_product_id_prefix_exactly(
    photos: Path, source_id: str, expected: bool
) -> None:
    kind = "variant" if "-" in source_id else "product"
    shown = cards(SourceCard(source_id, kind, "Name"))
    assert shown[0].get("photo") is expected


@pytest.mark.req("SA-01")
@pytest.mark.parametrize("kind", ["review", "document", "faq", "guide", "policy"])
def test_a_non_product_card_with_a_product_like_id_gets_no_photo_field(
    photos: Path, kind: str
) -> None:
    shown = cards(SourceCard("P0004", kind, "Looks like a product id"))
    assert "photo" not in shown[0]


@pytest.mark.req("SA-01")
def test_a_directory_or_dangling_link_named_like_a_photo_is_no_photo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "P0004.webp").mkdir()
    os.symlink(tmp_path / "nowhere.webp", tmp_path / "P0006.webp")
    monkeypatch.setenv("PORTAL_PHOTO_DIR", str(tmp_path))
    shown = cards(
        SourceCard("P0004", "product", "A"),
        SourceCard("P0006", "product", "B"),
    )
    assert [c["photo"] for c in shown] == [False, False]


@pytest.mark.req("SA-01")
def test_other_file_names_in_the_photo_directory_count_for_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("P0004.webp.bak", "P0004.png", "xP0004.webp", "P0004.WEBP", "../P0004.webp"):
        try:
            (tmp_path / name).write_bytes(b"x")
        except OSError:
            continue
    monkeypatch.setenv("PORTAL_PHOTO_DIR", str(tmp_path))
    assert cards(SourceCard("P0004", "product", "A"))[0]["photo"] is False


@pytest.mark.req("SA-01")
def test_the_photo_flag_is_a_real_boolean(photos: Path) -> None:
    shown = cards(SourceCard("P0004", "product", "A"), SourceCard("P0009", "product", "B"))
    assert all(type(c["photo"]) is bool for c in shown)


@pytest.mark.req("SA-01")
def test_the_card_never_leaks_the_photo_directory_path(photos: Path) -> None:
    shown = cards(SourceCard("P0004", "product", "A"))
    assert str(photos) not in repr(shown)
