"""`python -m northwind_hosting.stack`: the hosted app container's processes (H-1, decision 0030).

The four MCP servers listen on 127.0.0.1 only, behind the SDK's DNS-rebinding protection for that
host, so they cannot be reached from another container. The hosted `app` container therefore runs
them and the gateway side by side, sharing one loopback, as `make dev` does on a laptop:

- mcp-rag, mcp-catalog, mcp-orders, mcp-policy (fixed ports, given to every child);
- the gateway, through `northwind_gateway.serve` (one uvicorn worker, so the limits in memory hold).

At start it refuses (exit 2) without `HOSTED=1`, and whenever the hosted API key is in its
environment: the key belongs to the hosted-proxy container alone, never to the container that runs
the model's tools. Like `make dev`, it makes a fresh MCP token key for each start and gives it to
the children only.

If any child exits, the rest are stopped and the stack exits 1, so Docker's `restart:
unless-stopped` starts the whole container again. A restart is also the daily reset: carts,
conversations, demo orders, Pay (demo) stock and the limits are all in these processes' memory.
"""

from __future__ import annotations

import os
import re
import secrets
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from types import FrameType
from typing import Protocol

from northwind_hosting.config import KEY_ENV

TOKEN_KEY_ENV = "NORTHWIND_MCP_TOKEN_KEY"  # noqa: S105 - a variable name, not a secret

# Fixed loopback ports inside the container (the dev ports are derived from the checkout's path).
PORTS: Mapping[str, str] = {
    "MCP_RAG_PORT": "8701",
    "MCP_CATALOG_PORT": "8702",
    "MCP_ORDERS_PORT": "8703",
    "MCP_POLICY_PORT": "8704",
}

CHILDREN: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mcp-rag", ("-m", "northwind_mcp_rag.app")),
    ("mcp-catalog", ("-m", "northwind_mcp_catalog.app")),
    ("mcp-orders", ("-m", "northwind_mcp_orders.app")),
    ("mcp-policy", ("-m", "northwind_mcp_policy.app")),
    ("gateway", ("-m", "northwind_gateway.serve")),
)

STOP_GRACE_SECONDS = 10.0
GATEWAY_ONLY = ("TURNSTILE_SECRET_KEY",)
# No ANTHROPIC_ variable belongs in this container: `northwind_common.llm` gives the CLI its proxy
# URL and the placeholder credential per turn. Any exception would be listed here (none).
ALLOWED_ANTHROPIC: frozenset[str] = frozenset()
KEY_SHAPE = re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}")


class StackRefused(Exception):  # noqa: N818 - a refusal, with a fixed message
    pass


class Child(Protocol):
    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...
    def wait(self, timeout: float | None = None) -> int: ...


def child_env(environ: Mapping[str, str], token_key: str) -> dict[str, str]:
    """The children's environment, or a refusal."""
    if environ.get("HOSTED") != "1":
        raise StackRefused("the hosted stack runs only with HOSTED=1")
    if KEY_ENV in environ:
        raise StackRefused(f"{KEY_ENV} must not be in the app container (the hosted proxy's only)")
    # Security review L7: no Anthropic credential by any name or value either.
    if any(name.startswith("ANTHROPIC_") and name not in ALLOWED_ANTHROPIC for name in environ):
        raise StackRefused("no ANTHROPIC_ variable may be in the app container")
    if any(KEY_SHAPE.search(value) for value in environ.values()):
        raise StackRefused("a value shaped like an Anthropic key is in the app container")
    env = dict(environ)
    env.update(PORTS)
    env[TOKEN_KEY_ENV] = token_key
    return env


def env_for(name: str, env: Mapping[str, str]) -> dict[str, str]:
    """One child's environment: the Turnstile secret for the gateway only (L7)."""
    out = dict(env)
    if name != "gateway":
        for secret in GATEWAY_ONLY:
            out.pop(secret, None)
    return out


def commands(python: str = sys.executable) -> list[tuple[str, list[str]]]:
    return [(name, [python, *args]) for name, args in CHILDREN]


def _stop(children: Sequence[Child]) -> None:
    for child in children:
        if child.poll() is None:
            child.terminate()
    deadline = time.monotonic() + STOP_GRACE_SECONDS
    for child in children:
        try:
            child.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def main(
    environ: Mapping[str, str] | None = None,
    spawn: Callable[[list[str], dict[str, str]], Child] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    try:
        env = child_env(dict(os.environ) if environ is None else environ, secrets.token_urlsafe(48))
    except StackRefused as refusal:
        print(f"hosted stack refused to start: {refusal}", file=sys.stderr)
        return 2
    if spawn is None:

        def spawn(argv: list[str], child_environ: dict[str, str]) -> Child:
            return subprocess.Popen(argv, env=child_environ)  # noqa: S603 - fixed argv

    stopping = False

    def on_signal(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True

    previous = {sig: signal.signal(sig, on_signal) for sig in (signal.SIGTERM, signal.SIGINT)}
    children: list[Child] = []
    try:
        for name, argv in commands():
            children.append(spawn(argv, env_for(name, env)))
            print(f"hosted stack: started {name}", flush=True)
        while not stopping:
            for (name, _argv), child in zip(commands(), children, strict=True):
                code = child.poll()
                if code is not None:
                    print(
                        f"hosted stack: {name} exited ({code}); stopping",
                        file=sys.stderr,
                        flush=True,
                    )
                    return 1
            sleep(1.0)
        return 0
    finally:
        _stop(children)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
