"""Structured logging: one JSON object per line in the log file, readable text on the console."""

import json
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path


class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        # Extra structured fields: logger.info("msg", extra={"data": {...}})
        if hasattr(record, "data"):
            entry["data"] = record.data
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def setup_logging(log_config):
    """Configure the root 'blackbox' logger. Safe to call more than once."""
    logger = logging.getLogger("blackbox")
    logger.setLevel(log_config["level"])
    logger.handlers.clear()
    logger.propagate = False

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    logger.addHandler(console)

    log_path = Path(log_config["file"])
    log_path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=log_config.get("max_bytes", 1_048_576),
        backupCount=log_config.get("backup_count", 3),
        encoding="utf-8",
    )
    file_handler.setFormatter(JsonFormatter())
    logger.addHandler(file_handler)
    return logger
