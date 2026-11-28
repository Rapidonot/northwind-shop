"""Row #36 PR 1, item 2 (the user's change at the look, 2026-11-28): the chat's product card shows
the product photo, as the grid does. The gateway says whether one exists, from the same
`shop.photo_ids()` the grid's tiles read; with none, the card's image box stays plain. Failing first
on 944b9aa."""

from __future__ import annotations

from pathlib import Path

import pytest

from northwind_assistant.source_cards import SourceCard
from northwind_assistant.turn import Citations
from northwind_gateway.chat import _event

pytestmark = pytest.mark.req("SA-01")


@pytest.fixture
def photos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "P0004.webp").write_bytes(b"x")
    monkeypatch.setenv("PORTAL_PHOTO_DIR", str(tmp_path))
    return tmp_path


def cards(*sources: SourceCard) -> list[dict[str, object]]:
    event = _event(Citations(tuple(s.source_id for s in sources), sources))
    data = event.data
    assert isinstance(data, dict)
    return list(data["sources"])


def test_a_product_or_variant_card_says_whether_its_product_has_a_photo(photos: Path) -> None:
    shown = cards(
        SourceCard("P0004", "product", "Brindlemoor Gale Rain Jacket"),
        SourceCard("P0004-RST-REL-M", "variant", "Brindlemoor Gale Rain Jacket"),
        SourceCard("P0005", "product", "Brindlemoor Squall Rain Jacket"),
    )
    assert [card.get("photo") for card in shown] == [True, True, False]


def test_no_other_card_gets_a_photo_field(photos: Path) -> None:
    shown = cards(SourceCard("FAQ-019", "document", "Returns"), SourceCard("R00001", "review"))
    assert all("photo" not in card for card in shown)


def test_a_missing_photo_directory_means_no_photos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PORTAL_PHOTO_DIR", str(tmp_path / "none"))
    assert cards(SourceCard("P0004", "product", "Gale"))[0]["photo"] is False
