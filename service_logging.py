"""Machine-readable process logs; never serialize request bodies or provider credentials."""

from datetime import datetime, timezone
import json
import logging
import os


class JsonFormatter(logging.Formatter):
    def format(self, record):
        event = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="seconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            event["exception_type"] = record.exc_info[0].__name__
        return json.dumps(event, ensure_ascii=True)


def configure():
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    level = os.environ.get("SKYWAVE_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        handlers=[handler],
        level=level if level in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO",
        force=True,
    )
