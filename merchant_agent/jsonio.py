"""JSON serialization that stays machine-readable.

Pydantic's ``mode="json"`` serializes Decimal as a string. The output schemas
in ``SKILL.md`` use JSON numbers, so artifacts are written with Decimals
converted to floats at four decimal places (enough for fee rates and ROI)
while all internal math remains exact Decimal arithmetic.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel

_SERIALIZATION_QUANT = Decimal("0.0001")


def to_jsonable(value: Any) -> Any:
    """Recursively convert models/Decimals/dates into JSON-native values."""
    if isinstance(value, BaseModel):
        return to_jsonable(value.model_dump(mode="python"))
    if isinstance(value, Decimal):
        return float(value.quantize(_SERIALIZATION_QUANT, rounding=ROUND_HALF_UP))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(item) for item in value]
    return value


def dumps(value: Any, *, indent: int = 2) -> str:
    return json.dumps(to_jsonable(value), indent=indent, ensure_ascii=False)


def write_json(path: Path | str, value: Any) -> Path:
    """Atomically write a JSON document and return its path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(dumps(value) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target


def read_json(path: Path | str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))
