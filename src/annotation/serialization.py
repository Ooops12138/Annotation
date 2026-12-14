"""Public JSON-compatible serialization for artifacts and execution receipts."""
from __future__ import annotations
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any, Mapping

def model_dump(value: Any) -> Any:
    """Serialize Pydantic artifacts while accepting test-friendly mappings."""

    if isinstance(value, type):
        return value.__name__
    if is_dataclass(value):
        return {field.name: model_dump(getattr(value, field.name)) for field in fields(value)}
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {key: model_dump(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [model_dump(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value
