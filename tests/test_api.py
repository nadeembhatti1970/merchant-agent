from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from merchant_agent.api import create_app
from merchant_agent.config import Settings


def _settings(tmp_path: Path, **overrides) -> Settings:
    data = {
        "state_dir": tmp_path / "state",
        "data_dir": tmp_path / "data",
        "output_dir": tmp_path / "runs",
        "simulation_seed": 9,
        "scheduler_enabled": False,
    }
    data.update(overrides)
    return Settings(**data)


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(_settings(tmp_path))
    with TestClient(app) as test_client:
        yield test_client


def test_health_and_metadata(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready"}
    root = client.get("/").json()
    assert root["service"] == "merchant-agent"
    assert root["docs"] == "/docs"
    assert root["notice"].startswith("Simulation mode")
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_agent_catalog(client: TestClient) -> None:
    payload = client.get("/api/v1/agents").json()
    names = {agent["name"] for agent in payload["agents"]}
    assert names == {"market-scout", "merchandiser", "vendor", "buyer"}


def test_status_reports_scheduler_and_mode(client: TestClient) -> None:
    status = client.get("/api/v1/status").json()
    assert status["mode"] == "simulation"
    assert status["scheduler"]["enabled"] is False
    assert status["scheduler"]["running"] is False
    assert status["listings"] == 0
    assert status["last_run"] is None


def test_market_scout_endpoint(client: TestClient) -> None:
    response = client.post(
        "/api/v1/agents/market-scout/discover", json={"regions": ["GB"]}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["market_pairs"][0]["destination_slug"] == "onbuy"
    assert body["mode"] == "simulation"


def test_dossier_and_publish_endpoints(client: TestClient) -> None:
    request = {"source_slug": "ebay", "destination_slug": "onbuy"}
    dossier = client.post("/api/v1/agents/merchandiser/dossier", json=request)
    assert dossier.status_code == 200, dossier.text
    assert len(dossier.json()["opportunities"]) == 6

    published = client.post("/api/v1/agents/vendor/publish", json=request)
    assert published.status_code == 200, published.text
    body = published.json()
    assert len(body["listings"]) == 6
    assert body["blocked"] == []
    assert all(listing["status"] == "Active" for listing in body["listings"])
    assert client.get("/api/v1/status").json()["listings"] == 6


def test_order_and_fulfillment_endpoints(client: TestClient) -> None:
    request = {"source_slug": "ebay", "destination_slug": "onbuy"}
    client.post("/api/v1/agents/vendor/publish", json=request)
    listing = client.get("/api/v1/listings").json()[0]
    order = client.post(
        "/api/v1/agents/vendor/order",
        json={
            "internal_sku": listing["internal_sku"],
            "destination_order_id": "API-ORD-00001",
            "customer": {
                "full_name": "Alex Morgan",
                "address_line_1": "100 Simulation Way",
                "city": "Springfield",
                "state_province": "IL",
                "postal_code": "62704",
                "country_code": "GB",
                "phone": "+1-555-0101",
            },
        },
    )
    assert order.status_code == 200, order.text
    payload = order.json()
    assert payload["max_buy_price"] > 0

    receipt = client.post("/api/v1/agents/buyer/fulfill", json=payload)
    assert receipt.status_code == 200, receipt.text
    body = receipt.json()
    assert body["fulfillment_status"] == "SHIPPED"
    assert body["tracking"]["tracking_number"].startswith("SIMEBA")


def test_unknown_listing_and_pair_return_client_errors(client: TestClient) -> None:
    missing = client.post(
        "/api/v1/agents/vendor/order",
        json={
            "internal_sku": "NOPE",
            "destination_order_id": "X-1",
            "customer": {
                "full_name": "Alex Morgan",
                "address_line_1": "100 Simulation Way",
                "city": "Springfield",
                "postal_code": "62704",
                "country_code": "GB",
            },
        },
    )
    assert missing.status_code == 404

    bad_pair = client.post(
        "/api/v1/agents/merchandiser/dossier",
        json={"source_slug": "ebay", "destination_slug": "nowhere"},
    )
    assert bad_pair.status_code == 400
    assert "available pairs" in bad_pair.json()["detail"]


def test_pipeline_run_endpoint_and_latest(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/api/v1/pipeline/run", json={"order_count": 1, "scenario": "happy"}
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["metrics"]["orders_fulfilled"] == 1
    assert (tmp_path / "runs" / report["run_id"] / "run.json").exists()

    latest = client.get("/api/v1/runs/latest")
    assert latest.status_code == 200
    assert latest.json()["run_id"] == report["run_id"]
    assert client.get("/api/v1/status").json()["last_run"]["run_id"] == report["run_id"]


def test_latest_run_404_before_any_run(client: TestClient) -> None:
    assert client.get("/api/v1/runs/latest").status_code == 404


def test_bearer_token_protects_api_but_not_health(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, api_token="top-secret"))
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/api/v1/status").status_code == 401
        denied = client.get(
            "/api/v1/status", headers={"Authorization": "Bearer wrong"}
        )
        assert denied.status_code == 401
        allowed = client.get(
            "/api/v1/status", headers={"Authorization": "Bearer top-secret"}
        )
        assert allowed.status_code == 200


def test_cors_origins_are_configurable(tmp_path: Path) -> None:
    app = create_app(
        _settings(tmp_path, api_cors_origins=["https://console.example.com"])
    )
    with TestClient(app) as client:
        response = client.options(
            "/api/v1/status",
            headers={
                "Origin": "https://console.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert response.status_code == 200
        assert (
            response.headers["access-control-allow-origin"]
            == "https://console.example.com"
        )


def test_scheduler_runs_pipeline_autonomously(tmp_path: Path) -> None:
    import time

    app = create_app(
        _settings(
            tmp_path,
            scheduler_enabled=True,
            scheduler_initial_delay_seconds=0,
            scheduler_interval_seconds=60,
            scheduler_order_count=1,
        )
    )
    with TestClient(app) as client:
        status = client.get("/api/v1/status").json()
        assert status["scheduler"]["enabled"] is True
        assert status["scheduler"]["running"] is True
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = client.get("/api/v1/status").json()
            if status["last_run"] is not None:
                break
            time.sleep(0.1)
        assert status["last_run"] is not None
        assert status["last_run"]["metrics"]["orders_fulfilled"] == 1
        assert status["scheduler"]["next_run_at"] is not None
