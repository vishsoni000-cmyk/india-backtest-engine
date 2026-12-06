"""File-backed observations of recurring exceptions."""

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import DataError

_PATH = re.compile(
    r"""(["'])(?:[A-Za-z]:[\\/]|[/\\]|\.\.?[/\\]).*?\1"""
    r"""|(?:[A-Za-z]:[\\/]|\\\\|/|\b[\w.-]+[/\\])[^\s,'";]+"""
)
MAX_SAMPLES = 5


def fingerprint(exc: BaseException) -> str:
    """Hash the exception identity and location-independent message."""
    message = re.sub(r"\d+(?:\.\d+)?", "#", _PATH.sub("<path>", str(exc)))
    kind = type(exc)
    key = json.dumps([kind.__module__, kind.__qualname__, message])
    return hashlib.sha256(key.encode()).hexdigest()


class ErrorMemory:
    """Serialize updates under a file lock and replace the store atomically."""

    def __init__(self, path: Path | str):
        self.path = Path(path)

    @contextmanager
    def _locked(self) -> Iterator[dict[str, Any]]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with Path(str(self.path) + ".lock").open("a+b") as lock:
            lock.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                records = (
                    json.loads(self.path.read_text(encoding="utf-8"))
                    if self.path.exists()
                    else {}
                )
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise DataError(f"Invalid error memory at {self.path}") from exc
            if not isinstance(records, dict):
                raise DataError(f"Expected a JSON object in {self.path}")
            yield records

    def _save(self, records: dict[str, Any]) -> None:
        encoded = json.dumps(records, indent=2, allow_nan=False)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as tmp:
            name = Path(tmp.name)
        try:
            name.write_text(encoded, encoding="utf-8")
            os.replace(name, self.path)
        finally:
            name.unlink(missing_ok=True)

    def record(self, exc: BaseException, context: Mapping[str, Any]) -> str:
        """Record a JSON-compatible context and return the fingerprint."""
        key = fingerprint(exc)
        with self._locked() as records:
            now = datetime.now(UTC).isoformat()
            entry = records.setdefault(
                key,
                {
                    "fingerprint": key,
                    "first_seen": now,
                    "count": 0,
                    "sample_contexts": [],
                    "note": None,
                    "test_ref": None,
                },
            )
            entry.update(last_seen=now, count=entry["count"] + 1)
            if len(entry["sample_contexts"]) < MAX_SAMPLES:
                entry["sample_contexts"].append(dict(context))
            self._save(records)
        return key

    def get(self, fingerprint: str) -> dict[str, Any]:
        """Read an observation by fingerprint."""
        with self._locked() as records:
            if fingerprint not in records:
                raise DataError(f"Unknown fingerprint {fingerprint}")
            return records[fingerprint]

    def mark_resolved(self, fingerprint: str, note: str, test_ref: str) -> None:
        """Attach a human-confirmed resolution and regression-test reference."""
        with self._locked() as records:
            if fingerprint not in records:
                raise DataError(f"Unknown fingerprint {fingerprint}")
            records[fingerprint].update(note=note, test_ref=test_ref)
            self._save(records)

    def top_recurring(self, n: int) -> list[dict[str, Any]]:
        """Return observations ordered by count, then fingerprint."""
        if n < 0:
            raise DataError("n must be non-negative")
        with self._locked() as records:
            return sorted(
                records.values(), key=lambda e: (-e["count"], e["fingerprint"])
            )[:n]
