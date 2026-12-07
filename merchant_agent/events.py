"""PII redaction and the structured event log.

Events are JSON Lines so a run can be replayed or audited without parsing
prose. Customer PII is redacted *before* it reaches the log; only coarse
location data (city/region/country) is retained for operational context.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .jsonio import to_jsonable

REDACTED = "[REDACTED]"

# Keys whose values never belong in logs. Matching is case-insensitive.
PII_KEYS = {
    "full_name",
    "name",
    "address_line_1",
    "address_line_2",
    "phone",
    "email",
    "postal_code",
    "card_number",
    "cvv",
    "password",
    "secret",
    "token",
    "api_key",
}


def redact(value: Any) -> Any:
    """Return a copy of ``value`` with sensitive keys masked, recursively."""
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in PII_KEYS:
                redacted[str(key)] = REDACTED
            else:
                redacted[str(key)] = redact(item)
        return redacted
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value


class EventLog:
    """Append-only structured event log with optional JSONL persistence."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else None
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("", encoding="utf-8")
        self._records: list[dict[str, Any]] = []

    def emit(self, event: str, agent: str, **data: Any) -> dict[str, Any]:
        record = {
            "ts": datetime.now(UTC).isoformat(),
            "event": event,
            "agent": agent,
            "data": redact(to_jsonable(data)),
        }
        self._records.append(record)
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    @property
    def records(self) -> list[dict[str, Any]]:
        return list(self._records)

    def find(self, event: str) -> list[dict[str, Any]]:
        return [record for record in self._records if record["event"] == event]
