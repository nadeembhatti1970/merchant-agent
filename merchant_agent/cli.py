"""Command line interface for merchant-agent.

    merchant-agent run --seed 7 --orders 3 --scenario price_spike
    merchant-agent scout --region US
    merchant-agent merchandise --pair ebay>walmart
    merchant-agent config
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import __version__
from .config import Settings
from .errors import MerchantAgentError
from .jsonio import dumps
from .money import format_money
from .orchestrator import SCENARIOS, MerchantPipeline
from .schemas import ArbitrageDossier, DiscoveryReport, RunReport

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Autonomous cross-market e-commerce arbitrage (simulation by default).",
)
console = Console()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _print_json(value: object) -> None:
    typer.echo(dumps(value))


def _settings(
    *,
    mode: str,
    seed: int,
    state_dir: Path | None,
    output_dir: Path | None,
    approval_policy: str | None,
) -> Settings:
    overrides: dict[str, object] = {"mode": mode, "simulation_seed": seed}
    if state_dir is not None:
        overrides["state_dir"] = state_dir
    if output_dir is not None:
        overrides["output_dir"] = output_dir
    if approval_policy is not None:
        overrides["approval_policy"] = approval_policy
    return Settings(**overrides)


def _interactive_approver(request):
    if not sys.stdin.isatty():
        return False
    console.print(
        Panel(
            f"[bold]{request.action}[/bold] {request.subject}\n"
            f"Amount: {request.currency} {request.amount:,.2f}\n"
            f"Reason: {request.reason}",
            title=f"HITL approval {request.approval_id}",
        )
    )
    return typer.confirm("Approve this action?", default=False)


def _pipeline(
    settings: Settings,
    *,
    interactive: bool,
) -> MerchantPipeline:
    approver = _interactive_approver if interactive else None
    return MerchantPipeline(settings, approver=approver)


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------


@app.command()
def run(
    mode: str = typer.Option("simulation", "--mode", help="simulation or live"),
    seed: int = typer.Option(0, "--seed", help="deterministic simulation seed"),
    orders: int = typer.Option(3, "--orders", min=0, help="simulated customer orders"),
    scenario: str = typer.Option(
        "happy",
        "--scenario",
        help=f"one of: {', '.join(SCENARIOS)}",
    ),
    region: list[str] | None = typer.Option(
        None, "--region", help="target region(s), repeatable (e.g. --region US)"
    ),
    category: list[str] | None = typer.Option(
        None, "--category", help="target category/categories, repeatable"
    ),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="artifact directory (default: var/merchant-agent/runs/<id>)"
    ),
    state_dir: Path | None = typer.Option(None, "--state-dir"),
    approval_policy: str | None = typer.Option(
        None, "--approval-policy", help="auto, queue, or deny"
    ),
    approve: bool = typer.Option(
        False, "--approve", help="interactively answer HITL prompts (queue policy)"
    ),
    as_json: bool = typer.Option(False, "--json", help="print the run report as JSON"),
) -> None:
    """Run the full Scout -> Merchandiser -> Vendor -> Buyer pipeline."""
    try:
        settings = _settings(
            mode=mode,
            seed=seed,
            state_dir=state_dir,
            output_dir=None,
            approval_policy=approval_policy,
        )
        pipeline = _pipeline(settings, interactive=approve)
        report = pipeline.run(
            regions=region,
            categories=category,
            order_count=orders,
            scenario=scenario,
            output_dir=output,
        )
    except (MerchantAgentError, ValueError) as exc:
        console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if as_json:
        _print_json(report)
    else:
        _render_run(report)
        console.print(f"\nArtifacts: [bold]{report.output_dir}[/bold]")


@app.command()
def scout(
    mode: str = typer.Option("simulation", "--mode"),
    seed: int = typer.Option(0, "--seed"),
    region: list[str] | None = typer.Option(None, "--region"),
    category: list[str] | None = typer.Option(None, "--category"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Discover and rank marketplaces and source->destination pairs."""
    try:
        settings = _settings(
            mode=mode, seed=seed, state_dir=None, output_dir=None, approval_policy=None
        )
        pipeline = _pipeline(settings, interactive=False)
        report = pipeline.discover(region, category)
    except MerchantAgentError as exc:
        console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if as_json:
        _print_json(report)
    else:
        _render_discovery(report)


@app.command()
def merchandise(
    pair: str | None = typer.Option(
        None, "--pair", help="source>destination slugs, e.g. ebay>walmart"
    ),
    mode: str = typer.Option("simulation", "--mode"),
    seed: int = typer.Option(0, "--seed"),
    region: list[str] | None = typer.Option(None, "--region"),
    category: list[str] | None = typer.Option(None, "--category"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Build a product arbitrage dossier for a market pair."""
    try:
        settings = _settings(
            mode=mode, seed=seed, state_dir=None, output_dir=None, approval_policy=None
        )
        pipeline = _pipeline(settings, interactive=False)
        discovery = pipeline.discover(region, category)
        selected = _select_pair(discovery, pair)
        dossier = pipeline.merchandise(selected, category)
    except (MerchantAgentError, ValueError) as exc:
        console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if as_json:
        _print_json(dossier)
    else:
        _render_dossier(dossier)


@app.command()
def config(
    mode: str = typer.Option("simulation", "--mode"),
    seed: int = typer.Option(0, "--seed"),
) -> None:
    """Print the effective configuration (environment overrides included)."""
    settings = Settings(mode=mode, simulation_seed=seed)
    table = Table(title="merchant-agent configuration", show_header=True)
    table.add_column("Setting")
    table.add_column("Value", justify="right")
    for key, value in settings.model_dump().items():
        table.add_row(key, str(value))
    console.print(table)


@app.command()
def version() -> None:
    """Print the package version."""
    console.print(f"merchant-agent {__version__}")


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------


def _select_pair(report: DiscoveryReport, pair: str | None):
    if not pair:
        if not report.market_pairs:
            raise MerchantAgentError("no compatible market pairs were found")
        return report.market_pairs[0]
    if ">" not in pair:
        raise ValueError("--pair must look like 'ebay>walmart'")
    source, destination = (part.strip() for part in pair.split(">", 1))
    for candidate in report.market_pairs:
        if (
            candidate.source_slug == source
            and candidate.destination_slug == destination
        ):
            return candidate
    available = ", ".join(
        f"{item.source_slug}>{item.destination_slug}" for item in report.market_pairs
    )
    raise ValueError(f"pair {pair!r} not found; available pairs: {available}")


def _render_discovery(report: DiscoveryReport) -> None:
    table = Table(title="Ranked marketplaces", show_header=True)
    table.add_column("#", justify="right")
    table.add_column("Marketplace")
    table.add_column("Role")
    table.add_column("Regions")
    table.add_column("Fees")
    table.add_column("Score", justify="right")
    for market in report.recommended_markets:
        fees = market.fee_summary
        table.add_row(
            str(market.rank),
            f"{market.platform_name} ({market.slug})",
            market.role,
            ", ".join(market.supported_regions),
            f"{fees.commission_rate} + {fees.payment_processing}",
            f"{market.score:.1f}",
        )
    console.print(table)

    pairs = Table(title="Source -> Destination pairs", show_header=True)
    pairs.add_column("Pair")
    pairs.add_column("Fee drag", justify="right")
    pairs.add_column("Score", justify="right")
    pairs.add_column("Rationale", overflow="fold")
    for market_pair in report.market_pairs:
        pairs.add_row(
            f"{market_pair.source_market} -> {market_pair.destination_market}",
            f"{market_pair.estimated_fee_drag_percentage:.1f}%",
            f"{market_pair.score:.1f}",
            market_pair.pair_rationale,
        )
    console.print(pairs)
    console.print(
        "\n[dim]Simulation data only; URLs use the reserved .invalid TLD. "
        "Verify fees and policies live before deployment.[/dim]"
    )


def _render_dossier(dossier: ArbitrageDossier) -> None:
    table = Table(
        title=(
            f"Arbitrage opportunities - {dossier.source_market} -> "
            f"{dossier.destination_market}"
        ),
        show_header=True,
    )
    table.add_column("Opportunity")
    table.add_column("Buy", justify="right")
    table.add_column("Sell", justify="right")
    table.add_column("Net", justify="right")
    table.add_column("ROI", justify="right")
    table.add_column("Compliance")
    table.add_column("Legal")
    for opportunity in dossier.opportunities:
        table.add_row(
            opportunity.product_title,
            format_money(opportunity.source_listing.price, opportunity.source_listing.currency),
            format_money(opportunity.recommended_sell_price, opportunity.source_listing.currency),
            format_money(opportunity.unit_economics.net_profit, opportunity.source_listing.currency),
            f"{opportunity.unit_economics.roi_percentage:.1f}%",
            opportunity.compliance_status,
            f"{opportunity.legal.status} ({opportunity.legal.destination_jurisdiction})",
        )
    console.print(table)

    if dossier.rejections:
        rejected = Table(title="Rejected opportunities", show_header=True)
        rejected.add_column("Product")
        rejected.add_column("Reason")
        rejected.add_column("Details", overflow="fold")
        for rejection in dossier.rejections:
            rejected.add_row(
                rejection.product_title, rejection.reason_code, rejection.details
            )
        console.print(rejected)
    console.print(
        f"\nThresholds: ROI >= {dossier.thresholds.min_roi_percentage}%, "
        f"net >= {dossier.thresholds.min_net_profit}, "
        f"seller rating >= {dossier.thresholds.min_seller_rating}%."
    )


def _render_run(report: RunReport) -> None:
    metrics = report.metrics
    console.print(
        Panel(
            f"[bold]Run:[/bold] {report.run_id}\n"
            f"[bold]Pair:[/bold] {report.dossier.source_market} -> "
            f"{report.dossier.destination_market}\n"
            f"[bold]Scenario:[/bold] {report.scenario} (seed {report.seed})",
            title="merchant-agent",
        )
    )
    table = Table(show_header=True)
    table.add_column("Stage")
    table.add_column("Count", justify="right")
    table.add_row("Markets evaluated", str(metrics.markets_evaluated))
    table.add_row("Pairs proposed", str(metrics.pairs_proposed))
    table.add_row("Viable opportunities", str(metrics.opportunities_found))
    table.add_row("Rejected opportunities", str(metrics.opportunities_rejected))
    table.add_row("Listings published", str(metrics.listings_published))
    table.add_row("Listings blocked", str(metrics.listings_blocked))
    table.add_row("Orders received", str(metrics.orders_received))
    table.add_row("Orders fulfilled", str(metrics.orders_fulfilled))
    table.add_row("Exceptions", str(metrics.exceptions))
    console.print(table)

    listings = Table(title="Listings", show_header=True)
    listings.add_column("SKU")
    listings.add_column("Title")
    listings.add_column("Price", justify="right")
    listings.add_column("Qty", justify="right")
    listings.add_column("Status")
    for listing in report.listings:
        listings.add_row(
            listing.internal_sku,
            listing.title,
            f"{listing.listed_price:.2f}",
            str(listing.quantity),
            listing.status,
        )
    console.print(listings)

    if report.receipts:
        receipts = Table(title="Fulfillment", show_header=True)
        receipts.add_column("Order")
        receipts.add_column("Status")
        receipts.add_column("Paid", justify="right")
        receipts.add_column("Tracking")
        for receipt in report.receipts:
            paid = (
                f"{receipt.source_order_details.actual_total_paid:.2f}"
                if receipt.source_order_details
                else "-"
            )
            tracking = receipt.tracking.tracking_number if receipt.tracking else "-"
            receipts.add_row(
                receipt.destination_order_id, receipt.fulfillment_status, paid, tracking
            )
        console.print(receipts)

    if report.exceptions:
        console.print("\n[red]Exceptions[/red]")
        for item in report.exceptions:
            console.print(f"- {item.destination_order_id}: {item.reason} - {item.detail}")

    console.print(
        f"\n[bold]Revenue[/bold] {format_money(metrics.gross_revenue, report.dossier.currency)} | "
        f"[bold]Source cost[/bold] {format_money(metrics.total_cost, report.dossier.currency)} | "
        f"[bold]Contribution[/bold] {format_money(metrics.net_profit, report.dossier.currency)} | "
        f"[bold]Avg ROI[/bold] {metrics.average_roi:.1f}%"
    )
    if report.mode == "simulation":
        console.print(
            "[dim]Simulation mode: all marketplace data is fictional. "
            "No real orders were placed.[/dim]"
        )


if __name__ == "__main__":  # pragma: no cover
    app()
