"""OPS-1 part 2 (decision 0029 §9): `make demo-purge` empties the store after a typed `purge`.

It refuses without a terminal, removes only the store's own files, and refuses a directory the
store would refuse. DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest

from northwind_gateway import demo_purge, demo_store

pytestmark = pytest.mark.req("OPS-1")


@pytest.fixture
def full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "store"
    root.mkdir()
    for name in demo_store.FILES:
        (root / name).write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")
    (root / "keep.txt").write_text("not the store's", encoding="utf-8")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    return root


def _run(answer: str, tty: bool) -> tuple[int, str]:
    out = io.StringIO()
    code = demo_purge.main(stdin=io.StringIO(answer), stdout=out, is_tty=lambda: tty)
    return code, out.getvalue()


def test_typed_purge_deletes_only_the_stores_files(full: Path) -> None:
    code, out = _run("purge\n", tty=True)
    assert code == 0
    assert all(not (full / name).exists() for name in demo_store.FILES)
    assert (full / "keep.txt").exists() and full.is_dir()
    for name in demo_store.FILES:
        assert f"{name}: 2 lines" in out


@pytest.mark.parametrize("answer", ["", "y", "yes", "PURGE", "purge please"])
def test_any_other_answer_deletes_nothing(full: Path, answer: str) -> None:
    code, _ = _run(answer + "\n", tty=True)
    assert code == 1
    assert all((full / name).exists() for name in demo_store.FILES)


def test_without_a_terminal_it_refuses_before_asking(full: Path) -> None:
    code, out = _run("purge\n", tty=False)
    assert code == 2 and "needs a terminal" in out
    assert all((full / name).exists() for name in demo_store.FILES)


def test_piped_input_through_the_real_entry_point_is_refused(full: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "northwind_gateway.demo_purge"],
        input="purge\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 2
    assert all((full / name).exists() for name in demo_store.FILES)


def test_a_refused_directory_is_never_touched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / demo_store.TRACES).write_text("x\n", encoding="utf-8")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(checkout))
    code, out = _run("purge\n", tty=True)
    assert code == 2 and "inside a git checkout" in out
    assert (checkout / demo_store.TRACES).exists()


def test_an_empty_store_has_nothing_to_purge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(tmp_path / "nothing"))
    assert _run("", tty=False) == (
        0,
        f"demo-purge: {tmp_path / 'nothing'}\ndemo-purge: the store is already empty\n",
    )


def test_under_pytest_with_no_directory_it_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(demo_store.DEMO_STORE_ENV, raising=False)
    code, _ = _run("purge\n", tty=True)
    assert code == 2
