"""Cross-platform release gate."""

import argparse
import math
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PHASE = r"P(?:-1|\d+)"


class Failure(Exception):
    """A release check failed."""


def python_tool(*args: str) -> list[str]:
    return [sys.executable, "-m", *args]


def run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, check=False, cwd=ROOT, **kwargs)
    except FileNotFoundError as exc:
        reason = "Git must be on PATH" if command[0] == "git" else exc.strerror or str(exc)
        raise Failure(f"could not run {subprocess.list2cmdline(command)} ({reason})") from exc


def git(*args: str) -> bytes:
    """Read Git output without interpreting file names as shell syntax."""
    proc = run(["git", *args], capture_output=True)
    if proc.returncode:
        raise Failure(proc.stderr.decode(errors="replace").strip())
    return proc.stdout


def paths(*args: str) -> list[str]:
    return [
        s.decode("utf-8", "surrogateescape")
        for s in git("ls-files", "-z", *args).split(b"\0")
        if s
    ]


def sensitive(line: str) -> bool:
    pattern = r"""(?i)\b(?:kite_access_token|(?:kite_)?api_key|secret)\s*=\s*['"]?([^\s'";,#]+)"""
    for value in re.findall(pattern, line):
        if value.lower() not in {"<placeholder>", "placeholder", "changeme"}:
            return True
    for token in re.findall(r"[A-Za-z0-9+/=_-]{32,}", line):
        probabilities = [count / len(token) for count in Counter(token).values()]
        if -sum(p * math.log2(p) for p in probabilities) >= 4.5:
            return True
    return False


def forbidden() -> None:
    for path in paths():
        name = Path(path).name.lower()
        if (
            (path.startswith("data/") and name != ".gitkeep")
            or name.endswith(".parquet")
            or name == ".env"
            or (name.startswith(".env.") and name != ".env.example")
        ):
            raise Failure(f"forbidden tracked file {path}")
        for blob in {(ROOT / path).read_bytes(), git("show", f":{path}")}:
            if b"\0" in blob:
                continue
            for number, line in enumerate(
                blob.decode("utf-8", "replace").splitlines(), 1
            ):
                if sensitive(line):
                    raise Failure(f"possible secret in {path} line {number}")


def checklist(phase: str) -> None:
    rows = re.findall(
        rf"(?m)^\s*[-*] \[([ xX])\]\s+({PHASE})\b",
        (ROOT / "README.md").read_text(encoding="utf-8"),
    )
    if [box for box, label in rows if label == phase] != ["x"]:
        raise Failure(f"README requires one checked [x] box for {phase}")
    for box, label in rows:
        if box.lower() == "x" and int(label[1:]) > int(phase[1:]):
            raise Failure(f"later phase {label} is checked")


def verify(phase: str, check_readme: bool) -> int:
    if run(python_tool("ruff", "check", ".")).returncode:
        raise Failure("ruff check failed")
    tests = run(
        python_tool("pytest", "-q"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    output = tests.stdout.decode(errors="replace")
    print(output, flush=True)
    if tests.returncode:
        raise Failure(f"pytest exited {tests.returncode}")
    counts = re.findall(r"\b(\d+) passed\b", output)
    forbidden()
    if check_readme:
        checklist(phase)
    for path in paths("--others", "--exclude-standard"):
        if path.startswith(("src/", "tests/", "scripts/")) or path.endswith(
            (".py", ".pyi")
        ):
            raise Failure(f"untracked source file {path}")
    return int(counts[-1]) if counts else 0


def main() -> int:
    """Run the checks in release order."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", required=True)
    phase = parser.parse_args().phase
    try:
        check_readme = True
        if phase == "auto":
            branch = git("branch", "--show-current").decode().strip()
            match = re.fullmatch(rf"phase/({PHASE})-.+", branch)
            phase = match[1] if match else branch or "detached"
            check_readme = bool(match)
        elif not re.fullmatch(PHASE, phase):
            raise Failure("invalid phase identifier")
        count = verify(phase, check_readme)
    except (Failure, OSError) as exc:
        print(f"FAILED {phase}: {exc}")
        return 1
    print(f"VERIFIED {phase} ({count} tests passing)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
