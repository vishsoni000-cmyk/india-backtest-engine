"""Run-scoped structured logging."""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path


class JsonFormatter(logging.Formatter):
    """Encode each event as one JSON line."""

    def format(self, record: logging.LogRecord) -> str:
        event = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "run_id": record.run_id,
            "message": record.getMessage(),
        }
        if record.exc_info:
            event["exception"] = self.formatException(record.exc_info)
        return json.dumps(event, ensure_ascii=False)


@contextmanager
def run_logger(path: Path, run_id: str) -> Iterator[logging.LoggerAdapter]:
    """Append events to path and console for the lifetime of a run."""
    logger = logging.Logger("indiabt", level=logging.INFO)  # noqa: LOG001 -- isolate concurrent run handlers
    path.parent.mkdir(parents=True, exist_ok=True)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)s [%(run_id)s] %(message)s"))
    file = logging.FileHandler(path, encoding="utf-8")
    file.setFormatter(JsonFormatter())
    logger.addHandler(console)
    logger.addHandler(file)
    try:
        yield logging.LoggerAdapter(logger, {"run_id": run_id})
    finally:
        for handler in (console, file):
            logger.removeHandler(handler)
            handler.close()
