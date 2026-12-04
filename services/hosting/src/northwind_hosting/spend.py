"""`python -m northwind_hosting.spend`: the hosted ledger against its caps, read only (H-1).

Run inside the hosted-proxy container (`docker compose … exec hosted-proxy python -m
northwind_hosting.spend`). Prints today's spend (UTC), the total, both caps, and whether the
off-switch flag is set. Open reservations count at their worst case, as the proxy counts them. It
never writes the ledger and never reads the key. Exit 0, or 2 if the ledger can't be read (then
the proxy has live off).
"""

from __future__ import annotations

import sys
from collections.abc import Mapping

from northwind_hosting.config import LIVE_OFF_FLAG, StartupRefused, settings_from
from northwind_hosting.ledger import HostedLedger, LedgerUnavailable


def report(environ: Mapping[str, str] | None = None) -> tuple[int, str]:
    try:
        settings = settings_from(environ)
    except StartupRefused as refusal:
        return 2, f"settings refused: {refusal}"
    ledger = HostedLedger(
        settings.ledger_path,
        daily_cap_usd=settings.daily_cap_usd,
        total_cap_usd=settings.total_cap_usd,
    )
    try:
        spend = ledger.check()
    except LedgerUnavailable:
        return 2, f"ledger unreadable at {settings.ledger_path}: live is off"
    flag = (settings.store_dir / LIVE_OFF_FLAG).exists()
    return 0, (
        f"today (UTC): ${spend.today_usd:.4f} of ${settings.daily_cap_usd:.2f}\n"
        f"total:       ${spend.total_usd:.4f} of ${settings.total_cap_usd:.2f}\n"
        f"off-switch:  {'set' if flag else 'not set'}"
    )


def main() -> int:
    code, text = report()
    print(text, file=sys.stdout if code == 0 else sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
