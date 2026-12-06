"""Synthetic coverage for the phase foundation."""

import importlib
import json
import pkgutil
from pathlib import Path

import pytest

import indiabt
from indiabt import errors
from indiabt.error_memory import ErrorMemory, fingerprint
from indiabt.logging import run_logger


def test_imports() -> None:
    for module in pkgutil.walk_packages(indiabt.__path__, "indiabt."):
        importlib.import_module(module.name)


@pytest.mark.parametrize(
    ("child", "parent"),
    [
        ("DataError", "IndiaBTError"),
        ("QuarantinedDataError", "DataError"),
        ("ConfigError", "IndiaBTError"),
        ("LookaheadError", "IndiaBTError"),
        ("ValidationError", "IndiaBTError"),
        ("ExecutionError", "IndiaBTError"),
        ("MarginError", "ExecutionError"),
        ("SchemaError", "DataError"),
    ],
)
def test_errors(child: str, parent: str) -> None:
    assert issubclass(getattr(errors, child), getattr(errors, parent))


def test_fingerprint() -> None:
    first = ValueError("bad row 34 at '/tmp/a b/x.csv'")
    second = ValueError(r"bad row 9 at 'C:\Archive b\prices.csv'")
    assert fingerprint(first) == fingerprint(second)
    assert fingerprint(first) != fingerprint(TypeError(str(first)))


def test_memory(tmp_path: Path) -> None:
    path = tmp_path / "errors.json"
    memory = ErrorMemory(path)
    assert memory.top_recurring(2) == []
    for index in range(7):
        key = memory.record(ValueError(f"row {index}"), {"index": index})
    memory.mark_resolved(key, "corrected header", "test_header")
    memory.record(TypeError("bad type"), {})
    reopened = ErrorMemory(path)
    entry = reopened.get(key)
    assert entry["first_seen"] <= entry["last_seen"]
    assert entry["count"] == 7
    assert entry["sample_contexts"] == [{"index": i} for i in range(5)]
    assert (entry["note"], entry["test_ref"]) == ("corrected header", "test_header")
    assert reopened.top_recurring(1) == [entry]


def test_invalid_store(tmp_path: Path) -> None:
    path = tmp_path / "memory"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(errors.DataError):
        ErrorMemory(path).record(TypeError(), {})
    assert path.read_text() == "{"


def test_run_logging(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "run.jsonl"
    with run_logger(path, "sample-run") as log:
        log.info("two\nlines")
    event = json.loads(path.read_text(encoding="utf-8"))
    assert event["run_id"] == "sample-run"
    assert event["message"] == "two\nlines"
    assert "[sample-run]" in capsys.readouterr().err
