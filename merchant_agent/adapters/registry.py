"""Adapter registry: the single place agents resolve market slugs."""

from __future__ import annotations

from ..config import Settings
from ..errors import LiveModeUnavailable, MerchantAgentError
from ..marketdata import MarketProfile
from .base import MarketplaceAdapter
from .live import build_live_adapters
from .simulation import SimulatedMarketplace, SimulationWorld


class AdapterRegistry:
    def __init__(self, settings: Settings, world: SimulationWorld | None = None) -> None:
        self.settings = settings
        self.mode = settings.mode
        self.world: SimulationWorld | None = None
        self._adapters: dict[str, MarketplaceAdapter] = {}

        if settings.mode == "live":
            self._adapters = build_live_adapters(settings)
            return

        self.world = world or SimulationWorld.load(seed=settings.simulation_seed)
        for slug in self.world.markets:
            self._adapters[slug] = SimulatedMarketplace(self.world, self.world.markets[slug])

    # -- access -------------------------------------------------------------
    def get(self, slug: str) -> MarketplaceAdapter:
        try:
            return self._adapters[slug]
        except KeyError as exc:
            raise MerchantAgentError(f"unknown marketplace adapter: {slug}") from exc

    def market(self, slug: str) -> MarketProfile:
        return self.get(slug).profile

    def all(self) -> list[MarketplaceAdapter]:
        return list(self._adapters.values())

    def source_markets(self) -> list[MarketplaceAdapter]:
        return [
            adapter
            for adapter in self._adapters.values()
            if adapter.supports_sourcing and adapter.offers()
        ]

    def destination_markets(self) -> list[MarketplaceAdapter]:
        return [
            adapter
            for adapter in self._adapters.values()
            if adapter.supports_selling and adapter.benchmarks()
        ]

    def require_world(self) -> SimulationWorld:
        if self.world is None:
            raise LiveModeUnavailable("simulation world is unavailable in live mode")
        return self.world
