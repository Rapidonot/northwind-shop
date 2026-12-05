"""H-1: the hosted proxy's startup refusals (plan item 2, no recording of visitors)."""

from __future__ import annotations

from pathlib import Path

import pytest

from northwind_hosting.config import (
    DEFAULT_DAILY_CAP_USD,
    DEFAULT_TOTAL_CAP_USD,
    StartupRefused,
    inside_checkout,
    settings_from,
)

pytestmark = pytest.mark.req("H-1")


def env(tmp_path: Path, **extra: str) -> dict[str, str]:
    (tmp_path / "volume").mkdir(exist_ok=True)
    base = {
        "HOSTED": "1",
        "HOSTED_LEDGER_PATH": str(tmp_path / "volume" / "ledger.jsonl"),
        "HOSTED_STORE_DIR": str(tmp_path / "volume"),
        "HOSTED_CASSETTES": str(tmp_path / "cassettes"),
    }
    return {**base, **extra}


def test_the_picks_are_the_defaults(tmp_path: Path) -> None:
    settings = settings_from(env(tmp_path))
    assert (DEFAULT_DAILY_CAP_USD, DEFAULT_TOTAL_CAP_USD) == (5.0, 20.0)  # P1, P2
    assert (settings.daily_cap_usd, settings.total_cap_usd) == (5.0, 20.0)
    assert settings.suites == ("assistant-smoke",)


def test_live_is_off_unless_hosted_live_is_exactly_1(tmp_path: Path) -> None:
    assert settings_from(env(tmp_path)).live_at_start is False
    for value in ("0", "true", "yes", " 1", ""):
        assert settings_from(env(tmp_path, HOSTED_LIVE=value)).live_at_start is False
    assert settings_from(env(tmp_path, HOSTED_LIVE="1")).live_at_start is True


def test_refused_without_hosted_1(tmp_path: Path) -> None:
    with pytest.raises(StartupRefused):
        settings_from({**env(tmp_path), "HOSTED": "0"})


def test_record_mode_is_refused(tmp_path: Path) -> None:
    with pytest.raises(StartupRefused, match="never records"):
        settings_from(env(tmp_path, LLM_MODE="record"))


@pytest.mark.parametrize("which", ["HOSTED_LEDGER_PATH", "HOSTED_STORE_DIR"])
def test_a_write_path_inside_a_checkout_is_refused(tmp_path: Path, which: str) -> None:
    checkout = tmp_path / "repo"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "data").mkdir()
    target = checkout / "data" / ("ledger.jsonl" if which == "HOSTED_LEDGER_PATH" else "")
    with pytest.raises(StartupRefused, match="inside a git checkout"):
        settings_from(env(tmp_path, **{which: str(target)}))


def test_a_worktree_dot_git_file_counts_as_a_checkout(tmp_path: Path) -> None:
    (tmp_path / "wt").mkdir()
    (tmp_path / "wt" / ".git").write_text("gitdir: /elsewhere\n")
    assert inside_checkout(tmp_path / "wt" / "store" / "x")


def test_this_repo_is_a_checkout() -> None:
    assert inside_checkout(Path(__file__))


@pytest.mark.parametrize("value", ["nan", "-1", "inf", "five"])
def test_a_bad_cap_is_refused(tmp_path: Path, value: str) -> None:
    with pytest.raises(StartupRefused):
        settings_from(env(tmp_path, HOSTED_DAILY_CAP_USD=value))
    with pytest.raises(StartupRefused):
        settings_from(env(tmp_path, HOSTED_TOTAL_CAP_USD=value))


def test_a_missing_ledger_is_not_a_refusal(tmp_path: Path) -> None:
    """Live is off with no ledger (the proxy checks), but the recordings still replay."""
    settings = settings_from(env(tmp_path, HOSTED_LIVE="1"))
    assert not settings.ledger_path.exists()
