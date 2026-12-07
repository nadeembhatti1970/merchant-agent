(() => {
  "use strict";

  const TOKEN_KEY = "merchant-agent.dashboard.token";
  const LIVE_KEY = "merchant-agent.dashboard.live";
  const page = document.body.dataset.page;
  const state = { loading: false, timer: null, live: true };
  const $ = (selector) => document.querySelector(selector);

  function token() {
    return sessionStorage.getItem(TOKEN_KEY) || "";
  }

  function escapeHtml(value) {
    const div = document.createElement("div");
    div.textContent = value === null || value === undefined ? "" : String(value);
    return div.innerHTML;
  }

  function formatDate(value) {
    if (!value) return "—";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return escapeHtml(value);
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(d);
  }

  function formatMoney(value, currency) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    try {
      return new Intl.NumberFormat("en-GB", {
        style: "currency",
        currency: currency || "GBP",
        maximumFractionDigits: 2,
      }).format(n);
    } catch (_) {
      return `${n.toFixed(2)} ${currency || ""}`.trim();
    }
  }

  function formatPct(value) {
    const n = Number(value);
    return Number.isFinite(n) ? `${n.toFixed(1)}%` : "—";
  }

  function statusClass(status) {
    const value = String(status || "").toLowerCase();
    if (["active", "cleared", "approved", "shipped", "purchased", "ok", "running"].includes(value)) return "ok";
    if (["requires review", "paused", "pending approval", "warn", "queued"].includes(value)) return "warn";
    if (["blocked", "rejected", "exception_halted", "failed", "denied", "error"].includes(value)) return "danger";
    return "";
  }

  function badge(label, extraClass = "") {
    const cls = statusClass(label);
    return `<span class="badge ${cls} ${extraClass}">${escapeHtml(label)}</span>`;
  }

  function empty(message) {
    return `<div class="empty">${escapeHtml(message)}</div>`;
  }

  function apiError(message) {
    const error = new Error(message);
    error.api = true;
    return error;
  }

  async function api(path) {
    const headers = { Accept: "application/json" };
    const bearer = token();
    if (bearer) headers.Authorization = `Bearer ${bearer}`;
    const response = await fetch(path, { headers });
    if (response.status === 401) {
      showTokenDialog();
      throw apiError("API token required or invalid.");
    }
    if (!response.ok) {
      let detail = response.statusText;
      try {
        const body = await response.json();
        detail = body.detail || detail;
      } catch (_) {}
      throw apiError(`${response.status} ${detail}`);
    }
    return response.json();
  }

  function showError(message) {
    const banner = $("#errorBanner");
    if (!banner) return;
    banner.textContent = message;
    banner.hidden = false;
  }

  function clearError() {
    const banner = $("#errorBanner");
    if (banner) banner.hidden = true;
  }

  function showTokenDialog() {
    const dialog = $("#tokenDialog");
    if (!dialog || dialog.open) return;
    const input = $("#tokenInput");
    if (input) input.placeholder = token() ? "Token saved — paste a replacement" : "Paste token";
    dialog.showModal();
  }

  function wireTokenDialog() {
    const button = $("#tokenButton");
    const dialog = $("#tokenDialog");
    const form = $("#tokenForm");
    if (!button || !dialog || !form) return;
    button.addEventListener("click", () => {
      const input = $("#tokenInput");
      if (input) input.value = "";
      dialog.showModal();
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (event.submitter && event.submitter.value === "cancel") {
        dialog.close();
        return;
      }
      const value = ($("#tokenInput")?.value || "").trim();
      if (value) {
        sessionStorage.setItem(TOKEN_KEY, value);
        dialog.close();
        window.location.reload();
      } else {
        dialog.close();
      }
    });
  }

  function eventFeed(events) {
    if (!events || !events.length) return empty("No events recorded yet.");
    const items = events.slice().reverse().slice(0, 18).map((event) => {
      const payload = event.data && Object.keys(event.data).length
        ? Object.entries(event.data).slice(0, 4).map(([key, value]) => `${key}=${typeof value === "object" ? JSON.stringify(value) : value}`).join(" · ")
        : "";
      return `<div class="feed-item">
        <div class="when">${formatDate(event.ts)}</div>
        <div class="what"><strong>${escapeHtml(event.event)}</strong>
          <div class="agent">${escapeHtml(event.agent || "")}${payload ? ` · ${escapeHtml(payload)}` : ""}</div>
        </div>
      </div>`;
    }).join("");
    return `<div class="feed">${items}</div>`;
  }

  function runLink(runId) {
    return `/dashboard/runs/${encodeURIComponent(runId)}`;
  }

  function renderSummary(summary, runs) {
    const currency = summary.currency || "GBP";
    const latest = summary.latest_run;
    const metrics = latest?.metrics || {};
    const scheduler = summary.scheduler || {};
    const poller = summary.poller || {};

    $("#pageSubtitle").textContent =
      `Updated ${formatDate(summary.generated_at)} · ${summary.mode} mode · ${summary.home_jurisdiction} home jurisdiction`;
    $("#footerStatus").textContent = `Snapshot generated ${formatDate(summary.generated_at)}`;

    $("#runtimeBadges").innerHTML = [
      badge(summary.mode || "unknown", "accent"),
      badge(`${summary.home_jurisdiction || "GB"} · ${currency}`),
      badge(scheduler.running ? "scheduler running" : "scheduler idle", scheduler.running ? "ok" : ""),
      badge(poller.running ? "poller running" : "poller idle", poller.running ? "ok" : ""),
      badge(`${(summary.marketplaces || []).length} marketplaces`),
    ].join("");

    const reviewCount = Number(summary.legal?.status_counts?.["Requires Review"] || 0);
    const cards = [
      ["Orders fulfilled", latest ? `${metrics.orders_fulfilled || 0}/${metrics.orders_received || 0}` : "—", latest ? "latest run" : "no runs yet"],
      ["Contribution", latest ? formatMoney(metrics.net_profit, currency) : "—", latest ? "before destination fees" : "no runs yet"],
      ["Active listings", `${summary.listings?.active || 0}/${summary.listings?.total || 0}`, `${summary.listings?.paused || 0} paused`],
      ["Legal review", reviewCount, "opportunities need review"],
      ["Approvals denied", summary.approvals?.denied || 0, `${summary.approvals?.total || 0} decisions`],
      ["Exceptions", summary.exceptions?.length || 0, "latest run"],
    ];
    $("#summaryCards").innerHTML = cards.map(([label, value, meta]) => `
      <div class="metric"><div class="label">${escapeHtml(label)}</div><div class="value">${escapeHtml(value)}</div><div class="meta">${escapeHtml(meta)}</div></div>
    `).join("");

    const link = $("#latestRunLink");
    if (latest) {
      link.href = runLink(latest.run_id);
      link.hidden = false;
      $("#latestRun").innerHTML = `
        <div class="hero">
          <div>
            <h3>${escapeHtml(latest.pair.source_market)} → ${escapeHtml(latest.pair.destination_market)}</h3>
            <div class="muted mono">${escapeHtml(latest.run_id)} · ${escapeHtml(latest.scenario)} · seed ${escapeHtml(latest.seed)}</div>
          </div>
          <div class="badge-row">
            ${badge(`${metrics.listings_published || 0} listings`, "accent")}
            ${badge(`${metrics.exceptions || 0} exceptions`, metrics.exceptions ? "danger" : "ok")}
          </div>
        </div>
        <div class="metrics-inline">
          <div class="metric"><div class="label">Revenue</div><div class="value">${formatMoney(metrics.gross_revenue, currency)}</div><div class="meta">listed</div></div>
          <div class="metric"><div class="label">Source cost</div><div class="value">${formatMoney(metrics.total_cost, currency)}</div><div class="meta">actually paid</div></div>
          <div class="metric"><div class="label">Planned ROI</div><div class="value">${formatPct(metrics.average_roi)}</div><div class="meta">opportunity average</div></div>
        </div>
        <p class="muted" style="margin:16px 0 0;font-size:12px">Finished ${formatDate(latest.finished_at)} · ${latest.opportunities || 0} opportunities · ${latest.rejections || 0} rejected</p>`;
    } else {
      link.hidden = true;
      $("#latestRun").innerHTML = empty("No runs yet. Trigger a run from the API or let the scheduler run.");
    }

    const counts = summary.legal?.status_counts || {};
    const total = Object.values(counts).reduce((sum, value) => sum + Number(value || 0), 0);
    const bars = ["Cleared", "Requires Review", "Blocked"].map((name) => {
      const value = Number(counts[name] || 0);
      const percent = total ? Math.max(2, (value / total) * 100) : 0;
      const cls = name === "Blocked" ? "danger" : name === "Requires Review" ? "warn" : "";
      return `<div class="bar-row"><span class="name">${escapeHtml(name)}</span><span class="count">${value}</span><div class="bar ${cls}"><span style="width:${percent}%"></span></div></div>`;
    }).join("");
    $("#legalSummary").innerHTML = total
      ? `<div class="legal-bars">${bars}</div><p class="muted" style="margin:16px 0 0;font-size:12px">${escapeHtml(summary.home_jurisdiction)} baseline · cross-border orders require a HITL review. <a href="/api/v1/dashboard/legal">JSON</a></p>`
      : empty("No legal assessments yet.");

    const runRows = (runs || []).map((run) => `
      <tr>
        <td><a class="mono" href="${runLink(run.run_id)}">${escapeHtml(run.run_id)}</a><div class="muted">${escapeHtml(run.scenario)}</div></td>
        <td>${escapeHtml(run.pair.source_market)} → ${escapeHtml(run.pair.destination_market)}</td>
        <td class="num">${formatMoney(run.metrics.net_profit, run.pair.currency)}</td>
        <td class="num">${run.metrics.orders_fulfilled || 0}/${run.metrics.orders_received || 0}</td>
        <td class="num">${formatPct(run.metrics.average_roi)}</td>
        <td class="status-cell">${badge(`${run.metrics.exceptions || 0} exceptions`, run.metrics.exceptions ? "danger" : "ok")}</td>
      </tr>`).join("");
    $("#runsTable").innerHTML = runRows
      ? `<div class="table-scroll"><table><thead><tr><th>Run</th><th>Pair</th><th class="num">Contribution</th><th class="num">Orders</th><th class="num">ROI</th><th>Status</th></tr></thead><tbody>${runRows}</tbody></table></div>`
      : empty("No completed runs.");

    const listingRows = (summary.listings?.recent || []).map((listing) => `
      <tr>
        <td><span class="mono">${escapeHtml(listing.internal_sku)}</span><div class="muted">${escapeHtml(listing.destination_market)}</div></td>
        <td>${escapeHtml(listing.title)}</td>
        <td class="num">${formatMoney(listing.listed_price, listing.currency)}</td>
        <td class="status-cell">${badge(listing.status)} ${badge(listing.legal_status)}</td>
      </tr>`).join("");
    $("#listingsTable").innerHTML = listingRows
      ? `<div class="table-scroll"><table><thead><tr><th>SKU</th><th>Listing</th><th class="num">Price</th><th>Status</th></tr></thead><tbody>${listingRows}</tbody></table></div>`
      : empty("No published listings.");

    $("#eventFeed").innerHTML = eventFeed(summary.events);

    const approvalItems = (summary.approvals?.recent || []).map((decision) => `
      <div class="list-item"><strong>${escapeHtml(decision.action)} · ${escapeHtml(decision.subject)}</strong>
        ${badge(decision.approved ? "approved" : "denied")} <span class="muted">${escapeHtml(decision.approver)} · ${formatDate(decision.decided_at)}</span>
        <div class="muted">${escapeHtml(decision.reason || "")}</div>
      </div>`).join("");
    $("#approvals").innerHTML = `<div class="list">${approvalItems || empty("No approval decisions.")}</div>`;

    const exceptionItems = (summary.exceptions || []).map((item) => `
      <div class="list-item"><strong>${escapeHtml(item.destination_order_id)} · ${escapeHtml(item.reason)}</strong><div class="muted">${escapeHtml(item.detail || "")}</div><div class="muted">${formatDate(item.at)}</div></div>
    `).join("");
    $("#exceptions").innerHTML = exceptionItems ? `<div class="list">${exceptionItems}</div>` : empty("No exceptions in the latest run.");

    clearError();
  }

  function renderRun(run, events) {
    const currency = run.dossier?.currency || "GBP";
    const metrics = run.metrics || {};
    const opportunities = run.dossier?.opportunities || [];
    const rejections = run.dossier?.rejections || [];
    const receipts = new Map((run.receipts || []).map((receipt) => [receipt.destination_order_id, receipt]));
    document.title = `${run.run_id} · merchant-agent`;
    $("#runTitle").textContent = `Run ${run.run_id}`;
    $("#pageSubtitle").textContent = `${run.dossier?.source_market || "source"} → ${run.dossier?.destination_market || "destination"} · ${formatDate(run.started_at)} → ${formatDate(run.finished_at)}`;
    $("#footerStatus").textContent = `Run artifact ${run.run_id}`;
    $("#runtimeBadges").innerHTML = [
      badge(run.mode || "unknown", "accent"),
      badge(run.scenario || "scenario"),
      badge(`seed ${run.seed}`),
      badge(`${opportunities.length} opportunities`),
      badge(`${rejections.length} rejected`),
    ].join("");

    const cards = [
      ["Gross revenue", formatMoney(metrics.gross_revenue, currency), "listed"],
      ["Source cost", formatMoney(metrics.total_cost, currency), "actually paid"],
      ["Contribution", formatMoney(metrics.net_profit, currency), "before destination fees"],
      ["Orders", `${metrics.orders_fulfilled || 0}/${metrics.orders_received || 0}`, "fulfilled/received"],
      ["Planned ROI", formatPct(metrics.average_roi), "opportunity average"],
      ["Exceptions", metrics.exceptions || 0, "halted orders"],
    ];
    $("#runCards").innerHTML = cards.map(([label, value, meta]) => `
      <div class="metric"><div class="label">${escapeHtml(label)}</div><div class="value">${escapeHtml(value)}</div><div class="meta">${escapeHtml(meta)}</div></div>
    `).join("");

    const rows = opportunities.map((item) => {
      const requirements = (item.legal?.requirements || []).map((requirement) => `<li>${escapeHtml(requirement)}</li>`).join("");
      return `<tr>
        <td><strong>${escapeHtml(item.product_title)}</strong><div class="mono muted">${escapeHtml(item.identifiers.sku)} · ${escapeHtml(item.category)}</div></td>
        <td class="num">${formatMoney(item.source_listing.price, item.source_listing.currency)}</td>
        <td class="num">${formatMoney(item.recommended_sell_price, item.source_listing.currency)}</td>
        <td class="num">${formatMoney(item.unit_economics.net_profit, currency)}</td>
        <td class="num">${formatPct(item.unit_economics.roi_percentage)}</td>
        <td class="status-cell">${badge(item.compliance_status)}</td>
        <td class="status-cell"><details><summary>${badge(item.legal?.status || "unknown")} ${requirements ? `<span class="muted">(${(item.legal?.requirements || []).length})</span>` : ""}</summary>${requirements ? `<ul>${requirements}</ul>` : ""}</details></td>
      </tr>`;
    }).join("");
    $("#opportunities").innerHTML = rows
      ? `<div class="table-scroll"><table><thead><tr><th>Product</th><th class="num">Buy</th><th class="num">Sell</th><th class="num">Net</th><th class="num">ROI</th><th>Compliance</th><th>Legal</th></tr></thead><tbody>${rows}</tbody></table></div>`
      : empty("No viable opportunities in this run.");

    const rejectionRows = rejections.map((item) => `
      <tr><td><strong>${escapeHtml(item.product_title)}</strong><div class="mono muted">${escapeHtml(item.sku)}</div></td><td>${badge(item.reason_code)}</td><td class="muted">${escapeHtml(item.details)}</td></tr>
    `).join("");
    $("#rejections").innerHTML = rejectionRows
      ? `<div class="table-scroll"><table><thead><tr><th>Product</th><th>Reason</th><th>Details</th></tr></thead><tbody>${rejectionRows}</tbody></table></div>`
      : empty("No rejected opportunities.");

    const orderRows = (run.orders || []).map((order) => {
      const receipt = receipts.get(order.destination_order_id);
      const tracking = receipt?.tracking;
      const address = order.shipping_address || {};
      return `<tr>
        <td class="mono">${escapeHtml(order.destination_order_id)}</td>
        <td>${escapeHtml(order.destination_listing_id)}<div class="muted">${escapeHtml(order.destination_market)}</div></td>
        <td>${escapeHtml(order.quantity)} × ${escapeHtml(order.source_sku)}</td>
        <td class="num">${formatMoney(order.max_buy_price, order.currency)}</td>
        <td>${escapeHtml(address.city || "—")}, ${escapeHtml(address.country_code || "—")}</td>
        <td class="status-cell">${badge(receipt?.fulfillment_status || "pending")}${tracking ? `<div class="mono muted">${escapeHtml(tracking.carrier)} ${escapeHtml(tracking.tracking_number)}</div>` : ""}</td>
      </tr>`;
    }).join("");
    $("#orders").innerHTML = orderRows
      ? `<div class="table-scroll"><table><thead><tr><th>Order</th><th>Listing</th><th>Item</th><th class="num">Max buy</th><th>Ship to</th><th>Fulfillment</th></tr></thead><tbody>${orderRows}</tbody></table></div>`
      : empty("No orders in this run.");

    const syncRows = (run.sync_events || []).map((event) => `
      <tr><td class="mono">${escapeHtml(event.listing_sku)}</td><td>${badge(event.action, event.action === "PAUSED" ? "danger" : event.action === "UPDATED" ? "warn" : "")}</td><td class="muted">${escapeHtml(event.reason)}</td><td class="num">${formatMoney(event.new_price, currency)}</td></tr>
    `).join("");
    $("#syncEvents").innerHTML = syncRows
      ? `<div class="table-scroll"><table><thead><tr><th>SKU</th><th>Action</th><th>Reason</th><th class="num">New price</th></tr></thead><tbody>${syncRows}</tbody></table></div>`
      : empty("No sync decisions.");

    $("#eventFeed").innerHTML = eventFeed(events || []);
    clearError();
  }

  async function loadSummary() {
    if (state.loading) return;
    state.loading = true;
    try {
      const [summary, runs] = await Promise.all([
        api("/api/v1/dashboard"),
        api("/api/v1/dashboard/runs?limit=10"),
      ]);
      renderSummary(summary, runs);
    } catch (error) {
      if (!error.api) showError(error.message);
    } finally {
      state.loading = false;
    }
  }

  async function loadRun() {
    if (state.loading) return;
    state.loading = true;
    const runId = decodeURIComponent(window.location.pathname.split("/").pop() || "");
    try {
      const [run, events] = await Promise.all([
        api(`/api/v1/dashboard/runs/${encodeURIComponent(runId)}`),
        api(`/api/v1/dashboard/events?run_id=${encodeURIComponent(runId)}&limit=500`),
      ]);
      renderRun(run, events);
    } catch (error) {
      if (!error.api) showError(error.message);
      $("#runTitle").textContent = "Run unavailable";
      $("#pageSubtitle").textContent = error.message || "Failed to load run.";
    } finally {
      state.loading = false;
    }
  }

  function initLive() {
    const toggle = $("#liveToggle");
    if (!toggle) return;
    state.live = localStorage.getItem(LIVE_KEY) !== "false";
    toggle.checked = state.live;
    const apply = () => {
      if (state.timer) clearInterval(state.timer);
      state.timer = null;
      if (state.live) state.timer = setInterval(loadSummary, 10000);
    };
    toggle.addEventListener("change", () => {
      state.live = toggle.checked;
      localStorage.setItem(LIVE_KEY, String(state.live));
      apply();
      if (state.live) loadSummary();
    });
    apply();
  }

  document.addEventListener("DOMContentLoaded", () => {
    wireTokenDialog();
    if (page === "run") {
      loadRun();
    } else {
      initLive();
      loadSummary();
    }
  });
})();
