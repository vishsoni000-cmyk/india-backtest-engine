"""Exercise the verifier as a subprocess against disposable Git repositories."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import verify


@pytest.mark.parametrize("args", [("ruff", "check", "."), ("pytest", "-q")])
def test_python_tool(args):
    assert verify.python_tool(*args) == [sys.executable, "-m", *args]


def test_missing_git(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["verify.py", "--phase", "auto"])
    with patch.object(subprocess, "run", side_effect=FileNotFoundError("missing")):
        assert verify.main() == 1
    assert capsys.readouterr().out.strip() == (
        "FAILED auto: could not run git branch --show-current (Git must be on PATH)"
    )


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("clean", "VERIFIED P-1 (1 tests passing)"),
        ("tracked_env", "forbidden tracked file .env"),
        ("failing_test", "pytest exited 1"),
        ("unticked", "README requires"),
        ("later", "later phase P1"),
        ("untracked", "untracked source file extra.py"),
        ("credential", "possible secret"),
    ],
)
def test_gate(case: str, expected: str, tmp_path: Path) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(Path(__file__).resolve().parents[1] / "scripts" / "verify.py", scripts)
    box = " " if case == "unticked" else "x"
    later = "x" if case == "later" else " "
    (tmp_path / "README.md").write_text(f"- [{box}] P-1\n- [{later}] P1\n")
    assertion = "False" if case == "failing_test" else "True"
    (tmp_path / "test_sample.py").write_text(
        f"def test_sample():\n    assert {assertion}\n"
    )
    if case == "tracked_env":
        (tmp_path / ".env").touch()
    if case == "credential":
        (tmp_path / "settings.txt").write_text("api_" + "key=" + "synthetic")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-f", "."], cwd=tmp_path, check=True)
    if case == "untracked":
        (tmp_path / "extra.py").touch()
    result = subprocess.run(
        [sys.executable, "scripts/verify.py", "--phase", "P-1"],
        cwd=tmp_path,
        env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == (0 if case == "clean" else 1), result.stdout
    assert expected in result.stdout.splitlines()[-1], result.stdout
