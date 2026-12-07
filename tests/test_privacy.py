from __future__ import annotations

import json

from merchant_agent.events import REDACTED, EventLog
from merchant_agent.hitl import ApprovalGate
from merchant_agent.schemas import ShippingAddress


def test_redact_masks_nested_pii() -> None:
    from merchant_agent.events import redact

    payload = {
        "order": {
            "full_name": "Alex Morgan",
            "address_line_1": "100 Simulation Way",
            "phone": "+1-555-0101",
            "city": "Springfield",
            "nested": [{"postal_code": "62704", "country_code": "US"}],
        }
    }
    cleaned = redact(payload)
    assert cleaned["order"]["full_name"] == REDACTED
    assert cleaned["order"]["address_line_1"] == REDACTED
    assert cleaned["order"]["phone"] == REDACTED
    assert cleaned["order"]["city"] == "Springfield"
    assert cleaned["order"]["nested"][0]["postal_code"] == REDACTED
    assert cleaned["order"]["nested"][0]["country_code"] == "US"


def test_event_log_never_writes_raw_customer_pii(tmp_path) -> None:
    path = tmp_path / "events.jsonl"
    log = EventLog(path)
    address = ShippingAddress(
        full_name="Alex Morgan",
        address_line_1="100 Simulation Way",
        city="Springfield",
        state_province="IL",
        postal_code="62704",
        country_code="US",
        phone="+1-555-0101",
    )
    log.emit("ORDER_RECEIVED", "vendor", order={"shipping_address": address.model_dump()})
    text = path.read_text(encoding="utf-8")
    assert "Alex Morgan" not in text
    assert "100 Simulation Way" not in text
    assert "+1-555-0101" not in text
    assert "Springfield" in text
    record = json.loads(text.strip().splitlines()[0])
    assert record["data"]["order"]["shipping_address"]["full_name"] == REDACTED


def test_event_log_appends_and_finds(tmp_path) -> None:
    path = tmp_path / "events.jsonl"
    log = EventLog(path)
    log.emit("A", "agent", value=1)
    log.emit("B", "agent", value=2)
    assert len(log.records) == 2
    assert log.find("B")[0]["data"]["value"] == 2
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2


def test_approval_requests_are_redacted_too(tmp_path, state) -> None:
    log = EventLog(tmp_path / "events.jsonl")
    gate = ApprovalGate("auto", 10, 10, log, state=state)
    gate.authorize("purchase_order", "ORD-1", 20, "USD", "above limit")
    text = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    assert "approval_id" in text
    assert "ORD-1" in text
