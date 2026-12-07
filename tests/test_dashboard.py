from __future__ import annotations

import json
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
        "simulation_seed": 12,
        "scheduler_enabled": False,
    }
    data.update(overrides)
    return Settings(**data)


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path))) as test_client:
        yield test_client


def test_empty_dashboard_snapshot(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["service"] == "merchant-agent"
    assert body["mode"] == "simulation"
    assert body["home_jurisdiction"] == "GB"
    assert body["currency"] == "GBP"
    assert body["latest_run"] is None
    assert body["listings"]["total"] == 0
    assert body["approvals"]["total"] == 0
    assert body["orders"] == []
    assert body["events"] == []
    assert body["health"]["status"] == "ok"
    assert client.get("/api/v1/dashboard/runs").json() == []


def test_dashboard_populates_after_a_run(client: TestClient, tmp_path: Path) -> None:
    run = client.post(
        "/api/v1/pipeline/run", json={"order_count": 2, "scenario": "happy"}
    )
    assert run.status_code == 200, run.text
    report = run.json()
    run_id = report["run_id"]

    body = client.get("/api/v1/dashboard").json()
    assert body["latest_run"]["run_id"] == run_id
    assert body["latest_run"]["metrics"]["orders_fulfilled"] == 2
    assert body["latest_run"]["pair"]["destination_slug"] == "onbuy"
    assert body["latest_run"]["pair"]["home_jurisdiction"] == "GB"
    assert body["listings"]["active"] == 6
    assert len(body["orders"]) == 2
    assert body["orders"][0]["shipping_address"]["full_name"] == "[REDACTED]"
    assert body["legal"]["status_counts"]
    assert body["approvals"]["total"] >= 1
    assert body["events"]

    runs = client.get("/api/v1/dashboard/runs").json()
    assert runs[0]["run_id"] == run_id
    assert runs[0]["metrics"]["orders_fulfilled"] == 2

    full = client.get(f"/api/v1/dashboard/runs/{run_id}")
    assert full.status_code == 200
    assert full.json()["run_id"] == run_id
    assert full.json()["orders"][0]["shipping_address"]["full_name"] == "[REDACTED]"

    assert client.get("/api/v1/dashboard/legal").json()["home_jurisdiction"] == "GB"
    assert len(client.get("/api/v1/dashboard/listings").json()) == 6
    assert len(client.get("/api/v1/dashboard/orders").json()) == 2
    assert len(client.get("/api/v1/dashboard/receipts").json()) == 2


def test_dashboard_event_feed_and_run_filter(client: TestClient) -> None:
    run = client.post(
        "/api/v1/pipeline/run", json={"order_count": 1, "scenario": "happy"}
    ).json()
    events = client.get("/api/v1/dashboard/events", params={"limit": 5}).json()
    assert isinstance(events, list)
    assert events
    assert len(events) <= 5

    run_events = client.get(
        "/api/v1/dashboard/events", params={"run_id": run["run_id"], "limit": 500}
    )
    assert run_events.status_code == 200
    assert run_events.json()


def test_dashboard_unknown_run_returns_404(client: TestClient) -> None:
    assert client.get("/api/v1/dashboard/runs/does-not-exist").status_code == 404
    assert (
        client.get(
            "/api/v1/dashboard/events", params={"run_id": "does-not-exist"}
        ).status_code
        == 404
    )


def test_dashboard_stream_emits_sse_frame(client: TestClient) -> None:
    response = client.get(
        "/api/v1/dashboard/stream", params={"once": "true", "interval_seconds": 1}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    text = response.text
    assert text.startswith("event: dashboard\ndata: ")
    payload = json.loads(text.split("data: ", 1)[1].split("\n\n", 1)[0])
    assert payload["service"] == "merchant-agent"
    assert payload["mode"] == "simulation"


def test_dashboard_requires_api_token_when_configured(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, api_token="dash-secret"))
    with TestClient(app) as client:
        assert client.get("/api/v1/dashboard").status_code == 401
        assert (
            client.get(
                "/api/v1/dashboard",
                headers={"Authorization": "Bearer dash-secret"},
            ).status_code
            == 200
        )
        assert client.get("/healthz").status_code == 200


def test_dashboard_ui_pages_and_assets(client: TestClient) -> None:
    overview = client.get("/dashboard")
    assert overview.status_code == 200
    assert "text/html" in overview.headers["content-type"]
    assert "Live dashboard" in overview.text

    detail = client.get("/dashboard/runs/test-run")
    assert detail.status_code == 200
    assert "Run detail" in detail.text

    css = client.get("/static/dashboard.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]
    assert "--accent" in css.text

    js = client.get("/static/dashboard.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]
    assert "/api/v1/dashboard" in js.text

    root = client.get("/").json()
    assert root["dashboard_ui"] == "/dashboard"
