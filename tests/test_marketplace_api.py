from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "config" / "marketplace_api.json"
PROFILES = ROOT / "config" / "market_profiles.json"


def _payload(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_api_manifest_covers_every_profile() -> None:
    api = _payload(API)
    profiles = _payload(PROFILES)
    assert set(api["marketplaces"]) == {market["slug"] for market in profiles["markets"]}


def test_api_manifest_structure() -> None:
    api = _payload(API)
    assert api["checked_at"] == "2026-12-07"
    for slug, spec in api["marketplaces"].items():
        assert spec["docs_url"].startswith("https://")
        assert spec["verification"] in {
            "official_docs",
            "vendor_access_required",
            "pending",
        }
        assert spec["auth"]["credential_fields"]
        if spec["verification"] == "pending":
            continue
        assert spec["base_url"].startswith("https://")
        assert spec["operations"], slug
        for _operation, detail in spec["operations"].items():
            assert detail["method"] in {"GET", "POST", "PUT", "PATCH", "DELETE"}
            assert detail["path"].startswith("/")
            assert isinstance(detail["required_body"], list)
            assert isinstance(detail["required_query"], list)


def test_official_documented_operations_have_required_fields() -> None:
    api = _payload(API)
    for slug, spec in api["marketplaces"].items():
        if spec["verification"] != "official_docs":
            continue
        for operation, detail in spec["operations"].items():
            if "notes" in detail and "Verify" in detail["notes"]:
                continue
            assert detail["required_body"] or detail["required_query"] or operation in {
                "search_products",
                "orders",
            }, (slug, operation)
