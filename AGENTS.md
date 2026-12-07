# AGENTS.md — `merchant-agent`

## Project Overview
`merchant-agent` is a UK-centred autonomous multi-agent e-commerce and cross-market arbitrage system. It discovers viable online marketplaces, identifies profitable product spreads between source and destination markets, publishes optimized product listings, and fulfils customer orders end-to-end.

The operating company is assumed to be established in the **United Kingdom**, reporting in **GBP**, with **GB** as its home jurisdiction. Orders may be placed in other jurisdictions, but every cross-border trade must pass the UK baseline and destination-jurisdiction legal checks described below before listing or fulfilment.

## System Pipeline & Architecture
```
[1. Market Scout] ──(Viable Markets)──▶ [2. Merchandiser] ──(Arbitrage Opportunities)──▶ [3. Vendor] ──(Active Listings & Orders)──▶ [4. Buyer]
```

## Runtime Surfaces & Operations
- **CLI:** `merchant-agent run|scout|merchandise|config|version` for deterministic local simulation runs.
- **HTTP API:** `merchant-agent-api` exposes every agent plus `/api/v1/pipeline/run`, `/healthz`, `/readyz`, bearer-token auth, and `/docs`. Read-only `/api/v1/dashboard*` resources provide run/event/listing/legal/order projections and an SSE stream. A no-build browser UI is served at `/dashboard` with run detail pages at `/dashboard/runs/{run_id}`.
- **24/7 Kubernetes:** `helm/merchant-agent` runs one API pod with an in-process scheduler, persistent state, probes, optional ingress, and UK/legal settings. `create-k8s-secret.sh` builds the required Kubernetes Secret from selected `.env` runtime credentials; Docker Hub/GitHub tokens stay in GitHub repository secrets.
- **OpenRouter:** optional listing-copy generation via `MERCHANT_AGENT_COPYWRITER_BACKEND=openrouter`; provider failures fall back to deterministic template copy and emit `COPYWRITER_FALLBACK`. In Helm this is an explicit `config.copywriterBackend` value (`template` by default), never inferred from another flag.
- **Live rollout:** simulation is the default. `MERCHANT_AGENT_MODE=live` selects built-in subclasses from `LIVE_ADAPTERS`, requires verified `MARKET_PROFILES_FILE` data and credentials, and keeps compliance/legal/HITL/idempotency guards. Official endpoint/auth/required-field research lives in `config/marketplace_api.json`; partner-gated APIs remain explicitly unverified. The live order poller feeds marketplace orders through the idempotent buyer/vendor flow. The full pipeline scheduler is simulation-only.
- **Configuration:** all runtime settings and commented live credential names are documented in `.env.example`; non-secret settings belong in Helm values and runtime credentials in the Kubernetes Secret. Docker Hub and GitHub CI tokens are GitHub repository secrets only — never `.env`, Helm values, Kubernetes Secrets, or logs.
- **Legal controls:** `MERCHANT_AGENT_HOME_JURISDICTION=GB`, `LEGAL_*` settings, and `ALLOW_CROSS_BORDER_SALES` drive the `legal.py` assessment embedded in dossiers, listings and orders.

## Global Agent Guidelines
- **Structured Outputs:** All agent findings, state transitions, and handoffs must use predictable, machine-readable JSON schemas alongside concise human-readable summaries.
- **Verification & Accuracy:** Never hallucinate URLs, product SKUs, live prices, stock levels, marketplace fee schedules, listing IDs, tracking numbers, or credentials. Every live adapter value must come from the marketplace API; live mode must fail closed until adapters are implemented and verified.
- **Chinese source markets:** AliExpress and Temu are permitted source markets. Chinese-origin imports must pass export/customs, origin, product-safety and destination-import checks, and are treated as `Requires Review` unless a documented risk assessment clears them.
- **Margin & Risk Protection:** Every trade must maintain a verified net profit margin after accounting for source price, destination platform fees, payment processing, shipping, and taxes/duties. UK consumer prices are normally VAT-inclusive; do not double-count VAT as a cost when the seller can reclaim input VAT.
- **Purchase Controls:** Before any source checkout, enforce the global kill switch, the initial-investment caps (£7/day and £50/month by default), revenue-linked daily/monthly percentage budgets (50%/80% by default), open-exposure cap, daily purchase count, per-order maximum buy price and currency/FX policy. Stricter caps apply in live mode; simulation bypasses real-money controls. Unsupported currencies fail closed; payment-provider limits are additional, not a substitute.
- **Compliance & Terms of Service:** Adhere strictly to marketplace dropshipping policies, intellectual property/trademark rules, platform rate limits, and product-safety rules. Never list prohibited or restricted goods.
- **Human-in-the-Loop (HITL) Gates:** High-risk financial actions (e.g., publishing live listings above a set value, executing buyer purchases, or any cross-border/regulated sale) must support configurable approval thresholds and fail closed when approval is unavailable.
- **UK Legal Baseline:** Every trade starts from UK obligations: correct VAT treatment, customs/EORI where importing or exporting, Consumer Contracts Regulations 2013 (14-day distance-selling cancellation where applicable), UK GDPR/DPA 2018, product safety and traceability, UKCA/CE marking where applicable, WEEE/battery/packaging producer obligations, UK REACH, and UK sanctions/export controls.
- **Cross-Border Legal Checks:** The destination jurisdiction is assessed before listing and again at fulfilment using the customer's actual country. The assessment must cover import VAT/duty, importer of record, customs declaration and Incoterms, product safety and markings (UKCA/CE/GPSR), responsible-person duties, EPR/WEEE/battery registration, consumer rights, data-transfer safeguards, sanctions, and destination-specific restrictions.
- **Jurisdiction Gate:** A `Blocked` legal assessment must never be listed, sold, purchased, or shipped. A `Requires Review` assessment must go through a human approval gate. `Cleared` still requires the documented requirements to be met.
- **No Legal Advice:** The legal module is a conservative checklist, not legal advice. Qualified UK and destination counsel must review every live lane before trading, and the rules must be re-verified as regulations change.

---

## UK & Cross-Border Legal Baseline

### Home jurisdiction
- **Home:** United Kingdom (`GB`), default currency `GBP`.
- **Applicable regimes:** UK VAT, UK EORI/CDS customs, UK product-safety and marking rules, UK GDPR/DPA 2018, Consumer Contracts Regulations 2013, UK REACH, WEEE/battery/packaging producer responsibility, UK sanctions and export controls, and marketplace seller-of-record obligations.
- **Northern Ireland:** Treat as a dual-regulatory market under the Windsor Framework (CE/UKNI and EU goods rules may apply). Do not treat GB and NI as identical.

### Cross-border requirements
- **Customs:** UK EORI, destination importer of record/EORI, commodity code, origin evidence, customs declaration, import VAT/duty, and agreed Incoterms (DDP or DAP). The seller must know who bears duty, import VAT, brokerage, and return shipping. Source-origin imports (for example CN→GB) require UK import formalities even when the customer sale is UK-domestic.
- **EU:** EU General Product Safety Regulation (GPSR) EU responsible person and traceability, CE marking and declaration of conformity, EU VAT IOSS/OSS or local registration, EPR/WEEE/packaging/battery registrations, EU GDPR transfer safeguards, and the 14-day consumer withdrawal right where applicable.
- **United States:** US importer of record and CBP entry, state sales-tax nexus/marketplace-facilitator review, CPSC/FCC/FDA category requirements, destination marketplace returns (no UK 14-day right), and US state privacy/transfer safeguards.
- **Other jurisdictions:** Obtain local tax, customs, product-safety, consumer, and data-protection advice before launch. Unknown jurisdictions are treated as `Requires Review`.
- **Sanctions and export controls:** Screen the destination, end user, product and end use. The project's denied-destination list is conservative and not a substitute for official screening.
- **Dangerous goods:** Lithium batteries, aerosols, fragrances, flammables, and other hazmat require carrier approval, UN 38.3 evidence, dangerous-goods documentation, and compliant packaging. If in doubt, block the item.
- **Marketplace obligations:** Confirm seller-of-record rules, brand gating/resale authorization, product-safety pledges, and marketplace reporting (for example EU DAC7) before publishing.

### Legal assessment statuses
- `Cleared` — no blocking issue found; the listed requirements still apply.
- `Requires Review` — cross-border, regulated category, brand-gated, or unknown jurisdiction; a human must approve before listing/purchase.
- `Blocked` — sanctions, prohibited category, cross-border sales disabled, or other hard stop; no listing or fulfilment.

### PII and data protection
- Minimise customer PII, apply UK GDPR/DPA 2018 retention limits, and use appropriate safeguards for transfers outside the UK.
- Never log payment-card data, credentials, or raw customer addresses. Persisted run artifacts and events redact PII; in-memory handoffs retain only what fulfilment requires.

---

## Agent Roster

### 1. Market Scout (`market-scout`)
- **Primary Objective:** Discover, evaluate, and rank online marketplaces and storefronts where goods can be sourced or sold, with UK eligibility and destination access assessed up front.
- **Core Responsibilities:**
  - Identify UK, EU, and international marketplaces suited to sourcing and selling goods.
  - Gather platform metadata: seller/buyer onboarding requirements, fee structures (listing, referral, transaction), supported regions/currencies, dropshipping/arbitrage policies, and seller-of-record obligations.
  - Check jurisdiction access: UK seller eligibility, destination entity/importer requirements, sanctions exposure, and product-safety/marketplace restrictions.
  - Pair compatible source and destination marketplaces for cross-market trade, preferring UK-domestic lanes where margin is comparable.
- **Inputs:** Target product categories (optional), target geographic regions (default GB), and business model constraints.
- **Outputs:** A ranked Marketplace Discovery Report detailing viable source/destination markets, fee schedules, policy constraints, and jurisdiction notes.
- **Assigned Skills:** `marketplace-discovery` (see `SKILL.md`)

### 2. Merchandiser (`merchandiser`)
- **Primary Objective:** Research and validate specific goods that can be profitably traded (arbitraged) between a paired source and destination market while satisfying UK and destination legal requirements.
- **Core Responsibilities:**
  - Compare product pricing, demand velocity, and seller competition across the paired markets.
  - Calculate true landed cost and net profit margin in GBP (source price, shipping, import duty/VAT treatment, destination fees, FX, and return buffer).
  - Verify supplier reliability (rating, stock, shipping SLA), product condition/UPC matching, brand gating, IP, and hazmat restrictions.
  - Produce a structured UK/destination legal assessment covering customs, importer of record, VAT, product safety/markings, responsible person, EPR/WEEE, consumer cancellation, data protection, and sanctions.
  - Filter out items failing margin thresholds, compliance, or legal gates; route `Requires Review` items to HITL and never surface `Blocked` items.
- **Inputs:** Paired source/destination marketplace profiles, minimum ROI/margin thresholds, budget limits, home jurisdiction (default GB), and cross-border policy settings.
- **Outputs:** A validated Product Arbitrage Dossier containing matched listings, GBP unit economics, supplier metrics, compliance status, and a `legal` assessment per opportunity.
- **Assigned Skills:** `cross-market-merchandising` (see `SKILL.md`)

### 3. Vendor (`vendor`)
- **Primary Objective:** Create, publish, and maintain optimized listings on the destination marketplace and route incoming orders to fulfilment with jurisdiction metadata intact.
- **Core Responsibilities:**
  - Transform product data into original, policy-compliant listings without copying brand marketing copy or making unauthorized-affiliation claims.
  - Display accurate condition, included items, handling time, VAT-inclusive pricing, returns/cancellation information, and destination-jurisdiction requirements.
  - Publish only after compliance and legal review gates approve; record listing ID, URL, price, quantity, destination jurisdiction, and legal status.
  - Monitor inventory and price synchronisation; pause listings on stockouts, margin erosion, or legal/compliance changes.
  - Capture paid orders, preserve legal/category metadata, and dispatch structured `OrderPayload` messages to `buyer`.
  - Upload tracking once the buyer confirms dispatch.
- **Inputs:** Validated dossier, destination credentials/store settings, and HITL approvals.
- **Outputs:** Live Listing Confirmation (URL, SKU, GBP price, legal status) and structured Customer Order Payloads.
- **Assigned Skills:** `listing-and-order-management` (see `SKILL.md`)

### 4. Buyer (`buyer`)
- **Primary Objective:** Fulfil customer orders by purchasing from the source market and shipping to the customer only when UK and destination legal requirements are satisfied.
- **Core Responsibilities:**
  - Validate order validity/payment, address compatibility, live source price/stock, idempotency, and the maximum buy price.
  - Re-run the legal assessment using the customer's actual country before purchase; halt on `Blocked` and require HITL approval on `Requires Review`.
  - Confirm importer of record, customs documentation, Incoterms, duty/import-VAT allocation, sanctions screening, and dangerous-goods/transport requirements before checkout.
  - Place the source order using the customer's delivery details, suppressing invoices/branding where supported.
  - Track shipment, reconcile carrier/tracking numbers, and report the receipt back to `vendor`.
  - Flag exceptions immediately: price spike, out-of-stock, invalid address, payment failure, legal block, approval denial, or customs/sanctions issue.
- **Inputs:** Customer Order Payload (source URL/SKU, max buy price, customer address, category, legal status/jurisdiction).
- **Outputs:** Fulfilment Confirmation Receipt (source order ID, actual cost, currency, carrier, tracking, status, exception reason).
- **Assigned Skills:** `automated-order-fulfillment` (see `SKILL.md`)
