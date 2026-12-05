"""OPS-1 part 2 (decision 0029 §9): `make demo-purge` empties the demo staff console's store.

It prints the store's directory and what each file holds, then asks for the word `purge` typed at a
terminal. Without a terminal it refuses, so a script or the sandbox cannot run it unattended; like
decision 0006's `ask` rules, that is a courtesy, not a boundary. It removes only the store's own
files (`demo_store.FILES`), never the directory or anything else in it, and refuses a directory the
store itself would refuse. Stop `make dev` first: a running gateway keeps the audit chain's last
link in memory and would write after the purge as if nothing had happened.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from northwind_gateway.demo_store import FILES, refused_reason, store_dir

WORD = "purge"


def _lines(path: Path) -> int:
    with path.open("rb") as handle:
        return sum(1 for line in handle if line.strip())


def main(
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    is_tty: Callable[[], bool] | None = None,
) -> int:
    tty = is_tty if is_tty is not None else stdin.isatty
    root = store_dir()
    if root is None:
        print("demo-purge: no store directory (DEMO_STORE_DIR is unset under pytest)", file=stdout)
        return 2
    root = root.expanduser().absolute()
    reason = refused_reason(root)
    if reason is not None:
        print(f"demo-purge: refused, {root} is {reason}", file=stdout)
        return 2
    present = [root / name for name in FILES if (root / name).is_file()]
    print(f"demo-purge: {root}", file=stdout)
    if not present:
        print("demo-purge: the store is already empty", file=stdout)
        return 0
    for path in present:
        print(f"  {path.name}: {_lines(path)} lines", file=stdout)
    if not tty():
        print("demo-purge: refused, it needs a terminal to ask", file=stdout)
        return 2
    print("Stop `make dev` first. Type 'purge' to delete these files: ", end="", file=stdout)
    stdout.flush()
    answer = stdin.readline().strip()
    if answer != WORD:
        print("demo-purge: nothing deleted", file=stdout)
        return 1
    for path in present:
        path.unlink(missing_ok=True)
    print(f"demo-purge: deleted {len(present)} files", file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
