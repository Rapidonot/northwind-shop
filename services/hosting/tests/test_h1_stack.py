"""H-1: the hosted app container's supervisor (`northwind_hosting.stack`).

It runs the four MCP servers and the gateway side by side (one loopback), refuses to start with the
hosted API key in its environment, makes a fresh MCP token key per start, and stops everything when
any child exits, so Docker restarts the whole container.
"""

from __future__ import annotations

import subprocess

import pytest

from northwind_hosting import stack
from northwind_hosting.config import KEY_ENV

pytestmark = pytest.mark.req("H-1")


class FakeChild:
    def __init__(self, exit_after: int | None = None) -> None:
        self.exit_after = exit_after
        self.polls = 0
        self.code: int | None = None
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        self.polls += 1
        if self.code is None and self.exit_after is not None and self.polls > self.exit_after:
            self.code = 3
        return self.code

    def terminate(self) -> None:
        self.terminated = True
        self.code = -15

    def kill(self) -> None:
        self.killed = True
        self.code = -9

    def wait(self, timeout: float | None = None) -> int:
        assert self.code is not None
        return self.code


def run(
    environ: dict[str, str], children: list[FakeChild]
) -> tuple[int, list[tuple[list[str], dict[str, str]]]]:
    spawned: list[tuple[list[str], dict[str, str]]] = []
    pending = iter(children)

    def spawn(argv: list[str], env: dict[str, str]) -> FakeChild:
        spawned.append((argv, env))
        return next(pending)

    ticks = 0

    def sleep(_seconds: float) -> None:
        # A missed child exit must fail the test, never loop forever.
        nonlocal ticks
        ticks += 1
        if ticks > 50:
            raise AssertionError("the stack did not notice a child's exit")

    code = stack.main(environ, spawn=spawn, sleep=sleep)
    return code, spawned


def five(exit_index: int = 4) -> list[FakeChild]:
    return [FakeChild(exit_after=2 if i == exit_index else None) for i in range(5)]


def test_refuses_without_hosted() -> None:
    code, spawned = run({}, five())
    assert code == 2
    assert spawned == []


def test_refuses_with_the_hosted_key_in_its_environment() -> None:
    code, spawned = run({"HOSTED": "1", KEY_ENV: "sk-placeholder"}, five())
    assert code == 2
    assert spawned == []


def test_refuses_with_an_empty_hosted_key_too() -> None:
    # Present at all is refused: the variable must not be passed to this container.
    code, spawned = run({"HOSTED": "1", KEY_ENV: ""}, five())
    assert code == 2
    assert spawned == []


def test_starts_the_four_mcp_servers_and_the_gateway_through_serve() -> None:
    code, spawned = run({"HOSTED": "1"}, five())
    assert code == 1
    modules = [argv[2] for argv, _env in spawned]
    assert modules == [
        "northwind_mcp_rag.app",
        "northwind_mcp_catalog.app",
        "northwind_mcp_orders.app",
        "northwind_mcp_policy.app",
        "northwind_gateway.serve",
    ]
    assert all(argv[1] == "-m" for argv, _env in spawned)


def test_every_child_gets_one_fresh_token_key_and_the_fixed_ports() -> None:
    _code, spawned = run({"HOSTED": "1"}, five())
    keys = {env[stack.TOKEN_KEY_ENV] for _argv, env in spawned}
    assert len(keys) == 1
    (key,) = keys
    assert len(key) >= 64
    for _argv, env in spawned:
        for name, port in stack.PORTS.items():
            assert env[name] == port
        assert env["HOSTED"] == "1"
    _code, again = run({"HOSTED": "1"}, five())
    assert again[0][1][stack.TOKEN_KEY_ENV] != key


def test_a_given_token_key_is_replaced() -> None:
    _code, spawned = run({"HOSTED": "1", stack.TOKEN_KEY_ENV: "fixed"}, five())
    assert all(env[stack.TOKEN_KEY_ENV] != "fixed" for _argv, env in spawned)


def test_the_ports_are_distinct() -> None:
    assert len(set(stack.PORTS.values())) == len(stack.PORTS)


@pytest.mark.parametrize("which", range(5))
def test_any_child_exiting_stops_the_rest_and_exits_1(which: int) -> None:
    children = five(exit_index=which)
    code, _spawned = run({"HOSTED": "1"}, children)
    assert code == 1
    for i, child in enumerate(children):
        if i != which:
            assert child.terminated


def test_a_child_that_will_not_stop_is_killed(monkeypatch: pytest.MonkeyPatch) -> None:
    class Stubborn(FakeChild):
        def terminate(self) -> None:
            self.terminated = True  # ignores it

        def wait(self, timeout: float | None = None) -> int:
            if self.code is None:
                raise subprocess.TimeoutExpired("x", timeout or 0)
            return self.code

    monkeypatch.setattr(stack, "STOP_GRACE_SECONDS", 0.0)
    children: list[FakeChild] = [Stubborn(), *five()[1:]]
    code, _spawned = run({"HOSTED": "1"}, children)
    assert code == 1
    assert children[0].killed


# -- security review L7: no Anthropic credential by any name or value; secrets per child ----------


@pytest.mark.parametrize(
    "extra",
    [
        {"ANTHROPIC_API_KEY": "placeholder"},
        {"ANTHROPIC_AUTH_TOKEN": "placeholder"},
        {"SOME_OTHER_NAME": "sk-ant-api03-" + "Zq7" * 10},
    ],
)
def test_refuses_any_anthropic_credential(extra: dict[str, str]) -> None:
    code, spawned = run({"HOSTED": "1", **extra}, five())
    assert code == 2
    assert spawned == []


def test_the_turnstile_secret_reaches_the_gateway_only() -> None:
    _code, spawned = run({"HOSTED": "1", "TURNSTILE_SECRET_KEY": "placeholder-secret"}, five())
    for argv, env in spawned:
        if argv[2] == "northwind_gateway.serve":
            assert env["TURNSTILE_SECRET_KEY"] == "placeholder-secret"  # noqa: S105 - a placeholder
        else:
            assert "TURNSTILE_SECRET_KEY" not in env, argv[2]
