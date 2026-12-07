"""Handoff contracts between agents.

These models are the machine-readable half of every agent interaction. They
mirror the JSON schemas documented in ``SKILL.md`` and add fields that the
runtime needs (listing cost basis, approval decisions, run metrics). Fields
are intentionally explicit: ``extra="forbid"`` makes contract drift a loud
failure instead of a silent surprise.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

# Serialize money as JSON numbers in HTTP responses while keeping exact
# Decimal arithmetic everywhere internally.
Money = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]

Role = Literal["Source", "Destination", "Both"]
DataSource = Literal["simulation", "live"]
ComplianceStatus = Literal["Approved", "Requires Review"]
ListingStatus = Literal["Active", "Paused", "Pending Approval", "Rejected"]
FulfillmentStatus = Literal["PURCHASED", "SHIPPED", "EXCEPTION_HALTED"]

RejectionCode = Literal[
    "NO_DESTINATION_MATCH",
    "CONDITION_MISMATCH",
    "PROHIBITED_ITEM",
    "RESTRICTED_CATEGORY",
    "SUPPLIER_RATING_LOW",
    "DELIVERY_TOO_SLOW",
    "STOCK_TOO_LOW",
    "BUDGET_EXCEEDED",
    "ROI_TOO_LOW",
    "PROFIT_TOO_LOW",
    "CANNOT_HIT_MARGIN_AT_COMPETITIVE_PRICE",
    "PRICE_VOLATILITY",
    "LEGAL_BLOCKED",
]

ApprovalAction = Literal["publish_listing", "purchase_order"]

LegalStatus = Literal["Cleared", "Requires Review", "Blocked"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LegalAssessment(StrictModel):
    """UK baseline plus destination-jurisdiction requirements.

    This is a structured risk assessment, not legal advice. Live trading must
    confirm every requirement with qualified counsel and the relevant authority.
    """

    origin_jurisdiction: str
    destination_jurisdiction: str
    destination_name: str
    status: LegalStatus
    cross_border: bool
    customs_required: bool
    consumer_cancellation_days: int = Field(ge=0)
    responsible_person_required: bool
    requirements: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 1. Market Scout outputs
# ---------------------------------------------------------------------------


class FeeSummary(StrictModel):
    subscription: str
    commission_rate: str
    payment_processing: str


class RecommendedMarket(StrictModel):
    rank: int = Field(ge=1)
    platform_name: str
    slug: str
    role: Role
    url: str
    fee_summary: FeeSummary
    dropshipping_policy_notes: str
    supported_regions: list[str]
    currencies: list[str]
    compliance_flags: list[str] = Field(default_factory=list)
    score: Money = Field(ge=0)
    data_source: DataSource


class MarketPair(StrictModel):
    source_market: str
    destination_market: str
    source_slug: str
    destination_slug: str
    pair_rationale: str
    estimated_fee_drag_percentage: Money = Field(ge=0)
    score: Money = Field(ge=0)


class DiscoveryReport(StrictModel):
    generated_at: datetime
    mode: DataSource
    target_regions: list[str]
    target_categories: list[str]
    recommended_markets: list[RecommendedMarket]
    market_pairs: list[MarketPair]


# ---------------------------------------------------------------------------
# 2. Merchandiser outputs
# ---------------------------------------------------------------------------


class Identifiers(StrictModel):
    upc: str
    mpn: str
    sku: str


class SourceListing(StrictModel):
    url: str
    price: Money = Field(ge=0)
    shipping_cost: Money = Field(ge=0)
    currency: str
    seller_rating: str
    estimated_delivery_days: int = Field(ge=0)
    seller_name: str
    ships_from: str


class SupplierMetrics(StrictModel):
    seller_name: str
    rating_percentage: float = Field(ge=0, le=100)
    completed_orders: int = Field(ge=0)
    stock_depth: int = Field(ge=0)
    estimated_delivery_days: int = Field(ge=0)
    ships_from: str


class DestinationBenchmark(StrictModel):
    reference_url: str
    target_sell_price: Money = Field(gt=0)
    currency: str
    estimated_monthly_sales: int = Field(ge=0)
    competition_seller_count: int = Field(ge=0)
    condition: str


class UnitEconomics(StrictModel):
    """Full cost breakdown for one unit.

    ``total_landed_cost`` covers the source side (item, shipping, duty, tax,
    FX). ``total_cost_of_sale`` adds destination fees and the risk buffer and
    is the denominator for ROI.
    """

    source_price: Money = Field(ge=0)
    shipping_cost: Money = Field(ge=0)
    import_duty: Money = Field(ge=0)
    vat_tax: Money = Field(ge=0)
    fx_cost: Money = Field(ge=0)
    total_landed_cost: Money = Field(ge=0)
    platform_fees: Money = Field(ge=0)
    payment_fees: Money = Field(ge=0)
    risk_buffer: Money = Field(ge=0)
    total_cost_of_sale: Money = Field(ge=0)
    net_profit: Money
    roi_percentage: Money
    net_margin_percentage: Money


class Opportunity(StrictModel):
    opportunity_id: str
    product_title: str
    brand: str
    category: str
    condition: str
    identifiers: Identifiers
    source_listing: SourceListing
    supplier_metrics: SupplierMetrics
    destination_benchmark: DestinationBenchmark
    unit_economics: UnitEconomics
    recommended_sell_price: Money = Field(gt=0)
    quantity_available: int = Field(ge=0)
    compliance_status: ComplianceStatus
    compliance_notes: list[str] = Field(default_factory=list)
    legal: LegalAssessment


class Rejection(StrictModel):
    product_title: str
    sku: str
    reason_code: RejectionCode
    details: str


class Thresholds(StrictModel):
    min_roi_percentage: Money
    min_net_profit: Money
    min_seller_rating: float
    min_stock_depth: int
    max_source_delivery_days: int
    budget_per_order: Money
    currency: str


class ArbitrageDossier(StrictModel):
    generated_at: datetime
    mode: DataSource
    source_market: str
    destination_market: str
    source_slug: str
    destination_slug: str
    home_jurisdiction: str = "GB"
    currency: str
    thresholds: Thresholds
    opportunities: list[Opportunity]
    rejections: list[Rejection]


# ---------------------------------------------------------------------------
# 3. Vendor outputs
# ---------------------------------------------------------------------------


class ShippingAddress(StrictModel):
    full_name: str = Field(min_length=1)
    address_line_1: str = Field(min_length=1)
    address_line_2: str = ""
    city: str = Field(min_length=1)
    state_province: str = ""
    postal_code: str = Field(min_length=2)
    country_code: str
    phone: str = ""

    @field_validator("country_code")
    @classmethod
    def _country_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 2 or not normalized.isalpha():
            raise ValueError("country_code must be an ISO 3166-1 alpha-2 code")
        return normalized


class Listing(StrictModel):
    internal_sku: str
    destination_market: str
    destination_listing_id: str
    destination_url: str
    listed_price: Money = Field(gt=0)
    currency: str
    status: ListingStatus
    quantity: int = Field(ge=0)
    handling_time_days: int = Field(ge=0)
    product_category: str = "unknown"
    destination_jurisdiction: str = "GB"
    source_origin: str = "GB"
    legal_status: LegalStatus = "Cleared"
    legal_requirements: list[str] = Field(default_factory=list)
    title: str
    description: str
    source_market: str
    source_sku: str
    source_url: str
    max_buy_price: Money = Field(gt=0)
    benchmark_price: Money = Field(gt=0)
    benchmark_monthly_sales: int = Field(ge=0)
    source_total_at_publish: Money = Field(gt=0)
    landed_cost_at_publish: Money = Field(ge=0)
    compliance_status: ComplianceStatus
    created_at: datetime


class OrderPayload(StrictModel):
    destination_order_id: str
    destination_listing_id: str
    destination_market: str = ""
    source_market: str
    source_sku: str
    source_url: str
    quantity: int = Field(ge=1)
    max_buy_price: Money = Field(gt=0)
    sale_price: Money = Field(default=Decimal("0"), ge=0)
    currency: str
    product_category: str = "unknown"
    destination_jurisdiction: str = "GB"
    source_origin: str = "GB"
    legal_status: LegalStatus = "Cleared"
    legal_requirements: list[str] = Field(default_factory=list)
    shipping_address: ShippingAddress
    payment_status: Literal["PAID", "PENDING", "FAILED"]
    suppress_invoice: bool = True


class VendorEvent(StrictModel):
    event_type: Literal[
        "LISTING_PUBLISHED",
        "LISTING_PAUSED",
        "ORDER_RECEIVED",
        "TRACKING_UPLOADED",
    ]
    listing: Listing | None = None
    order_payload: OrderPayload | None = None
    detail: str = ""
    at: datetime


# ---------------------------------------------------------------------------
# 4. Buyer outputs
# ---------------------------------------------------------------------------


class SourceOrderDetails(StrictModel):
    source_market: str
    source_order_id: str
    actual_total_paid: Money = Field(ge=0)
    currency: str
    estimated_delivery_date: date
    purchased_at: datetime


class TrackingInfo(StrictModel):
    carrier: str
    tracking_number: str
    tracking_url: str
    status: str
    estimated_delivery_date: date | None = None


class FulfillmentReceipt(StrictModel):
    destination_order_id: str
    fulfillment_status: FulfillmentStatus
    source_order_details: SourceOrderDetails | None = None
    tracking: TrackingInfo | None = None
    exception_reason: str | None = None
    exception_detail: str | None = None
    idempotent_replay: bool = False
    fulfilled_at: datetime


class ExceptionRecord(StrictModel):
    destination_order_id: str
    reason: str
    detail: str
    at: datetime


# ---------------------------------------------------------------------------
# Cross-cutting runtime contracts
# ---------------------------------------------------------------------------


class ApprovalRequest(StrictModel):
    approval_id: str
    action: ApprovalAction
    subject: str
    amount: Money
    currency: str
    reason: str
    requested_at: datetime


class ApprovalDecision(StrictModel):
    approval_id: str
    action: ApprovalAction
    subject: str
    amount: Money | None = None
    currency: str = "USD"
    approved: bool
    approver: str
    reason: str
    decided_at: datetime


class SyncEvent(StrictModel):
    listing_sku: str
    action: Literal["UPDATED", "PAUSED", "UNCHANGED"]
    reason: str
    old_price: Money
    new_price: Money
    old_quantity: int
    new_quantity: int
    at: datetime


class RunMetrics(StrictModel):
    markets_evaluated: int = 0
    pairs_proposed: int = 0
    opportunities_found: int = 0
    opportunities_rejected: int = 0
    listings_published: int = 0
    listings_blocked: int = 0
    orders_received: int = 0
    orders_fulfilled: int = 0
    exceptions: int = 0
    approvals_requested: int = 0
    approvals_denied: int = 0
    gross_revenue: Money = Decimal("0")
    total_cost: Money = Decimal("0")
    net_profit: Money = Decimal("0")
    average_roi: Money = Decimal("0")


class RunReport(StrictModel):
    run_id: str
    mode: DataSource
    scenario: str
    seed: int
    started_at: datetime
    finished_at: datetime
    output_dir: str
    discovery: DiscoveryReport
    dossier: ArbitrageDossier
    listings: list[Listing]
    orders: list[OrderPayload]
    receipts: list[FulfillmentReceipt]
    sync_events: list[SyncEvent]
    approvals: list[ApprovalDecision]
    exceptions: list[ExceptionRecord]
    metrics: RunMetrics
