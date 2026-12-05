"""`python -m northwind_hosting`: the hosted proxy, in the hosted-proxy container (H-1).

Refuses to start on any `StartupRefused` (config.py). Listens on all interfaces of its container,
which compose publishes nowhere. Its container is on two networks only: `llm` (internal, shared
with the `app` container alone) and `proxy-out` (its egress, shared with no other service), so
only the app container can reach it (security review M1; pinned in `test_h1_infra.py`).
"""

from __future__ import annotations

import logging
import sys

import uvicorn

from northwind_hosting.config import StartupRefused, settings_from
from northwind_hosting.ledger import HostedLedger
from northwind_hosting.proxy import HostedProxy, create_app


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    # No request line from the HTTP client either (decision 0030 §1; security review L8).
    for name in ("httpx", "httpx2", "httpcore", "httpcore2"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        settings = settings_from()
    except StartupRefused as refusal:
        print(f"hosted proxy refused to start: {refusal}", file=sys.stderr)
        return 2
    ledger = HostedLedger(
        settings.ledger_path,
        daily_cap_usd=settings.daily_cap_usd,
        total_cap_usd=settings.total_cap_usd,
    )
    proxy = HostedProxy(settings, ledger)
    print(f"hosted proxy on :{settings.port}, live now: {proxy.live_now()}", flush=True)
    # access_log=False: no request line is ever written.
    uvicorn.run(create_app(proxy), host="0.0.0.0", port=settings.port, access_log=False)  # noqa: S104
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
