# merchant-agent

Autonomous multi-agent e-commerce and cross-market arbitrage — implemented as a
**UK-centred**, deterministic, fully offline **simulation first** pipeline with
strict JSON handoffs, margin protection, compliance gates, UK/cross-border legal
assessments, human-in-the-loop approvals, and idempotent fulfillment. The agents
run as a CLI, as an HTTP API, or 24/7 in Kubernetes via the included Helm chart,
with optional OpenRouter-backed listing copy. Live mode is a gated rollout path:
the default remains simulation, while a plugin adapter, verified market profiles,
marketplace credentials and the Helm secret wiring are ready to enable.

The specification lives in [`AGENTS.md`](AGENTS.md) (agent roster and global
rules) and [`SKILL.md`](SKILL.md) (workflow and output schemas). This repository
implements that specification:

```
[1. Market Scout] ──(Viable Markets)──▶ [2. Merchandiser] ──(Arbitrage Opportunities)──▶ [3. Vendor] ──(Active Listings & Orders)──▶ [4. Buyer]
```

> **Simulation notice:** every marketplace record shipped with this project is
> fictional. Marketplace URLs use the reserved `.invalid` TLD, fee schedules are
> illustrative, and **no real orders are placed**. Live mode deliberately fails
> until real adapters and credentials are implemented.

---

## Quickstart

Requires Python 3.11+ (tested on 3.14).

```bash
# from the repository root
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# If build tooling cannot be installed (offline environment), skip the install
# and run commands from the repository root instead.

# run a 3-order end-to-end simulation
merchant-agent run --seed 7 --orders 3

# or without installing
python -m merchant_agent run --seed 7 --orders 3
```

The run prints a summary and writes a self-contained artifact directory:

```
var/merchant-agent/runs/sim-20261207T104625-a1b2c3-s7/
├── run.json            # complete structured RunReport
├── discovery.json      # Marketplace Discovery Report
├── dossier.json        # Product Arbitrage Dossier
├── listings.json       # live listings
├── orders.json         # customer order payloads
├── receipts.json       # fulfillment receipts
├── sync_events.json    # price/stock sync decisions
├── approvals.json      # HITL approval decisions
├── events.json         # structured event log (PII redacted)
└── summary.md          # human-readable run summary
```

Run `merchant-agent --help` for every command.

### Run the HTTP API locally

```bash
# deterministic scheduler disabled by default
merchant-agent-api
# http://127.0.0.1:8080/docs

# autonomous 24/7 loop: full pipeline every 15 minutes
MERCHANT_AGENT_SCHEDULER_ENABLED=true merchant-agent-api
```

### Example

```bash
$ merchant-agent run --seed 5 --orders 2
╭─────────────────────────────── merchant-agent ───────────────────────────────╮
│ Run: sim-20261207T104625-a1b2c3-s5                                           │
│ Pair: eBay UK -> OnBuy                                                       │
│ Scenario: happy (seed 5)                                                     │
╰──────────────────────────────────────────────────────────────────────────────╯
...
Revenue £184.98 | Source cost £97.50 | Contribution £87.48 | Avg ROI 35.7%
Simulation mode: all marketplace data is fictional. No real orders were placed.
```

---

## How it works

| Stage | Agent | Responsibility | Handoff |
| --- | --- | --- | --- |
| 1 | `market-scout` | Ranks marketplaces by fee drag, drop-shipping policy, region/currency overlap, delivery speed, and origin overlap; proposes source→destination pairs. | `DiscoveryReport` |
| 2 | `merchandiser` | Matches source offers to destination benchmarks by exact UPC/SKU, vets suppliers, checks compliance, and computes landed cost/net profit/ROI. | `ArbitrageDossier` |
| 3 | `vendor` | Rewrites listing copy, prices for margin, publishes (or blocks) listings, syncs source price/stock, captures orders, uploads tracking. | `Listing`, `OrderPayload`, `VendorEvent` |
| 4 | `buyer` | Re-validates live price/stock, enforces `max_buy_price`, checks idempotency, executes the source purchase, and reconciles tracking. | `FulfillmentReceipt` |

Agents are deterministic domain services; no LLM is required to run the
pipeline. The copywriting layer is swappable with an LLM-backed implementation
using the same `listing_copy` contract.

### What the simulation contains

`merchant_agent/data/simulation/world.json` defines:

- **11 marketplaces** (eBay UK, AliExpress and Temu as sources — including
  Chinese source markets; Amazon UK/EU, OnBuy, Etsy, StockX, Reverb, Mercado
  Libre, Rakuten, Allegro as destinations/both).
- **12 products** with per-market offers, seller ratings, stock, transit times,
  origin countries, duty rates, brand-gating flags, and prohibited-item flags.
- **Destination demand benchmarks** with price, monthly sales, and competition.
- **4 fictional customer addresses** used only for simulated orders.

Chinese cross-border sourcing through AliExpress and Temu is supported; imports
are assessed for customs, origin, product safety and destination compliance.
The top-ranked pair in the simulation is **eBay UK → OnBuy** because the
combined policy/fee/delivery/origin score is highest. Prices and unit economics
are denominated in **GBP**. Dossiers surface the residual source-policy risk
(seller-of-record review for retail drop-shipping) alongside brand gating,
destination policy, and the structured UK/cross-border legal assessment. See
`discovery.json` for the explainable rationale.

### Simulation scenarios

```bash
merchant-agent run --scenario happy        # normal flow
merchant-agent run --scenario price_spike  # source price triples before purchase
merchant-agent run --scenario stockout     # source inventory drops to zero
```

`price_spike` and `stockout` exercise the buyer's hard stops:
`EXCEPTION_HALTED` receipts with reason `PRICE_SPIKE` or `OUT_OF_STOCK`, no
purchase, and an `ORDER_EXCEPTION` event.

---

## CLI reference

| Command | Purpose |
| --- | --- |
| `merchant-agent run` | Full Scout → Merchandiser → Vendor → Buyer simulation, writes artifacts. |
| `merchant-agent scout` | Print the ranked marketplace discovery report. |
| `merchant-agent merchandise` | Build a dossier for one pair (`--pair ebay>walmart`). |
| `merchant-agent config` | Show effective configuration (including env overrides). |
| `merchant-agent version` | Print the version. |

Useful options:

```bash
--seed 7                  # deterministic simulation seed
--orders 3                # number of simulated customer orders
--scenario happy          # happy | price_spike | stockout
--region GB --region DE   # repeatable region filter
--category electronics    # repeatable category filter
--output ./my-run         # artifact directory
--state-dir ./state       # durable state / idempotency log
--approval-policy queue   # auto | queue | deny
--approve                 # answer HITL prompts interactively (queue policy)
--json                    # machine-readable output on stdout
```

Examples:

```bash
merchant-agent scout --region GB --json
merchant-agent merchandise --pair ebay>walmart
merchant-agent run --seed 11 --orders 5 --approval-policy deny -o /tmp/run
```

In `deny` mode, expensive listings and listings needing compliance review are
blocked (`LISTING_BLOCKED`), while within-limit listings still publish.

---

## Structured handoffs

All contracts are pydantic models in
[`merchant_agent/schemas.py`](merchant_agent/schemas.py) with
`extra="forbid"`. They mirror the JSON schemas in `SKILL.md` and add fields the
runtime needs.

| Spec schema | Implementation |
| --- | --- |
| Marketplace Discovery Report | `DiscoveryReport`, `RecommendedMarket`, `MarketPair` |
| Product Arbitrage Dossier | `ArbitrageDossier`, `Opportunity`, `Rejection`, `UnitEconomics`, `LegalAssessment` |
| Listing / Order event | `Listing`, `OrderPayload`, `VendorEvent` |
| Fulfillment receipt | `FulfillmentReceipt`, `SourceOrderDetails`, `TrackingInfo` |
| Cross-cutting | `ApprovalDecision`, `SyncEvent`, `RunReport`, `RunMetrics` |

Artifacts are written through `jsonio.py`, which keeps money as exact `Decimal`
internally and serializes amounts as JSON numbers at four decimal places.

### Unit economics

The merchandiser implements the `SKILL.md` formula literally:

```
Net Profit = P_dest - (P_src + S_src + F_dest + T_fees + B_risk)
```

with the cost stack split into:

- source item price + source shipping
- import duty (only cross-border; flat rate per product)
- destination VAT/tax (destination rate on the landed base)
- FX spread (when source and destination currencies differ)
- destination commission + listing fee
- payment processing (proportional + fixed)
- return/refund buffer (default 3% of sale price)

`total_landed_cost` is the source-side cost; `total_cost_of_sale` adds
destination fees and the risk buffer and is the ROI denominator.

The vendor's minimum viable price is derived by inverting the fee model:

```
required_price = (landed_cost + fixed_fees + min_net_profit) / (1 - commission - payment - risk_buffer)
```

A listing is rejected if it cannot hit the minimum margin within
`max_price_premium` of the destination benchmark price.

### Margin protection

- Listings store `max_buy_price`, derived from the source cost basis plus a
  configurable 5% tolerance.
- The buyer re-quotes the source immediately before checkout.
- If `live_total > max_buy_price`, the purchase is halted (`PRICE_SPIKE`);
  margin is never knowingly eroded.
- `vendor.sync_listings()` pauses a listing on stock depth below threshold,
  source cost above the protected ceiling, or a required price above the
  competitive cap.

---

## Human-in-the-loop (HITL) gates

Financial actions above configured limits can require approval:

| Setting | Default | Effect |
| --- | --- | --- |
| `approval_policy` | `auto` | `auto` approves above-limit actions but logs them; `queue` asks an approver callback; `deny` fails closed. |
| `auto_publish_limit` | 250 | Publishing above this value requires approval. |
| `auto_purchase_limit` | 200 | Purchases above this value require approval. |

Compliance-review listings always require an explicit decision, regardless of
price. Every decision is emitted as `APPROVAL_REQUIRED` / `APPROVAL_DECIDED` and
persisted to `approvals.json`. The CLI's `--approve` flag wires an interactive
prompt for queue mode.

---

## Idempotency and PII

- Purchases are keyed by `destination_order_id` in `state/purchases.json`. A
  retry returns the stored receipt with `idempotent_replay: true`; it never
  double-purchases.
- State writes are atomic (temp file + rename).
- The event log redacts customer names, address lines, postal codes, phone
  numbers, emails, card data, and tokens before writing. Only city/region/country
  remain for operational context.
- Persisted run artifacts (`run.json`, `orders.json`, `events.json`) are
  redacted the same way. The in-memory order payload keeps the address only
  long enough for fulfillment.
- No payment credentials are stored or logged anywhere.

---

## UK legal baseline and cross-border trading

`merchant-agent` assumes a UK-established seller with **GB** as its home
jurisdiction and **GBP** as its reporting currency. Orders may be placed in other
jurisdictions, but cross-border trade is a gated process rather than a default.

Every opportunity receives a structured `LegalAssessment` from
[`merchant_agent/legal.py`](merchant_agent/legal.py). The same assessment is
preserved on the listing and order, and the buyer re-runs it using the customer's
actual country before purchasing.

| Legal status | Behaviour |
| --- | --- |
| `Cleared` | Publish/purchase, retaining evidence for the listed requirements. |
| `Requires Review` | Cross-border, regulated category, brand-gated, or unknown jurisdiction. Listing and purchase pass through the HITL gate with the requirement list attached. |
| `Blocked` | Sanctions, prohibited category, cross-border disabled, or another hard stop. The item is never listed, sold, purchased, or shipped. |

The UK baseline covers:

- UK VAT treatment, VAT-inclusive consumer pricing, and input-VAT recovery where eligible
- UK EORI/CDS customs, commodity codes, origin, import VAT/duty, and DDP/DAP terms
- Source-origin import formalities (for example CN→GB) even when the sale itself is UK-domestic
- Consumer Contracts Regulations 2013 (14-day distance-selling cancellation where applicable)
- General Product Safety Regulations, traceability, UKCA/CE marking, and responsible-person duties
- WEEE, battery and packaging producer responsibility; UK REACH
- UK GDPR/DPA 2018, minimisation, retention, and transfer safeguards
- UK sanctions, export controls, dangerous-goods rules, and marketplace seller-of-record obligations

Destination-specific checks include:

- **EU/EEA:** GPSR EU responsible person, CE/declaration of conformity, IOSS/OSS,
  EPR/WEEE/packaging/battery registration, GDPR transfer safeguards, 14-day withdrawal
- **US:** US importer of record/CBP entry, state sales-tax nexus, CPSC/FCC/FDA,
  destination returns, and US state privacy/transfer safeguards
- **Northern Ireland:** Windsor Framework dual-regulatory treatment (CE/UKNI)
- **Other jurisdictions:** local counsel and tax/customs/product-safety advice;
  unknown jurisdictions default to `Requires Review`

Controls:

```bash
MERCHANT_AGENT_HOME_JURISDICTION=GB
MERCHANT_AGENT_LEGAL_CHECKS_ENABLED=true
MERCHANT_AGENT_ALLOW_CROSS_BORDER_SALES=true
MERCHANT_AGENT_LEGAL_REVIEW_REQUIRED=true   # force HITL approval on cross-border/regulated orders
```

Set `MERCHANT_AGENT_ALLOW_CROSS_BORDER_SALES=false` to restrict sales to GB.
`LEGAL_BLOCKED` is returned as a buyer exception without placing an order.

Unit economics excludes VAT as a cost by default because UK consumer prices are
normally VAT-inclusive and VAT is accounted for at filing. The simulation fixture
sets destination `vat_rate` to zero for this reason; a live deployment must model
the actual VAT and customs position with its accountant.

> **Not legal advice.** This checklist is a guardrail, not a legal opinion.
> Qualified UK and destination counsel must validate every live lane, and the
> rules must be re-verified as regulations change.

---

## HTTP API

`merchant-agent-api` starts a FastAPI service that exposes every agent and the
full pipeline. Interactive documentation is available at `/docs`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/healthz` | Liveness probe. |
| `GET` | `/readyz` | Readiness probe (writes a marker to the state volume). |
| `GET` | `/api/v1/status` | Mode, scheduler state, listing count, last run. |
| `GET` | `/api/v1/agents` | Agent catalog and endpoint list. |
| `POST` | `/api/v1/agents/market-scout/discover` | Rank markets and pairs. |
| `POST` | `/api/v1/agents/merchandiser/dossier` | Build a dossier for one pair. |
| `POST` | `/api/v1/agents/vendor/publish` | Publish listings for a pair. |
| `GET` | `/api/v1/listings` | Published listings from durable state. |
| `POST` | `/api/v1/agents/vendor/order` | Capture a customer order. |
| `POST` | `/api/v1/agents/buyer/fulfill` | Purchase the source item and return tracking. |
| `POST` | `/api/v1/pipeline/run` | Run Scout → Merchandiser → Vendor → Buyer. |
| `GET` | `/api/v1/runs/latest` | Latest completed run (from the artifacts directory). |
| `GET` | `/api/v1/dashboard` | Single polling snapshot for an operational dashboard. |
| `GET` | `/api/v1/dashboard/runs` | Recent run summaries (`limit`). |
| `GET` | `/api/v1/dashboard/runs/{run_id}` | Full run report. |
| `GET` | `/api/v1/dashboard/events` | Redacted event feed (`run_id`, `limit`, `since`). |
| `GET` | `/api/v1/dashboard/legal` | Legal status counts and per-opportunity requirements. |
| `GET` | `/api/v1/dashboard/listings` | Published listings. |
| `GET` | `/api/v1/dashboard/orders` | Orders from the latest run (PII-redacted). |
| `GET` | `/api/v1/dashboard/receipts` | Fulfillment receipts from the latest run. |
| `GET` | `/api/v1/dashboard/stream` | Server-Sent Events stream of dashboard snapshots. |

All pipeline operations are serialized through a single asyncio lock. Set
`MERCHANT_AGENT_API_TOKEN` to require `Authorization: Bearer <token>` on
`/api/v1/*` paths; health probes and `/docs` remain public. CORS origins are
configurable through `MERCHANT_AGENT_API_CORS_ORIGINS` (JSON list).

Example:

```bash
curl -s localhost:8080/api/v1/agents/market-scout/discover \
  -H 'Content-Type: application/json' \
  -d '{"regions":["GB"]}'
```

### Dashboard UI and API

A browser dashboard is served at **`/dashboard`**, with per-run detail pages at
**`/dashboard/runs/{run_id}`**. It polls the dashboard REST endpoints every ten
seconds (toggle **Live**) and requires an API token only when
`MERCHANT_AGENT_API_TOKEN` is configured; enter it using the **API token** button.

```text
/dashboard                 Overview: runtime, metrics, latest run, legal, runs,
                           listings, approvals, exceptions, event feed
/dashboard/runs/{run_id}   Detail: opportunities, legal requirements, rejections,
                           orders/receipts, sync decisions, event audit
```

The dashboard endpoints are read-only projections over the current runtime,
durable state, and run artifacts. They are modelled on the operational endpoints
in `kube-trader` and are safe to poll from a separate dashboard process.

```bash
# one snapshot: scheduler, marketplaces, listings, latest run, legal, events
curl -s localhost:8080/api/v1/dashboard | jq .

# recent runs and one full run
curl -s 'localhost:8080/api/v1/dashboard/runs?limit=10' | jq .
curl -s localhost:8080/api/v1/dashboard/runs/<run_id> | jq .

# event feed
curl -s 'localhost:8080/api/v1/dashboard/events?run_id=<run_id>&limit=200' | jq .

# live stream (SSE); each event contains the same snapshot as /dashboard
curl -N --max-time 30 localhost:8080/api/v1/dashboard/stream
```

The snapshot includes:

- service/mode/version, UK home jurisdiction and currency
- scheduler state (including the live-mode note) and configured marketplaces
- listing counts and the ten most recent listings
- latest run metrics, pair, legal status counts, orders and receipts
- approval/denial counts, purchase count, exceptions and recent redacted events

Orders in dashboard responses are PII-redacted. When `MERCHANT_AGENT_API_TOKEN`
is set, dashboard endpoints require the same bearer token; `EventSource` clients
should use `fetch` streaming or a backend proxy so they can send the header.
Set `?once=true` on the stream for a single frame useful in smoke tests.

## OpenRouter listing copy

Listing copy uses the deterministic template by default. To generate original
copy with OpenRouter instead:

```bash
export OPENROUTER_API_KEY=sk-or-v1-...
export MERCHANT_AGENT_COPYWRITER_BACKEND=openrouter
export MERCHANT_AGENT_OPENROUTER_MODEL=deepseek/deepseek-v4.1-flash-1017

merchant-agent run --seed 7 --orders 3
```

The OpenRouter client calls the OpenAI-compatible
`/chat/completions` endpoint with `HTTP-Referer` and `X-Title` attribution
headers, requests strict JSON, enforces a 140-character title, and appends an
independent-resale disclosure if the model omits it. If the provider is down,
rate-limits, returns malformed JSON, or the key is missing, the vendor logs
`COPYWRITER_FALLBACK` and uses the offline template so fulfillment can continue.
API keys are never logged or written to artifacts.

| Variable | Default | Description |
| --- | --- | --- |
| `MERCHANT_AGENT_COPYWRITER_BACKEND` | `template` | `template` or `openrouter`. |
| `OPENROUTER_API_KEY` | unset | OpenRouter key (also accepted as `MERCHANT_AGENT_OPENROUTER_API_KEY`). |
| `MERCHANT_AGENT_OPENROUTER_MODEL` | `deepseek/deepseek-v4.1-flash-1017` | Model slug. |
| `MERCHANT_AGENT_OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | API base URL. |
| `MERCHANT_AGENT_OPENROUTER_MAX_TOKENS` | `800` | Completion budget. |
| `MERCHANT_AGENT_OPENROUTER_TEMPERATURE` | `0.4` | Sampling temperature. |
| `MERCHANT_AGENT_OPENROUTER_TIMEOUT_SECONDS` | `30` | HTTP timeout. |
| `MERCHANT_AGENT_OPENROUTER_APP_NAME` | `merchant-agent` | Sent as `X-Title`. |
| `MERCHANT_AGENT_OPENROUTER_SITE_URL` | repository URL | Sent as `HTTP-Referer`. |

### OpenRouter with Helm

Create a runtime Secret and point the chart at it; the chart never templates
secrets into the release:

```bash
kubectl -n merchant-agent create secret generic merchant-agent-openrouter \
  --from-literal=OPENROUTER_API_KEY="sk-or-v1-..."

helm upgrade --install merchant-agent ./helm/merchant-agent \
  --namespace merchant-agent \
  --set secrets.existingSecret=merchant-agent-secrets \
  --set config.copywriterBackend=openrouter \
  --set openrouter.existingSecret=merchant-agent-openrouter
```

`config.copywriterBackend=openrouter` is forwarded verbatim as
`MERCHANT_AGENT_COPYWRITER_BACKEND=openrouter` and injects the key only into
the pod. The chart refuses to render without a
Secret. You can also put `OPENROUTER_API_KEY` in the same
`secrets.existingSecret` used for `MERCHANT_AGENT_API_TOKEN` and omit
`openrouter.existingSecret`. Tune the model and limits with
`openrouter.model`, `openrouter.maxTokens`, `openrouter.temperature`,
`openrouter.timeoutSeconds`, `openrouter.baseUrl`, `openrouter.appName` and
`openrouter.siteUrl`.

## Kubernetes deployment (24/7)

The repository ships a multi-stage `Dockerfile` and a Helm chart at
`helm/merchant-agent`. One Deployment runs the API process with the scheduler
enabled, so the full pipeline runs continuously on an interval. A Service,
optional Ingress, probes, a ReadWriteOnce PVC, and a ServiceAccount are included.
The four agents share one process because their handoffs and JSON state are
synchronous and single-writer; the API still exposes a separate endpoint for
each agent.

```bash
# 1. Build/publish the image (CI also publishes to Docker Hub)
docker build -t nadeembhatti/merchant-agent:dev .

# 2. Populate .env with credentials (copy .env.example), then create the Secret
cp .env.example .env
# set only runtime credentials: MERCHANT_AGENT_API_TOKEN and OPENROUTER_API_KEY
./create-k8s-secret.sh --namespace merchant-agent --secret-name merchant-agent-secrets

# live mode only: mount the verified profiles template (replace values first)
kubectl -n merchant-agent create configmap merchant-agent-market-profiles \
  --from-file=market_profiles.json=config/market_profiles.json

# 3. Install
helm upgrade --install merchant-agent ./helm/merchant-agent \
  --namespace merchant-agent --create-namespace \
  --set secrets.existingSecret=merchant-agent-secrets \
  --set config.copywriterBackend=openrouter \
  --set config.scheduler.intervalSeconds=900

# 4. Reach the agents
# 8080 is often already used by a local API; use 18080 locally
kubectl -n merchant-agent port-forward svc/merchant-agent 18080:80
curl -s localhost:18080/api/v1/status
```

Important chart behaviour:

- `replicaCount` is enforced as `1`; the JSON state/idempotency log has a single
  writer and the PVC is `ReadWriteOnce`. The Deployment uses `Recreate`.
- `config.scheduler.enabled=true` runs the pipeline every
  `config.scheduler.intervalSeconds` (default 15 minutes) after
  `initialDelaySeconds`.
- `persistence.enabled=true` keeps listings, purchases, and run artifacts across
  pod restarts. It defaults to **5Gi on the `local-path` storage class**, using
  the same external-SSD-backed Rancher Desktop volume as TradingAgents and
  kube-trader. This matches the existing claim and avoids an unsupported resize.
  Size it up only with a planned PVC migration, or bind a specific PV with
  `persistence.volumeName`.
- `config.homeJurisdiction=GB` and the `config.legal*` values enable the UK
  baseline. Cross-border/regulated orders require HITL approval.
- `config.mode=live` requires `config.liveAdapters`, `config.marketProfilesFile`
  (mounted via `extraVolumes`/`extraVolumeMounts`) and `secrets.existingSecret`.
  Live mode skips the simulation scheduler; the chart fails to render without
  these settings.
- `config.copywriterBackend=openrouter` switches copy generation to OpenRouter
  and requires a Secret containing `OPENROUTER_API_KEY`. The chart fails to
  render without a secret rather than silently losing the key. The default is
  `template`, so Helm never infers the backend from an unrelated flag.
- `secrets.existingSecret` may also contain `MERCHANT_AGENT_API_TOKEN`; when
  present the API requires bearer authentication.
- `ingress.enabled=true` exposes the Service through your ingress controller.
- Liveness/readiness/startup probes hit `/healthz` and `/readyz`; the container
  runs as UID 1000 with a read-only root filesystem and a `/tmp` emptyDir.

Useful values:

```bash
helm show values ./helm/merchant-agent

# API only, scheduler off
helm upgrade --install merchant-agent ./helm/merchant-agent \
  --set config.scheduler.enabled=false

# Ephemeral state for a demo
helm upgrade --install merchant-agent ./helm/merchant-agent \
  --set persistence.enabled=false

# Reuse the existing TradingAgents/kube-trader SSD-backed volume convention
kubectl -n merchant-agent get pvc
```

### Rancher Desktop / minione-rancher storage

The local cluster uses Rancher Desktop’s `local-path` provisioner. Its volume
directory is backed by the external SSD used for the other workloads. The chart
requests `5Gi` and explicitly selects `local-path`; this matches the existing
claim and leaves the rest of the SSD available to TradingAgents, kube-trader and
other data.

Check the backing class and claim:

```bash
kubectl get storageclass local-path
kubectl -n merchant-agent get pvc merchant-agent-data
```

If you need more space, plan a PVC migration rather than an in-place resize:
`local-path` does not support expansion in this cluster. Create a new PVC, copy
the data, and switch `persistence.existingClaim` or `persistence.volumeName`.

> A `local-path` PVC cannot be resized in place when expansion is unsupported.
> The existing 5Gi `merchant-agent-data` claim must be recreated or migrated if
> you are changing an already-deployed release.

### Generating the Kubernetes Secret

[`create-k8s-secret.sh`](create-k8s-secret.sh) mirrors the TradingAgents helper.
It copies only selected **runtime** credentials from `.env` into an env-file Secret;
all non-secret configuration stays in Helm values.

```bash
cp .env.example .env
# edit .env: MERCHANT_AGENT_API_TOKEN, OPENROUTER_API_KEY
./create-k8s-secret.sh
# or:
./create-k8s-secret.sh --context kind-dev --namespace merchant-agent \
  --secret-name merchant-agent-secrets --env-file .env.production
```

Recognised keys:

- `MERCHANT_AGENT_API_TOKEN` (or `API_TOKEN`) – optional API bearer token
- `OPENROUTER_API_KEY` (or `MERCHANT_AGENT_OPENROUTER_API_KEY`) – OpenRouter key
- `EBAY_*`, `AMAZON_*`, `ALIEXPRESS_*`, `TEMU_*`, `ONBUY_*`, `ETSY_*`, `STOCKX_*`,
  `REVERB_*`, `MERCADOLIBRE_*`, `RAKUTEN_*`, `ALLEGRO_*` – live adapter
  credentials when that adapter is enabled

`${OTHER_KEY}` indirection is supported for an earlier key in the file. Values
must be unquoted. The script creates/updates the namespace and applies the
Secret idempotently. The chart never templates Secrets; use this script,
Sealed Secrets, External Secrets, or your platform's secret manager.

Docker Hub and GitHub tokens are **not** runtime credentials. They are GitHub
repository secrets consumed by Actions and are never accepted by this script,
written to `.env`, or stored in the Kubernetes Secret.

## Live marketplace rollout

Simulation remains the default. The live path is deliberately explicit: concrete
adapter subclasses are included for every marketplace, but their platform API
request/response methods must be completed against current official docs before
live mode will trade. Live mode will not start until you provide implemented
methods, verified market profiles and credentials.

### What is already wired

- One adapter list: `MERCHANT_AGENT_LIVE_ADAPTERS` selects built-in classes from `live_adapters.py`; no module-path mapping
- A verified `market_profiles_file` requirement (profiles must set `data_source: live`)
- Per-marketplace credential settings and `.env` key names
- `MarketplaceAdapter` hooks for:
  `offers`, `benchmarks`, `quote`, `purchase`, `tracking`, `publish_listing`,
  `update_listing`, `upload_tracking`, and `poll_orders`
- Vendor publishes/syncs/tracking through those hooks
- Buyer legal re-check, idempotency and `max_buy_price` guards remain active
- A live order poller feeds marketplace orders through the idempotent buyer/
  vendor flow
- Helm secret wiring and a `live mode` render guard requiring adapters, profiles
  and an existing Secret
- Live mode skips the simulation scheduler; the full-pipeline endpoint returns
  `409`
- One configuration list (`MERCHANT_AGENT_LIVE_ADAPTERS`), a full profile template
  at `config/market_profiles.json`, and an official API research manifest at
  `config/marketplace_api.json`

### 0. Official API research manifest

[`config/marketplace_api.json`](config/marketplace_api.json) records the official
developer documentation, base URL, authentication flow, endpoint paths and
required body/query fields for the core operations:

- `search_products`
- `publish_listing`
- `update_listing`
- `orders`
- `upload_tracking`

Each marketplace entry has a `verification` value:

| Status | Meaning |
| --- | --- |
| `official_docs` | Endpoint/auth/required-field metadata checked against public official docs. |
| `vendor_access_required` | API access is partner- or shop-gated; fields must be taken from the vendor-provided specification after approval. |
| `pending` | Official docs exist but the relevant seller/DS method has not yet been confirmed for this integration. |

The manifest is a research/config artifact, not a fabricated API client. Update it
and the adapter class together when the vendor publishes changes.

### 1. Complete the built-in adapter classes

Concrete classes for all eleven marketplaces are in
[`merchant_agent/adapters/live_adapters.py`](merchant_agent/adapters/live_adapters.py).
They already carry credential names and shared HTTP plumbing; complete the
platform methods there:

```python
class EbayAdapter(HttpLiveAdapter):
    slug = "ebay"
    credential_names = ("client_id", "client_secret", "refresh_token")

    def offers(self, category=None): ...
    def benchmarks(self, category=None): ...
    def quote(self, sku, quantity=1): ...
    def purchase(self, request): ...
    def tracking(self, source_order_id): ...
    def publish_listing(self, request): ...
    def update_listing(self, destination_listing_id, *, price, quantity, status): ...
    def upload_tracking(self, destination_order_id, tracking): ...
    def poll_orders(self, since=None): ...
```

Every value returned must come from the marketplace API. Do not fabricate
prices, stock, fees, endpoints, listing IDs or tracking numbers. If you add a
custom adapter, subclass `HttpLiveAdapter` and register it in
`LIVE_ADAPTER_REGISTRY`.

### 2. Provide verified market profiles

A complete template with all required attributes is at
[`config/market_profiles.json`](config/market_profiles.json). Replace its
illustrative fee/policy values with verified, dated data before enabling live
mode.

```json
{
  "markets": [
    {
      "slug": "ebay",
      "platform_name": "eBay UK",
      "role": "Source",
      "url": "https://www.ebay.co.uk",
      "fees": {
        "subscription": "verified",
        "listing_fee": 0,
        "commission_rate": 0.1325,
        "payment_processing_rate": 0.029,
        "payment_processing_fixed": 0.30
      },
      "supported_regions": ["GB"],
      "currencies": ["GBP"],
      "vat_rate": 0,
      "category_focus": ["electronics"],
      "dropshipping_policy_notes": "verified policy notes",
      "restricted_categories": ["batteries"],
      "data_source": "live"
    }
  ]
}
```

Mount the file at `MERCHANT_AGENT_MARKET_PROFILES_FILE`. In Helm use
`config.marketProfilesFile` plus `extraVolumes`/`extraVolumeMounts` (for example a
ConfigMap mounted at `/etc/merchant-agent`).

### 3. Configure credentials

The commented names below are in `.env.example`. Uncomment only the marketplace
you are enabling and add values; `create-k8s-secret.sh` copies them into the
Kubernetes Secret. CI/CD tokens remain GitHub repository secrets only.

| Marketplace | Credential env names |
| --- | --- |
| eBay | `EBAY_CLIENT_ID`, `EBAY_CLIENT_SECRET`, `EBAY_REFRESH_TOKEN` |
| Amazon SP-API | `AMAZON_LWA_CLIENT_ID`, `AMAZON_LWA_CLIENT_SECRET`, `AMAZON_REFRESH_TOKEN`, `AMAZON_SELLER_ID`, `AMAZON_AWS_ACCESS_KEY_ID`, `AMAZON_AWS_SECRET_ACCESS_KEY`, `AMAZON_AWS_REGION` |
| AliExpress | `ALIEXPRESS_APP_KEY`, `ALIEXPRESS_APP_SECRET`, `ALIEXPRESS_ACCESS_TOKEN` |
| Temu | `TEMU_APP_KEY`, `TEMU_APP_SECRET`, `TEMU_ACCESS_TOKEN` |
| OnBuy | `ONBUY_API_KEY`, `ONBUY_API_SECRET` |
| Etsy | `ETSY_KEYSTRING`, `ETSY_SHARED_SECRET`, `ETSY_REFRESH_TOKEN`, `ETSY_SHOP_ID` |
| StockX | `STOCKX_API_KEY`, `STOCKX_API_SECRET` |
| Reverb | `REVERB_ACCESS_TOKEN` |
| Mercado Libre | `MERCADOLIBRE_CLIENT_ID`, `MERCADOLIBRE_CLIENT_SECRET`, `MERCADOLIBRE_REFRESH_TOKEN` |
| Rakuten | `RAKUTEN_SERVICE_SECRET`, `RAKUTEN_LICENSE_KEY` |
| Allegro | `ALLEGRO_CLIENT_ID`, `ALLEGRO_CLIENT_SECRET`, `ALLEGRO_REFRESH_TOKEN` |

### 4. Enable live mode

```bash
MERCHANT_AGENT_MODE=live
MERCHANT_AGENT_LIVE_ADAPTERS=["ebay"]
MERCHANT_AGENT_MARKET_PROFILES_FILE=/etc/merchant-agent/market_profiles.json
```

With Helm:

```yaml
config:
  mode: live
  liveAdapters: ["ebay"]
  marketProfilesFile: /etc/merchant-agent/market_profiles.json
extraVolumes:
  - name: market-profiles
    configMap:
      name: merchant-agent-market-profiles
extraVolumeMounts:
  - name: market-profiles
    mountPath: /etc/merchant-agent
    readOnly: true
```

The chart refuses to render live mode without at least one adapter, a profiles
file and `secrets.existingSecret`. The built-in adapter classes are in the
image; only a custom adapter subclass needs an additional dependency or derived
image. The live poller is enabled by default (`config.poller.enabled`), with a
60-second interval and 60-minute initial lookback.

### 5. Roll out safely

- Start in the marketplace sandbox and with low HITL limits.
- Verify VAT/EORI/customs, UKCA/CE/GPSR, sanctions and data-protection evidence.
- Keep `legal_review_required=true` for cross-border/regulated orders.
- Monitor rate limits, token refresh failures, stock/price drift and idempotency.
- Keep the full simulation scheduler disabled in live mode; process real orders
  through the API/webhook handoff rather than generating simulated ones.

---

## GitHub Actions and releases

The workflows mirror the sibling `TradingAgents` automation:

| Workflow | Trigger | Purpose |
| --- | --- | --- |
| `ci.yml` | push / PR | Tests on Python 3.11–3.14 (including a non-UTC run), clean-install import smoke test, strict Ruff lint. |
| `validate-deploy.yml` | PRs touching Docker/Helm/workflows | `helm lint`, render defaults/openrouter/ingress variants, and build the image without pushing. |
| `docker-publish.yml` | push to `main` / manual | Build and push `DOCKERHUB_USERNAME/merchant-agent` (`latest` + `sha-*`), bump the chart image tag/version, and dispatch the Helm publish. |
| `helm-publish.yml` | chart changes / manual | Lint, package, and push the chart to `oci://registry-1.docker.io/<user>/merchant-agent`. |
| `release-assets.yml` | release / manual | Verify the package version matches the tag, build sdist/wheel, install the wheel in a clean venv, and attach assets. |

CI/CD credentials are **GitHub repository secrets**, not `.env` entries and not
Kubernetes Secrets. Set them under **Settings → Secrets and variables → Actions**
(or with `gh secret set`):

```bash
gh secret set DOCKERHUB_USERNAME
gh secret set DOCKERHUB_TOKEN
```

`GITHUB_TOKEN` is provided automatically by Actions for chart commits/dispatch
and release uploads; do not create or copy it. No secrets are needed for CI or
the simulation tests. Never put these CI/CD tokens in `.env`, Helm values, the
Kubernetes Secret, or logs.

---

## Configuration

All settings use the `MERCHANT_AGENT_` environment prefix and can also be set in
a `.env` file (see [`.env.example`](.env.example)).

| Variable | Default | Description |
| --- | --- | --- |
| `MERCHANT_AGENT_MODE` | `simulation` | `simulation` (default) or `live` (not configured). |
| `MERCHANT_AGENT_CURRENCY` | `GBP` | Reporting currency. |
| `MERCHANT_AGENT_HOME_JURISDICTION` | `GB` | UK home jurisdiction for legal assessments. |
| `MERCHANT_AGENT_LEGAL_CHECKS_ENABLED` | `true` | Enable the UK/cross-border legal checklist. |
| `MERCHANT_AGENT_ALLOW_CROSS_BORDER_SALES` | `true` | Allow non-GB destinations; each requires review. |
| `MERCHANT_AGENT_LEGAL_REVIEW_REQUIRED` | `true` | Force HITL approval for legal-review purchases. |
| `MERCHANT_AGENT_LIVE_ADAPTERS` | `[]` | JSON list of enabled live marketplace slugs. |
| `MERCHANT_AGENT_MARKET_PROFILES_FILE` | unset | Verified live market-profile JSON path. |
| `MERCHANT_AGENT_LIVE_HTTP_TIMEOUT_SECONDS` | `30` | Live adapter HTTP timeout. |
| `MERCHANT_AGENT_POLLER_ENABLED` | `true` | Enable the live order poller. |
| `MERCHANT_AGENT_POLLER_INTERVAL_SECONDS` | `60` | Poll interval. |
| `MERCHANT_AGENT_POLLER_INITIAL_DELAY_SECONDS` | `10` | Startup delay before polling. |
| `MERCHANT_AGENT_POLLER_LOOKBACK_MINUTES` | `60` | Initial order lookback window. |
| `MERCHANT_AGENT_MIN_ROI_PERCENTAGE` | `25` | Minimum ROI required by the merchandiser. |
| `MERCHANT_AGENT_MIN_NET_PROFIT` | `5` | Minimum net profit per unit. |
| `MERCHANT_AGENT_MIN_SELLER_RATING` | `95` | Minimum source seller rating. |
| `MERCHANT_AGENT_MIN_STOCK_DEPTH` | `5` | Minimum source stock depth. |
| `MERCHANT_AGENT_MAX_SOURCE_DELIVERY_DAYS` | `21` | Maximum source transit time. |
| `MERCHANT_AGENT_BUDGET_PER_ORDER` | `400` | Maximum source spend per unit. |
| `MERCHANT_AGENT_PURCHASES_ENABLED` | `true` | Global purchase kill switch. |
| `MERCHANT_AGENT_INITIAL_INVESTMENT_DAILY_LIMIT` | `7` | Daily initial-capital allowance. |
| `MERCHANT_AGENT_INITIAL_INVESTMENT_MONTHLY_LIMIT` | `50` | Monthly initial-capital allowance. |
| `MERCHANT_AGENT_REVENUE_DAILY_SPEND_PERCENTAGE` | `50` | Daily revenue percentage. |
| `MERCHANT_AGENT_REVENUE_MONTHLY_SPEND_PERCENTAGE` | `80` | Monthly revenue percentage. |
| `MERCHANT_AGENT_MAX_OPEN_EXPOSURE` | `2000` | Open exposure cap. |
| `MERCHANT_AGENT_MAX_DAILY_PURCHASES` | `50` | Daily purchase-count cap. |
| `MERCHANT_AGENT_EXPOSURE_WINDOW_DAYS` | `30` | Exposure window in days. |
| `MERCHANT_AGENT_MAX_PRICE_PREMIUM` | `0.15` | Maximum listing price over benchmark. |
| `MERCHANT_AGENT_RETURN_BUFFER_RATE` | `0.03` | Return/refund risk buffer. |
| `MERCHANT_AGENT_MAX_SOURCE_PRICE_INCREASE` | `0.05` | Tolerance used to derive `max_buy_price`. |
| `MERCHANT_AGENT_APPROVAL_POLICY` | `auto` | `auto`, `queue`, or `deny`. |
| `MERCHANT_AGENT_AUTO_PUBLISH_LIMIT` | `250` | Listing approval threshold. |
| `MERCHANT_AGENT_AUTO_PURCHASE_LIMIT` | `200` | Purchase approval threshold. |
| `MERCHANT_AGENT_MAX_MARKET_PAIRS` | `5` | Pairs returned by discovery. |
| `MERCHANT_AGENT_MAX_OPPORTUNITIES` | `25` | Dossier size cap. |
| `MERCHANT_AGENT_SIMULATION_SEED` | `0` | Deterministic seed. |
| `MERCHANT_AGENT_DATA_DIR` | `var/merchant-agent` | Working data directory. |
| `MERCHANT_AGENT_STATE_DIR` | `var/merchant-agent/state` | Durable state/idempotency. |
| `MERCHANT_AGENT_OUTPUT_DIR` | `var/merchant-agent/runs` | Run artifact root. |
| `MERCHANT_AGENT_API_HOST` | `0.0.0.0` | API bind address. |
| `MERCHANT_AGENT_API_PORT` | `8080` | API bind port. |
| `MERCHANT_AGENT_API_TOKEN` | unset | Optional bearer token for `/api/v1/*`. |
| `MERCHANT_AGENT_API_CORS_ORIGINS` | `[]` | JSON list of allowed CORS origins. |
| `MERCHANT_AGENT_SCHEDULER_ENABLED` | `false` | Run the pipeline on a timer inside the API process. |
| `MERCHANT_AGENT_SCHEDULER_INTERVAL_SECONDS` | `900` | Seconds between autonomous runs. |
| `MERCHANT_AGENT_SCHEDULER_INITIAL_DELAY_SECONDS` | `30` | Startup delay before the first run. |
| `MERCHANT_AGENT_SCHEDULER_ORDER_COUNT` | `3` | Simulated orders per autonomous run. |
| `MERCHANT_AGENT_SCHEDULER_SCENARIO` | `happy` | `happy`, `price_spike`, or `stockout`. |
| `MERCHANT_AGENT_SCHEDULER_REGIONS` | `["GB"]` | JSON list of target regions. |
| `MERCHANT_AGENT_SCHEDULER_CATEGORIES` | `[]` | JSON list of target categories. |
| `MERCHANT_AGENT_COPYWRITER_BACKEND` | `template` | `template` or `openrouter`. |
| `MERCHANT_AGENT_OPENROUTER_MODEL` | `deepseek/deepseek-v4.1-flash-1017` | OpenRouter model. |

---

## Project layout

```
merchant_agent/
├── agents/              # market_scout, merchandiser, vendor, buyer
├── adapters/            # adapter contract, simulation world, live scaffold
├── data/simulation/     # fictional markets, products, customers
├── schemas.py           # all JSON handoff contracts
├── economics.py         # landed cost, fees, ROI, required price
├── compliance.py        # restricted goods, brand gating, policy checks
├── copywriting.py       # original listing copy protocol/template
├── llm.py               # optional OpenRouter copywriter + fallback boundary
├── hitl.py              # approval gate
├── state.py             # listings, purchases, approvals (atomic JSON)
├── events.py            # structured, redacted event log
├── orchestrator.py      # pipeline wiring and artifact writing
├── api.py               # FastAPI agents API + 24/7 scheduler
├── dashboard.py         # read-only dashboard projections + SSE frames
├── web/                 # dashboard.html, run.html, CSS/JS (no build step)
├── poller.py            # live marketplace order poller
├── adapters/live_adapters.py  # built-in classes for every marketplace
├── legal.py             # UK baseline + destination-jurisdiction legal checks
└── cli.py               # typer CLI

config/market_profiles.json # live market-profile template (all required attributes)
config/marketplace_api.json # official endpoint/auth/required-field research
helm/merchant-agent/     # Deployment, Service, PVC, Ingress, probes, tests
.github/workflows/       # CI, Docker/Helm publishing, deploy validation, release
Dockerfile               # multi-stage image running the API on :8080
create-k8s-secret.sh     # build the Kubernetes Secret from selected .env keys
```

---

## Testing

```bash
pytest
# 184 passed
```

The suite covers:

- Decimal money rounding and fee/ROI math
- Landed cost with duty/VAT/FX and required-price inversion
- Compliance blocking and review behavior
- Discovery ranking, region filters, and pair selection
- Merchandiser matching, thresholds, sorting, and rejection reasons
- Listing publishing, approval policies, price ceilings, and sync decisions
- Buyer happy path, price spikes, stockouts, address/payment guards,
  approvals, and idempotent replay across restarts
- State persistence, PII redaction, simulation adapter guards
- End-to-end orchestration, scenarios, determinism, and artifact output
- CLI commands, JSON output, live-mode failure, and error exits
- Every HTTP API endpoint, bearer auth, CORS, and the autonomous scheduler
- OpenRouter JSON parsing, disclosure enforcement, and error fallback
- Live adapter loading, env credential aliases, profiles/credentials guards, and live API behaviour
- Dashboard snapshots, run/event resources, PII redaction, auth and SSE streaming
- Dashboard HTML summary/detail routes, static assets and UI data contracts
- UK domestic, EU, US and sanctioned-destination legal assessments
- Cross-border buyer review/block/deny-policy behaviour
- Kubernetes secret script parsing, aliases, quoting, and namespace overrides
- Helm chart lint/render, OpenRouter secret requirements, and replica guard

No network access or credentials are required for the default simulation suite;
the OpenRouter tests use a mocked HTTP transport.

---

## Extending to live marketplaces

This repository intentionally ships no live integration: marketplace APIs,
credentials, and policies differ, and fabricating endpoints would violate the
project's accuracy rules.

To go live:

1. Implement `LiveMarketplaceAdapter` in `merchant_agent/adapters/live.py`
   against the platform's seller/buyer API.
2. Populate `MarketProfile` and fee schedules from verified, dated marketplace
   documentation.
3. Register adapters in `adapters/registry.py` and remove the `LiveModeUnavailable`
   guard.
4. Replace simulated `quote()`, `purchase()`, and `tracking()` with API-backed
   calls. Keep `max_buy_price` enforcement and idempotency.
5. Re-verify compliance, brand gating, restricted categories, and tax/duty
   treatment for each destination before publishing.
6. Update [`merchant_agent/legal.py`](merchant_agent/legal.py) with dated UK,
   EU, US and other destination requirements; obtain counsel sign-off for each
   live lane; and configure EORI, VAT, responsible-person, EPR and customs data.
7. Replace the template copywriter if desired (LLM or human review).

---

## Limitations and compliance

- **Simulation only.** All data, fees, URLs, sellers, prices, and tracking
  numbers are fictional. The `.invalid` TLD is reserved by RFC 2606.
- Duty/VAT modeling is deliberately simple (flat per-product duty, destination
  VAT, no de-minimis or category-specific rules). VAT is excluded from the
  simulation unit economics; replace this with a vetted UK/destination tax
  engine before live use.
- Fee schedules are illustrative, not current marketplace rules.
- `legal.py` is a conservative checklist, not legal advice. UK VAT/EORI/CDS,
  Consumer Contracts Regulations 2013, UKCA/CE/GPSR, UK GDPR/DPA 2018,
  producer-responsibility, sanctions/export-controls and destination rules must
  be verified with qualified counsel and the relevant authorities.
- The project does not provide tax, customs, product-safety, or
  marketplace-policy advice. Verify seller-of-record obligations, resale
  authorization, brand gating, and restricted-item rules with each marketplace.
- No payment processing, authentication, or marketplace API credentials are
  implemented.

See the updated `AGENTS.md` and `SKILL.md` for the UK/cross-border specification
and guardrails.

## License

MIT — see [`LICENSE`](LICENSE).
