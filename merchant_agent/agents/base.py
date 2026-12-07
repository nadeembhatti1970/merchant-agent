"""Shared agent plumbing."""

from __future__ import annotations

from ..adapters.registry import AdapterRegistry
from ..config import Settings
from ..events import EventLog


class BaseAgent:
    name = "agent"

    def __init__(self, settings: Settings, registry: AdapterRegistry, events: EventLog) -> None:
        self.settings = settings
        self.registry = registry
        self.events = events

    def emit(self, event: str, **data: object) -> None:
        self.events.emit(event, self.name, **data)
