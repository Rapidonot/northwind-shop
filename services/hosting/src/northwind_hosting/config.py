"""The hosted proxy's settings and its startup refusals (H-1, decision 0030).

Read from the environment once, at start. Nothing here reads or holds the API key: the proxy reads
`NORTHWIND_HOSTED_API_KEY` from its own environment when it calls upstream (compose's `env_file:`
gives it to the hosted-proxy container only).

Startup refuses, so the proxy never runs:
- without `HOSTED=1` (this proxy is for the hosted demo only);
- with `LLM_MODE=record` (no recording of visitors);
- with the ledger or the store directory inside a git checkout (the repo is public: nothing a
  visitor causes is ever written into one).

A missing ledger is not a refusal: the proxy starts with live off, and the recordings still replay.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from northwind_hosting.ledger import checked_cap

DEFAULT_DAILY_CAP_USD = 5.0  # the user's pick P1, 2026-12-04
DEFAULT_TOTAL_CAP_USD = 20.0  # the user's pick P2
DEFAULT_SUITES = ("assistant-smoke",)
DEFAULT_PORT = 8790
KEY_ENV = "NORTHWIND_HOSTED_API_KEY"
LIVE_OFF_FLAG = "HOSTED_LIVE_OFF"


class StartupRefused(Exception):  # noqa: N818 - a refusal, with a fixed message
    pass


@dataclass(frozen=True)
class HostedSettings:
    ledger_path: Path
    store_dir: Path
    cassette_root: Path
    suites: tuple[str, ...]
    daily_cap_usd: float
    total_cap_usd: float
    live_at_start: bool
    port: int


def inside_checkout(path: Path) -> bool:
    """True if `path` or any parent holds a `.git` (a checkout or a worktree)."""
    resolved = path.resolve()
    return any((parent / ".git").exists() for parent in (resolved, *resolved.parents))


def _cap(environ: Mapping[str, str], name: str, default: float) -> float:
    raw = environ.get(name)
    try:
        value = default if raw is None else float(raw)
    except ValueError as error:
        raise StartupRefused(f"{name} is not a number") from error
    try:
        return checked_cap(name, value)
    except ValueError as error:
        raise StartupRefused(str(error)) from error


def settings_from(environ: Mapping[str, str] | None = None) -> HostedSettings:
    env = dict(os.environ) if environ is None else dict(environ)
    if env.get("HOSTED") != "1":
        raise StartupRefused("the hosted proxy runs only with HOSTED=1")
    if env.get("LLM_MODE", "") == "record":
        raise StartupRefused("the hosted proxy never records: LLM_MODE=record is refused")
    for name in ("HOSTED_LEDGER_PATH", "HOSTED_STORE_DIR", "HOSTED_CASSETTES"):
        if not env.get(name):
            raise StartupRefused(f"{name} is required")
    ledger_path = Path(env["HOSTED_LEDGER_PATH"])
    store_dir = Path(env["HOSTED_STORE_DIR"])
    for label, path in (("the ledger", ledger_path), ("the store directory", store_dir)):
        if inside_checkout(path):
            raise StartupRefused(f"{label} is inside a git checkout: refused (no recording)")
    suites = tuple(s.strip() for s in env.get("HOSTED_SUITES", "").split(",") if s.strip())
    try:
        port = int(env.get("HOSTED_PROXY_PORT", str(DEFAULT_PORT)))
    except ValueError as error:
        raise StartupRefused("HOSTED_PROXY_PORT is not a number") from error
    return HostedSettings(
        ledger_path=ledger_path,
        store_dir=store_dir,
        cassette_root=Path(env["HOSTED_CASSETTES"]),
        suites=suites or DEFAULT_SUITES,
        daily_cap_usd=_cap(env, "HOSTED_DAILY_CAP_USD", DEFAULT_DAILY_CAP_USD),
        total_cap_usd=_cap(env, "HOSTED_TOTAL_CAP_USD", DEFAULT_TOTAL_CAP_USD),
        # Fail closed: live only with an explicit HOSTED_LIVE=1.
        live_at_start=env.get("HOSTED_LIVE") == "1",
        port=port,
    )
