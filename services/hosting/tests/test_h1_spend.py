"""H-1: `python -m northwind_hosting.spend` reads the ledger against its caps and writes nothing."""

from __future__ import annotations

from pathlib import Path

import pytest

from northwind_hosting.config import LIVE_OFF_FLAG
from northwind_hosting.ledger import HostedLedger
from northwind_hosting.spend import report

pytestmark = pytest.mark.req("H-1")


def env(volume: Path) -> dict[str, str]:
    return {
        "HOSTED": "1",
        "HOSTED_LEDGER_PATH": str(volume / "ledger.jsonl"),
        "HOSTED_STORE_DIR": str(volume),
        "HOSTED_CASSETTES": str(volume / "cassettes"),
        "HOSTED_DAILY_CAP_USD": "5",
        "HOSTED_TOTAL_CAP_USD": "20",
    }


def test_reports_today_total_and_caps(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    ledger_path.touch()
    ledger = HostedLedger(ledger_path, daily_cap_usd=5, total_cap_usd=20)
    hold = ledger.reserve(model="claude-sonnet-5-5", worst_case_usd=0.25)
    ledger.settle(hold, None)  # an errored call keeps its worst case
    before = ledger_path.read_bytes()
    code, text = report(env(tmp_path))
    assert code == 0
    assert "today (UTC): $0.2500 of $5.00" in text
    assert "total:       $0.2500 of $20.00" in text
    assert "off-switch:  not set" in text
    assert ledger_path.read_bytes() == before  # read only


def test_an_open_reservation_counts_at_its_worst_case(tmp_path: Path) -> None:
    (tmp_path / "ledger.jsonl").touch()
    HostedLedger(tmp_path / "ledger.jsonl", daily_cap_usd=5, total_cap_usd=20).reserve(
        model="claude-sonnet-5-5", worst_case_usd=0.5
    )
    _code, text = report(env(tmp_path))
    assert "today (UTC): $0.5000" in text


def test_shows_the_off_switch(tmp_path: Path) -> None:
    (tmp_path / "ledger.jsonl").touch()
    (tmp_path / LIVE_OFF_FLAG).touch()
    _code, text = report(env(tmp_path))
    assert "off-switch:  set" in text


def test_a_missing_ledger_is_reported_as_live_off_and_not_created(tmp_path: Path) -> None:
    code, text = report(env(tmp_path))
    assert code == 2
    assert "live is off" in text
    assert not (tmp_path / "ledger.jsonl").exists()


def test_refused_settings_exit_2(tmp_path: Path) -> None:
    code, text = report({**env(tmp_path), "HOSTED": "0"})
    assert code == 2
    assert text.startswith("settings refused")
