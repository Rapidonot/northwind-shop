"""`python -m northwind_gateway.serve`: the gateway as one process (H-1, decision 0030).

The hosted demo's limits, its Turnstile record and its stores are in this process's memory, so the
gateway must run as exactly one process: one uvicorn worker. This entrypoint always starts uvicorn
with `workers=1`, and refuses to start with `HOSTED=1` and `WEB_CONCURRENCY` above 1 (the variable
uvicorn and other servers read for a worker count), so no setting can split the counters. The hosted
compose file starts the gateway through this module only (pinned by a test).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from typing import Any

WORKERS = 1
DEFAULT_PORT = 8000


def refusal(environ: Mapping[str, str]) -> str | None:
    """Why the gateway must not start, or None."""
    if environ.get("HOSTED") != "1":
        return None
    raw = environ.get("WEB_CONCURRENCY", "1").strip() or "1"
    try:
        workers = int(raw)
    except ValueError:
        return "WEB_CONCURRENCY is not a number"
    if workers != 1:
        return "the hosted gateway runs as one process: WEB_CONCURRENCY must be 1"
    return None


def main(
    environ: Mapping[str, str] | None = None,
    run: Callable[..., Any] | None = None,
) -> int:
    env = dict(os.environ) if environ is None else dict(environ)
    why = refusal(env)
    if why is not None:
        print(f"gateway refused to start: {why}", file=sys.stderr)
        return 2
    if run is None:
        import uvicorn

        run = uvicorn.run
    port = int(env.get("GATEWAY_PORT", str(DEFAULT_PORT)))
    host = env.get("GATEWAY_HOST", "127.0.0.1")
    run("northwind_gateway.app:app", host=host, port=port, workers=WORKERS, proxy_headers=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
