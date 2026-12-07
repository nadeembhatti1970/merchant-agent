"""HTTP API and 24/7 scheduler for the merchant-agent pipeline.

The same process exposes the four agents over HTTP and, when enabled, runs the
full pipeline on a fixed interval. All pipeline operations are serialized
through one asyncio lock because the durable state (listings, idempotency log)
has a single writer.

Run it with::

    merchant-agent-api
    # or
    uvicorn merchant_agent.api:app --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .config import Settings
from .dashboard import DashboardService, sse_event
from .errors import LiveModeUnavailable, MerchantAgentError
from .jsonio import read_json
from .orchestrator import MerchantPipeline
from .poller import OrderPoller
from .schemas import (
    ArbitrageDossier,
    DiscoveryReport,
    FulfillmentReceipt,
    Listing,
    OrderPayload,
    RunReport,
    ShippingAddress,
)

logger = logging.getLogger("merchant_agent.api")
WEB_DIR = Path(__file__).resolve().parent / "web"

AGENT_CATALOG = [
    {
        "name": "market-scout",
        "description": "Discover and rank marketplaces and source->destination pairs.",
        "endpoint": "/api/v1/agents/market-scout/discover",
    },
    {
        "name": "merchandiser",
        "description": "Build a validated product arbitrage dossier for a market pair.",
        "endpoint": "/api/v1/agents/merchandiser/dossier",
    },
    {
        "name": "vendor",
        "description": "Publish listings, capture orders, sync price/stock, upload tracking.",
        "endpoint": "/api/v1/agents/vendor/publish",
    },
    {
        "name": "buyer",
        "description": "Verify and purchase source orders, then reconcile tracking.",
        "endpoint": "/api/v1/agents/buyer/fulfill",
    },
]


# ---------------------------------------------------------------------------
# request/response models
# ---------------------------------------------------------------------------


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DiscoveryRequest(_Request):
    regions: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)


class DossierRequest(_Request):
    source_slug: str
    destination_slug: str
    regions: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)


class PublishRequest(DossierRequest):
    pass


class PublishResponse(_Request):
    listings: list[Listing]
    blocked: list[dict[str, str]]


class OrderRequest(_Request):
    internal_sku: str
    destination_order_id: str
    customer: ShippingAddress
    quantity: int = Field(default=1, ge=1)
    payment_status: Literal["PAID", "PENDING", "FAILED"] = "PAID"


class RunRequest(_Request):
    order_count: int = Field(default=3, ge=0)
    scenario: Literal["happy", "price_spike", "stockout"] = "happy"
    regions: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# runtime
# ---------------------------------------------------------------------------


@dataclass
class Runtime:
    settings: Settings
    pipeline: MerchantPipeline
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    scheduler_task: asyncio.Task | None = None
    poller: OrderPoller | None = None
    poller_task: asyncio.Task | None = None
    poller_note: str | None = None
    last_run: RunReport | None = None
    last_error: str | None = None
    scheduler_note: str | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    next_run_at: datetime | None = None

    async def call(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run a blocking agent operation under the single-writer lock."""
        async with self.lock:
            return await asyncio.to_thread(fn, *args, **kwargs)

    async def run_pipeline(
        self,
        *,
        order_count: int,
        scenario: str,
        regions: list[str] | None,
        categories: list[str] | None,
    ) -> RunReport:
        report = await self.call(
            self.pipeline.run,
            regions=regions or None,
            categories=categories or None,
            order_count=order_count,
            scenario=scenario,
        )
        self.last_run = report
        self.last_error = None
        return report

    # -- scheduler ----------------------------------------------------------
    @property
    def scheduler_running(self) -> bool:
        return self.scheduler_task is not None and not self.scheduler_task.done()

    def start_scheduler(self) -> None:
        if self.settings.mode == "live":
            self.scheduler_note = (
                "live mode: simulated pipeline scheduler is disabled; real orders "
                "are ingested by the marketplace poller/webhooks"
            )
            if self.settings.poller_enabled:
                self.poller = OrderPoller(
                    self.pipeline,
                    self.settings,
                    self.pipeline.events,
                    self.lock,
                )
                self.poller_task = asyncio.create_task(self.poller.loop())
                self.poller_note = "live order poller running"
            else:
                self.poller_note = "live order poller disabled"
            return
        if not self.settings.scheduler_enabled or self.scheduler_task is not None:
            return
        self.scheduler_task = asyncio.create_task(self._scheduler_loop())

    async def stop_scheduler(self) -> None:
        tasks = [
            task
            for task in (self.scheduler_task, self.poller_task)
            if task is not None
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.scheduler_task = None
        self.poller_task = None

    async def _scheduler_loop(self) -> None:
        settings = self.settings
        delay = settings.scheduler_initial_delay_seconds
        if delay:
            self.next_run_at = datetime.now(UTC) + timedelta(seconds=delay)
            await asyncio.sleep(delay)
        while True:
            started = datetime.now(UTC)
            try:
                await self.run_pipeline(
                    order_count=settings.scheduler_order_count,
                    scenario=settings.scheduler_scenario,
                    regions=settings.scheduler_regions,
                    categories=settings.scheduler_categories,
                )
                logger.info("scheduled pipeline run completed in %.1fs",
                            (datetime.now(UTC) - started).total_seconds())
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # keep the autonomous loop alive
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("scheduled pipeline run failed")
            self.next_run_at = datetime.now(UTC) + timedelta(
                seconds=settings.scheduler_interval_seconds
            )
            await asyncio.sleep(settings.scheduler_interval_seconds)

    # -- reporting ----------------------------------------------------------
    async def latest_run(self) -> RunReport | None:
        if self.last_run is not None:
            return self.last_run
        report = await asyncio.to_thread(latest_run_report, self.settings)
        self.last_run = report
        return report

    async def status(self) -> dict[str, Any]:
        listings = await asyncio.to_thread(self.pipeline.state.listings)
        latest = await self.latest_run()
        return {
            "service": "merchant-agent",
            "version": __version__,
            "mode": self.settings.mode,
            "started_at": self.started_at.isoformat(),
            "agents": AGENT_CATALOG,
            "live_adapters": self.settings.live_adapters,
            "scheduler": {
                "enabled": self.settings.scheduler_enabled,
                "running": self.scheduler_running,
                "interval_seconds": self.settings.scheduler_interval_seconds,
                "next_run_at": self.next_run_at.isoformat() if self.next_run_at else None,
                "last_error": self.last_error,
                "note": self.scheduler_note,
            },
            "poller": {
                "enabled": self.settings.poller_enabled
                and self.settings.mode == "live",
                "running": (
                    self.poller_task is not None and not self.poller_task.done()
                ),
                "interval_seconds": self.settings.poller_interval_seconds,
                "next_run_at": None,
                "last_error": self.poller.last_error if self.poller else None,
                "last_result": self.poller.last_summary if self.poller else None,
                "note": self.poller_note,
            },
            "purchase_controls": {
                "enabled": self.settings.purchases_enabled,
                "currency": self.settings.currency,
                "initial_investment_daily_limit": str(
                    self.settings.initial_investment_daily_limit
                ),
                "initial_investment_monthly_limit": str(
                    self.settings.initial_investment_monthly_limit
                ),
                "revenue_daily_spend_percentage": str(
                    self.settings.revenue_daily_spend_percentage
                ),
                "revenue_monthly_spend_percentage": str(
                    self.settings.revenue_monthly_spend_percentage
                ),
                "max_open_exposure": str(self.settings.max_open_exposure),
                "max_daily_purchases": self.settings.max_daily_purchases,
                "exposure_window_days": self.settings.exposure_window_days,
            },
            "listings": len(listings),
            "marketplaces": [
                {
                    "slug": adapter.profile.slug,
                    "platform": adapter.profile.platform_name,
                    "role": adapter.profile.role,
                    "data_source": adapter.profile.data_source,
                }
                for adapter in self.pipeline.registry.all()
            ],
            "last_run": (
                {
                    "run_id": latest.run_id,
                    "finished_at": latest.finished_at.isoformat(),
                    "scenario": latest.scenario,
                    "metrics": latest.metrics.model_dump(mode="json"),
                }
                if latest
                else None
            ),
        }


def latest_run_report(settings: Settings) -> RunReport | None:
    if not settings.output_dir.exists():
        return None
    candidates = sorted(
        settings.output_dir.glob("*/run.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        return None
    try:
        return RunReport.model_validate(read_json(candidates[0]))
    except Exception:
        return None


def _select_pair(
    report: DiscoveryReport,
    source_slug: str,
    destination_slug: str,
):
    for pair in report.market_pairs:
        if pair.source_slug == source_slug and pair.destination_slug == destination_slug:
            return pair
    available = ", ".join(
        f"{pair.source_slug}>{pair.destination_slug}" for pair in report.market_pairs
    )
    raise MerchantAgentError(
        f"market pair {source_slug}>{destination_slug} is not viable; "
        f"available pairs: {available or 'none'}"
    )


# ---------------------------------------------------------------------------
# app factory
# ---------------------------------------------------------------------------


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runtime = Runtime(settings=settings, pipeline=MerchantPipeline(settings))
        app.state.runtime = runtime
        runtime.start_scheduler()
        logger.info(
            "merchant-agent API started (mode=%s, scheduler=%s)",
            settings.mode,
            settings.scheduler_enabled,
        )
        try:
            yield
        finally:
            await runtime.stop_scheduler()

    app = FastAPI(
        title="merchant-agent",
        version=__version__,
        description=(
            "Autonomous cross-market arbitrage agents. Simulation data only; "
            "no live marketplace adapters are configured."
        ),
        lifespan=lifespan,
    )

    if settings.api_cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.api_cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @app.middleware("http")
    async def bearer_auth(request: Request, call_next):
        token = settings.api_token
        if token is not None and request.url.path.startswith("/api/v1"):
            scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not secrets.compare_digest(
                supplied, token.get_secret_value()
            ):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "missing or invalid bearer token"},
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return await call_next(request)

    @app.exception_handler(MerchantAgentError)
    async def merchant_error(_: Request, exc: MerchantAgentError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    def runtime(request: Request) -> Runtime:
        return request.app.state.runtime

    # -- probes / metadata --------------------------------------------------
    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", tags=["health"])
    async def readyz(
        state: Runtime = Depends(runtime),
    ) -> dict[str, str]:
        def probe() -> None:
            settings.ensure_directories()
            marker = settings.state_dir / ".ready"
            marker.write_text("ok", encoding="utf-8")
            marker.unlink()
            if not state.pipeline.registry.all():
                raise LiveModeUnavailable("no marketplace adapters are configured")

        try:
            await asyncio.to_thread(probe)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"not ready: {exc}") from exc
        return {"status": "ready"}

    @app.get("/", tags=["metadata"])
    async def root() -> dict[str, Any]:
        return {
            "service": "merchant-agent",
            "version": __version__,
            "docs": "/docs",
            "health": "/healthz",
            "readiness": "/readyz",
            "status": "/api/v1/status",
            "dashboard": "/api/v1/dashboard",
            "dashboard_ui": "/dashboard",
            "dashboard_stream": "/api/v1/dashboard/stream",
            "agents": AGENT_CATALOG,
            "notice": "Simulation mode: no real marketplace orders are placed.",
        }

    @app.get("/dashboard", include_in_schema=False)
    async def dashboard_page() -> FileResponse:
        return FileResponse(WEB_DIR / "dashboard.html")

    @app.get("/dashboard/runs/{run_id}", include_in_schema=False)
    async def run_page(run_id: str) -> FileResponse:
        return FileResponse(WEB_DIR / "run.html")

    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")

    @app.get("/api/v1/agents", tags=["agents"])
    async def agents() -> dict[str, Any]:
        return {"agents": AGENT_CATALOG}

    @app.get("/api/v1/status", tags=["status"])
    async def status(state: Runtime = Depends(runtime)) -> dict[str, Any]:
        return await state.status()

    # -- dashboard ----------------------------------------------------------
    @app.get("/api/v1/dashboard", tags=["dashboard"])
    async def dashboard(state: Runtime = Depends(runtime)) -> dict[str, Any]:
        """Single polling snapshot for an operational dashboard."""
        return await DashboardService(settings, state).summary()

    @app.get("/api/v1/dashboard/runs", tags=["dashboard"])
    async def dashboard_runs(
        limit: int = Query(default=20, ge=1, le=100),
        state: Runtime = Depends(runtime),
    ) -> list[dict[str, Any]]:
        service = DashboardService(settings, state)
        return await asyncio.to_thread(service.run_summaries, limit)

    @app.get(
        "/api/v1/dashboard/runs/{run_id}",
        response_model=RunReport,
        tags=["dashboard"],
    )
    async def dashboard_run(
        run_id: str,
        state: Runtime = Depends(runtime),
    ) -> RunReport:
        service = DashboardService(settings, state)
        try:
            return await asyncio.to_thread(service.get_run, run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"run {run_id} not found") from exc

    @app.get("/api/v1/dashboard/events", tags=["dashboard"])
    async def dashboard_events(
        run_id: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=1000),
        since: str | None = Query(default=None, description="ISO-8601 lower bound"),
        state: Runtime = Depends(runtime),
    ) -> list[dict[str, Any]]:
        service = DashboardService(settings, state)
        try:
            return await service.event_feed(run_id=run_id, limit=limit, since=since)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"run {run_id} not found") from exc

    @app.get("/api/v1/dashboard/legal", tags=["dashboard"])
    async def dashboard_legal(state: Runtime = Depends(runtime)) -> dict[str, Any]:
        return await DashboardService(settings, state).legal()

    @app.get("/api/v1/dashboard/listings", tags=["dashboard"])
    async def dashboard_listings(
        state: Runtime = Depends(runtime),
    ) -> list[dict[str, Any]]:
        service = DashboardService(settings, state)
        return await asyncio.to_thread(service.listings)

    @app.get("/api/v1/dashboard/orders", tags=["dashboard"])
    async def dashboard_orders(
        state: Runtime = Depends(runtime),
    ) -> list[dict[str, Any]]:
        return await DashboardService(settings, state).orders()

    @app.get("/api/v1/dashboard/receipts", tags=["dashboard"])
    async def dashboard_receipts(
        state: Runtime = Depends(runtime),
    ) -> list[dict[str, Any]]:
        return await DashboardService(settings, state).receipts()

    @app.get("/api/v1/dashboard/stream", tags=["dashboard"])
    async def dashboard_stream(
        request: Request,
        interval_seconds: float = Query(default=5, ge=1, le=60),
        once: bool = Query(default=False, description="Emit one frame then close"),
        state: Runtime = Depends(runtime),
    ) -> StreamingResponse:
        service = DashboardService(settings, state)

        async def frames():
            while True:
                yield sse_event(await service.summary())
                if once or await request.is_disconnected():
                    break
                await asyncio.sleep(interval_seconds)

        return StreamingResponse(
            frames(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # -- market scout -------------------------------------------------------
    @app.post(
        "/api/v1/agents/market-scout/discover",
        response_model=DiscoveryReport,
        tags=["agents"],
    )
    async def discover(
        payload: DiscoveryRequest,
        state: Runtime = Depends(runtime),
    ) -> DiscoveryReport:
        return await state.call(
            state.pipeline.discover, payload.regions, payload.categories
        )

    # -- merchandiser -------------------------------------------------------
    @app.post(
        "/api/v1/agents/merchandiser/dossier",
        response_model=ArbitrageDossier,
        tags=["agents"],
    )
    async def dossier(
        payload: DossierRequest,
        state: Runtime = Depends(runtime),
    ) -> ArbitrageDossier:
        def build() -> ArbitrageDossier:
            report = state.pipeline.discover(payload.regions, payload.categories)
            pair = _select_pair(report, payload.source_slug, payload.destination_slug)
            return state.pipeline.merchandise(pair, payload.categories)

        return await state.call(build)

    # -- vendor -------------------------------------------------------------
    @app.post(
        "/api/v1/agents/vendor/publish",
        response_model=PublishResponse,
        tags=["agents"],
    )
    async def publish(
        payload: PublishRequest,
        state: Runtime = Depends(runtime),
    ) -> PublishResponse:
        def build() -> PublishResponse:
            report = state.pipeline.discover(payload.regions, payload.categories)
            pair = _select_pair(report, payload.source_slug, payload.destination_slug)
            dossier_result = state.pipeline.merchandise(pair, payload.categories)
            published = state.pipeline.publish(dossier_result)
            return PublishResponse(
                listings=published.listings,
                blocked=published.blocked,
            )

        return await state.call(build)

    @app.get("/api/v1/listings", response_model=list[Listing], tags=["vendor"])
    async def listings(state: Runtime = Depends(runtime)) -> list[Listing]:
        return await asyncio.to_thread(state.pipeline.state.listings)

    @app.post(
        "/api/v1/agents/vendor/order",
        response_model=OrderPayload,
        tags=["agents"],
    )
    async def capture_order(
        payload: OrderRequest,
        state: Runtime = Depends(runtime),
    ) -> OrderPayload:
        def capture() -> OrderPayload:
            listing = next(
                (
                    item
                    for item in state.pipeline.state.listings()
                    if item.internal_sku == payload.internal_sku
                ),
                None,
            )
            if listing is None:
                raise KeyError(f"no listing for SKU {payload.internal_sku}")
            return state.pipeline.vendor.capture_order(
                listing,
                payload.destination_order_id,
                payload.customer,
                quantity=payload.quantity,
                payment_status=payload.payment_status,
            )

        try:
            return await state.call(capture)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # -- buyer --------------------------------------------------------------
    @app.post(
        "/api/v1/agents/buyer/fulfill",
        response_model=FulfillmentReceipt,
        tags=["agents"],
    )
    async def fulfill(
        order: OrderPayload,
        state: Runtime = Depends(runtime),
    ) -> FulfillmentReceipt:
        return await state.call(state.pipeline.buyer.fulfill, order)

    # -- full pipeline ------------------------------------------------------
    @app.post("/api/v1/pipeline/run", response_model=RunReport, tags=["pipeline"])
    async def run_pipeline(
        payload: RunRequest,
        state: Runtime = Depends(runtime),
    ) -> RunReport:
        if settings.mode != "simulation":
            raise HTTPException(
                status_code=409,
                detail=(
                    "the full pipeline endpoint is simulation-only; use the agent "
                    "endpoints with real marketplace orders in live mode"
                ),
            )
        return await state.run_pipeline(
            order_count=payload.order_count,
            scenario=payload.scenario,
            regions=payload.regions,
            categories=payload.categories,
        )

    @app.get("/api/v1/runs/latest", response_model=RunReport, tags=["pipeline"])
    async def latest(state: Runtime = Depends(runtime)) -> RunReport:
        report = await state.latest_run()
        if report is None:
            raise HTTPException(status_code=404, detail="no runs have completed yet")
        return report

    return app


app = create_app()


def main() -> None:
    settings = Settings()
    uvicorn.run(
        create_app(settings),
        host=settings.api_host,
        port=settings.api_port,
        log_level=settings.log_level.lower(),
        proxy_headers=True,
    )


if __name__ == "__main__":  # pragma: no cover
    main()
