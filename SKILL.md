# SKILL.md — Agent Skills & Workflows

---

## 0. UK-centred operating baseline

`merchant-agent` assumes a UK-established seller, `GB` as the home jurisdiction,
and GBP as the reporting currency. Orders may be placed in other jurisdictions,
but cross-border trade is a gated process, not a default.

### Minimum UK baseline
- **Tax:** UK VAT registration/accounting where required; VAT-inclusive consumer prices; input-VAT recovery where eligible; correct treatment of marketplace fees.
- **Customs:** UK EORI where importing/exporting; commodity codes; origin evidence; import VAT/duty; CDS or carrier broker data. Source-origin imports (for example CN→GB) need UK import formalities even when the sale is UK-domestic.
- **Consumer law:** Consumer Contracts Regulations 2013 — 14-day distance-selling cancellation right where applicable; clear returns, delivery, and total-price information.
- **Product safety:** General Product Safety Regulations, traceability, UKCA or CE marking where applicable, UK responsible-person duties for regulated goods.
- **Producer responsibility:** WEEE, batteries, packaging EPR, and UK REACH obligations where applicable.
- **Data protection:** UK GDPR/DPA 2018 lawful basis, minimisation, retention, subject rights, and transfer safeguards.
- **Sanctions/export controls:** Screen destination, end user, product and end use; do not trade with denied destinations.
- **Marketplace obligations:** Seller-of-record, brand gating/resale authorization, product-safety pledges, and marketplace reporting.

### Destination checklist
- **EU/EEA:** EU GPSR EU responsible person and traceability; CE/declaration of conformity; EU VAT IOSS/OSS or local registration; EPR/WEEE/packaging/battery registration; EU GDPR transfer safeguards; 14-day withdrawal right.
- **United States:** US importer of record and CBP entry; state sales-tax nexus/marketplace-facilitator review; CPSC/FCC/FDA category certificates; destination returns (no UK 14-day right); US state privacy/transfer safeguards.
- **Northern Ireland:** Windsor Framework dual-regulatory treatment; CE/UKNI and EU goods rules may apply.
- **Everywhere else:** Obtain local tax, customs, product-safety, consumer, and data-protection advice. Unknown jurisdictions default to `Requires Review`.
- **Chinese source markets:** AliExpress and Temu are supported sources. Check Chinese export documentation, country-of-origin, product safety and destination import formalities; imports default to `Requires Review`.
- **Dangerous goods:** Lithium batteries, aerosols, fragrances, flammables, and other hazmat require carrier approval, UN 38.3 evidence, dangerous-goods documentation, and compliant packaging.

### Legal status lifecycle
| Status | Meaning | Action |
| --- | --- | --- |
| `Cleared` | No blocking issue; requirements still apply. | Publish/purchase, retaining evidence. |
| `Requires Review` | Cross-border, regulated category, brand-gated, or unknown jurisdiction. | Stop for HITL approval with the requirement list attached. |
| `Blocked` | Sanctions, prohibited category, cross-border disabled, or hard legal stop. | Never list, sell, purchase, or ship. |

> This is a compliance checklist, not legal advice. Qualified UK and destination counsel must validate every live lane.

### Runtime and deployment controls
- The same models are served by the CLI and the FastAPI service at `/api/v1/*`; health probes are `/healthz` and `/readyz`.
- `/dashboard` provides the browser overview UI and `/dashboard/runs/{run_id}` the run detail page, backed by `/api/v1/dashboard` resources and a 10-second live refresh. `/api/v1/dashboard/stream` emits Server-Sent Events; keep dashboard payloads read-only and PII-redacted.
- `helm/merchant-agent` runs the API and scheduler 24/7 with one single-writer pod. Configure UK/legal values via Helm values and runtime credentials via `create-k8s-secret.sh`; CI/CD tokens stay in GitHub repository secrets.
- Optional OpenRouter copy generation must be treated as untrusted input: validate output, preserve the independent-resale disclosure, and fall back to the template on provider failure. Helm forwards the explicit `config.copywriterBackend` value; default is deterministic `template`.
- All runtime settings live in `.env.example`; runtime credentials go to the Kubernetes Secret. Docker Hub and GitHub tokens are GitHub repository secrets for Actions only and never belong in `.env`, Helm values, or Kubernetes Secrets.

### Live adapter rollout
0. Review `config/marketplace_api.json` (official endpoint/auth/required-field research) and `config/market_profiles.json` (marketplace profile template). Treat `vendor_access_required` and `pending` entries as blockers until verified.
1. Complete the built-in `LiveMarketplaceAdapter` subclasses in `merchant_agent/adapters/live_adapters.py`. Required hooks: `offers`, `benchmarks`, `quote`, `purchase`, `tracking`, `publish_listing`, `update_listing`, `upload_tracking`, `poll_orders`. No fabricated market data is permitted.
2. Supply verified, dated `MarketProfile` records in `MARKET_PROFILES_FILE` with `data_source: live`.
3. Select the enabled adapters by slug through `LIVE_ADAPTERS`; built-in subclasses live in `merchant_agent/adapters/live_adapters.py`, so no module-path mapping is required. Provide the marketplace credentials listed in `.env.example`; live adapters fail closed if credentials are missing.
4. Keep `legal_review_required=true`, start in sandbox, and verify VAT/EORI/customs, UKCA/CE/GPSR, sanctions and data-protection evidence before production.
5. Run the API with live mode; the simulation scheduler and full-pipeline run endpoint are disabled. The live order poller calls each destination adapter's `poll_orders`, then routes normalized orders through the idempotent buyer/vendor flow. Marketplace webhooks can use the same handoff.
6. Built-in adapter classes ship with the image; only a custom subclass needs a derived image/dependency. Keep the Helm chart's live render guard satisfied (adapters, profiles file, Secret).

---

## 1. Skill: `marketplace-discovery`
**Assigned Agent:** `market-scout`  
**Description:** Systematic discovery, qualification, and pairing of online marketplaces for sourcing and selling goods from a UK base.

### Prerequisites & Tools
- Web search and browsing tools for verifying active marketplaces, seller/buyer policies, and current fee schedules.
- Jurisdiction-eligibility and sanctions-screening tools.
- Structured data formatting capabilities (JSON).

### Step-by-Step Execution Workflow
1. **Analyze Constraints:** Extract the UK home jurisdiction, target regions (default GB), currencies (default GBP/EUR), product categories, and cross-border trade constraints.
2. **Channel Discovery:** Identify UK marketplaces (e.g. OnBuy, eBay UK, Amazon UK, Etsy UK), EU/regional leaders (e.g. Amazon EU, Allegro, Cdiscount), and suitable international destinations (e.g. US, Mercado Libre, Rakuten).
3. **Policy & Eligibility Filtering:**
   - Check each platform's dropshipping/arbitrage policy and seller-of-record requirements.
   - Verify UK seller residency, VAT/EORI registration, destination entity/importer requirements, brand gating, and restricted-item policies.
   - Screen for sanctions, export controls, dangerous goods, and destination product-safety obligations.
4. **Fee & Margin Viability Check:** Retrieve current listing, referral/commission, and payment-processing fees; note VAT treatment and any FX spread.
5. **Output Generation:** Rank viable markets and propose compatible `Source Market -> Destination Market` pairs with jurisdiction notes and a preference for UK-domestic lanes where margin is comparable.

### Output Schema
```json
{
  "mode": "simulation | live",
  "target_regions": ["GB"],
  "recommended_markets": [
    {
      "rank": 1,
      "platform_name": "string",
      "role": "Source | Destination | Both",
      "url": "https://...",
      "fee_summary": {
        "subscription": "string",
        "commission_rate": "string",
        "payment_processing": "string"
      },
      "dropshipping_policy_notes": "string",
      "supported_regions": ["string"],
      "data_source": "simulation | live"
    }
  ],
  "market_pairs": [
    {
      "source_market": "string",
      "destination_market": "string",
      "pair_rationale": "string",
      "estimated_fee_drag_percentage": 0.0
    }
  ]
}
```

### Guardrails & Edge Cases
- **Policy Violations:** Flag platforms that ban retail-arbitrage fulfilment or competitor-branded packaging.
- **Outdated Fee Data:** Verify current fee tiers for the specific category and destination.
- **Jurisdiction Access:** Do not propose a lane where the UK seller cannot lawfully establish the required seller/importer/responsible-person status.
- **Sanctions:** Never propose a lane to a denied destination; escalate ambiguous end uses.

---

## 2. Skill: `cross-market-merchandising`
**Assigned Agent:** `merchandiser`  
**Description:** Product research, price-spread analysis, supplier vetting, and UK/cross-border unit-economics validation between a source and destination marketplace.

### Prerequisites & Tools
- Product search, price comparison, and marketplace analytics tools.
- GBP currency conversion, UK VAT/duty, destination import-tax, and fee-calculation utilities.
- UK/destination legal and product-safety checklist tooling.

### Step-by-Step Execution Workflow
1. **Product & Demand Discovery:** Search the destination market for high-demand, steady-velocity items with healthy price points and manageable competition.
2. **Source Matching:** Locate identical products (exact UPC/EAN/MPN or verified match) on the source market at a significantly lower price, with matching condition and regional variant.
3. **Supplier & SLA Vetting:**
   - Verify seller rating (≥95% positive or platform-verified status).
   - Confirm shipping transit times meet the destination marketplace SLA; account for customs clearance.
   - Check stock depth and seller reliability.
4. **Unit Economics & Margin Calculation (GBP):**
   - Compute net profit using:
     $$\text{Net Profit} = P_{\text{dest}} - \left(P_{\text{src}} + S_{\text{src}} + F_{\text{dest}} + T_{\text{fees}} + B_{\text{risk}}\right)$$
     where \(P_{\text{src}}\) is source cost, \(S_{\text{src}}\) shipping, \(F_{\text{dest}}\) destination fees, \(T_{\text{fees}}\) payment/FX/duty/tax costs (avoid double-counting recoverable VAT), and \(B_{\text{risk}}\) the return buffer.
   - Filter out items failing minimum ROI or net-profit thresholds.
5. **Compliance Check:** Verify brand gating, IP/trademark risk, hazmat/dangerous-goods restrictions, product-safety markings, and destination restrictions.
6. **Legal Assessment:** Attach a `LegalAssessment` containing the UK baseline, destination jurisdiction, customs/importer-of-record duties, VAT/duty treatment, consumer cancellation, product markings, responsible-person/EPR duties, data-transfer safeguards, sanctions, and destination-specific requirements. Block hard stops; send review items to HITL.
7. **IP & Resale Authorization:** Confirm the brand is not gated and does not aggressively issue takedowns against resellers.

### Output Schema
```json
{
  "generated_at": "YYYY-MM-DDTHH:MM:SSZ",
  "mode": "simulation | live",
  "home_jurisdiction": "GB",
  "source_market": "string",
  "destination_market": "string",
  "source_slug": "string",
  "destination_slug": "string",
  "currency": "GBP",
  "opportunities": [
    {
      "opportunity_id": "string",
      "product_title": "string",
      "brand": "string",
      "category": "string",
      "condition": "new | used | refurbished",
      "identifiers": { "upc": "string", "mpn": "string", "sku": "string" },
      "source_listing": {
        "url": "https://...",
        "price": 0.0,
        "shipping_cost": 0.0,
        "currency": "GBP",
        "seller_rating": "97.0%",
        "estimated_delivery_days": 0,
        "ships_from": "GB"
      },
      "destination_benchmark": {
        "reference_url": "https://...",
        "target_sell_price": 0.0,
        "currency": "GBP",
        "estimated_monthly_sales": 0,
        "condition": "new"
      },
      "unit_economics": {
        "total_landed_cost": 0.0,
        "estimated_platform_fees": 0.0,
        "net_profit": 0.0,
        "roi_percentage": 0.0
      },
      "compliance_status": "Approved | Requires Review",
      "legal": {
        "origin_jurisdiction": "GB",
        "destination_jurisdiction": "GB",
        "destination_name": "United Kingdom",
        "status": "Cleared | Requires Review | Blocked",
        "cross_border": false,
        "customs_required": false,
        "consumer_cancellation_days": 14,
        "responsible_person_required": false,
        "requirements": ["string"],
        "notes": ["string"]
      }
    }
  ],
  "rejections": [
    {
      "product_title": "string",
      "sku": "string",
      "reason_code": "NO_DESTINATION_MATCH | CONDITION_MISMATCH | PROHIBITED_ITEM | RESTRICTED_CATEGORY | SUPPLIER_RATING_LOW | DELIVERY_TOO_SLOW | STOCK_TOO_LOW | BUDGET_EXCEEDED | ROI_TOO_LOW | PROFIT_TOO_LOW | CANNOT_HIT_MARGIN_AT_COMPETITIVE_PRICE | PRICE_VOLATILITY | LEGAL_BLOCKED",
      "details": "string"
    }
  ]
}
```

### Guardrails & Edge Cases
- **False Matches:** Never match different bundle quantities, refurbished vs. new conditions, or regional voltage/plug variants without explicit adjustment.
- **Price Volatility:** Flag items on temporary flash sales where baseline source prices would result in a loss.
- **Tax Treatment:** Do not treat recoverable input VAT as a cost; do not assume a UK VAT rate applies in the destination.
- **Cross-Border:** A cross-border or regulated item must carry `Requires Review`; sanctions/prohibited items must be `Blocked`.
- **Evidence:** Keep product-safety, origin, marking, and supplier evidence for the required accounting/regulatory period.

---

## 3. Skill: `listing-and-order-management`
**Assigned Agent:** `vendor`  
**Description:** Publishing optimized UK/cross-border-compliant listings to the destination store, syncing price/stock, and routing incoming orders to fulfilment.

### Prerequisites & Tools
- Destination marketplace Seller API or authenticated browser automation.
- Copywriting and image-formatting utilities.
- Listing-taxonomy, VAT-inclusive pricing, returns/cancellation, and jurisdiction-policy tools.

### Step-by-Step Execution Workflow
1. **Listing Content Preparation:**
   - Write an original, keyword-rich title and description tailored to the destination platform's rules.
   - Ensure images are clean, high-resolution, and free of competitor watermarks.
   - Show condition, included items, handling time, total price (VAT-inclusive where required), delivery, returns, and the 14-day cancellation right where applicable.
   - Publish only after compliance/legal gates approve; never publish a `Blocked` item.
   - Set handling time to cover supplier lead time plus customs clearance buffer.
2. **Publish Listing:** Submit to the destination store; record live listing ID, URL, price, quantity, destination jurisdiction, and legal status.
3. **Continuous Sync Loop:**
   - Poll the source listing for price increases, stockouts, and legal/compliance changes.
   - Adjust destination price to protect margin or pause/zero inventory when thresholds are breached.
   - Re-run destination restrictions if the marketplace or product category changes.
4. **Order Capture & Dispatch:**
   - Verify payment clearance and marketplace order validity.
   - Preserve product category, destination jurisdiction, legal status, and requirements.
   - Emit an `OrderFulfillmentRequest` to `buyer` with source URL/SKU, max buy price, customer address, and legal metadata.
5. **Tracking Upload:** Once `buyer` confirms dispatch, upload tracking and mark the order shipped.

### Output Schema
```json
{
  "event_type": "LISTING_PUBLISHED | ORDER_RECEIVED",
  "listing": {
    "internal_sku": "string",
    "destination_market": "string",
    "destination_listing_id": "string",
    "destination_url": "https://...",
    "product_category": "string",
    "destination_jurisdiction": "GB",
    "legal_status": "Cleared | Requires Review | Blocked",
    "legal_requirements": ["string"],
    "listed_price": 0.0,
    "currency": "GBP",
    "status": "Active | Paused | Pending Approval | Rejected"
  },
  "order_payload": {
    "destination_order_id": "string",
    "source_market": "string",
    "source_sku": "string",
    "source_url": "https://...",
    "quantity": 1,
    "max_buy_price": 0.0,
    "currency": "GBP",
    "product_category": "string",
    "destination_jurisdiction": "GB",
    "legal_status": "Cleared | Requires Review | Blocked",
    "legal_requirements": ["string"],
    "shipping_address": {
      "full_name": "string",
      "address_line_1": "string",
      "address_line_2": "string",
      "city": "string",
      "state_province": "string",
      "postal_code": "string",
      "country_code": "GB",
      "phone": "string"
    }
  }
}
```

### Guardrails & Edge Cases
- **Copyrighted Descriptions:** Do not copy proprietary brand marketing copy; rewrite descriptions cleanly.
- **Unauthorized Affiliation:** Never claim to be an official dealer, authorized reseller, or brand partner without written proof.
- **Cancellation/Returns:** Do not suppress mandatory UK/EU consumer rights. Customised/perishable exclusions must be legally valid and clearly disclosed.
- **Handling Time Buffer:** Add 1–2 business days plus customs clearance time where applicable.
- **Legal Metadata:** Do not strip destination jurisdiction or legal requirements from orders; the buyer depends on them.

---

## 4. Skill: `automated-order-fulfillment`
**Assigned Agent:** `buyer`  
**Description:** Purchasing sold items from the source marketplace and shipping them to the end customer with UK/cross-border reconciliation, tracking, and legal gates.

### Prerequisites & Tools
- Source marketplace buyer account/checkout API or browser automation.
- Payment-method management, address validation, sanctions screening, and customs/dangerous-goods tools.

### Step-by-Step Execution Workflow
1. **Pre-Purchase Verification:**
   - Confirm the destination order is valid and paid.
   - Fetch live source price, shipping cost, stock, and seller.
   - Abort if `live_total_cost > max_buy_price`, item is out of stock, or a duplicate purchase is detected.
2. **Jurisdiction and Legal Re-check:**
   - Re-run the legal assessment using the customer's actual `country_code` and product category.
   - Halt with `LEGAL_BLOCKED` on sanctions, prohibited categories, disabled cross-border sales, or other hard stops.
   - Require HITL approval for `Requires Review` (cross-border, regulated, brand-gated, or unknown jurisdiction).
   - Confirm importer of record, Incoterms, customs documentation, duty/import-VAT allocation, and dangerous-goods/transport requirements.
3. **Address & Gift Options:**
   - Validate the customer's shipping address format for the source platform and destination.
   - Set the customer's address as the delivery destination.
   - Enable gift/suppress-invoice options where supported.
4. **Execute Purchase:** Complete checkout and capture the `source_order_id` and actual total paid.
5. **Shipment Monitoring & Handoff:**
   - Poll until dispatched; extract carrier and tracking number.
   - Pass the receipt back to `vendor` so the customer order loop closes.
   - Retain required customs/tax evidence for the statutory period; minimise other PII.

### Output Schema
```json
{
  "destination_order_id": "string",
  "fulfillment_status": "PURCHASED | SHIPPED | EXCEPTION_HALTED",
  "source_order_details": {
    "source_market": "string",
    "source_order_id": "string",
    "actual_total_paid": 0.0,
    "currency": "GBP",
    "estimated_delivery_date": "YYYY-MM-DD"
  },
  "tracking": {
    "carrier": "string",
    "tracking_number": "string",
    "tracking_url": "https://..."
  },
  "exception_reason": "PRICE_SPIKE | OUT_OF_STOCK | ADDRESS_NOT_SUPPORTED | PAYMENT_NOT_CLEARED | APPROVAL_DENIED | LEGAL_BLOCKED | SOURCE_UNAVAILABLE | PURCHASE_LIMIT_EXCEEDED | PURCHASES_DISABLED | CURRENCY_NOT_SUPPORTED | DAILY_PURCHASE_LIMIT | DAILY_SPEND_LIMIT | MONTHLY_SPEND_LIMIT | OPEN_EXPOSURE_LIMIT | SOURCE_ERROR | null"
}
```

### Guardrails & Edge Cases
- **Price Spike Protection:** Strictly enforce `max_buy_price`; never purchase at a loss without explicit human override.
- **Spend Controls:** Enforce the global purchase kill switch, initial-investment daily/monthly caps, revenue-linked percentage budgets, open-exposure cap and daily purchase count before checkout. Live mode fails closed; simulation bypasses real-money controls. Block currency mismatches unless FX conversion is explicitly configured.
- **Duplicate Order Prevention:** Maintain an idempotency log keyed by `destination_order_id`.
- **Legal Stop:** Never ship to a sanctioned destination, a prohibited category, or an unapproved cross-border lane.
- **Customs Evidence:** Keep commodity codes, origin, value, and tax/duty records; incorrect declarations are a legal risk, not an accounting detail.
- **PII Security:** Never log raw card details or retain customer PII beyond order completion and required accounting/regulatory windows.
