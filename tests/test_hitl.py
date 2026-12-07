from __future__ import annotations

from datetime import UTC
from decimal import Decimal

from merchant_agent.events import EventLog
from merchant_agent.hitl import ApprovalGate


def _gate(events: EventLog, policy: str = "auto", approver=None, state=None) -> ApprovalGate:
    return ApprovalGate(
        policy,
        publish_limit=Decimal("100"),
        purchase_limit=Decimal("50"),
        events=events,
        approver=approver,
        state=state,
    )


def test_within_limit_is_auto_approved(events: EventLog) -> None:
    gate = _gate(events)
    decision = gate.authorize(
        "publish_listing", "OPP-1", Decimal("100"), "USD", "test"
    )
    assert decision.approved
    assert decision.approver == "policy:auto"
    assert "within auto-approval limit" in decision.reason
    assert not events.find("APPROVAL_REQUIRED")


def test_above_limit_auto_policy_approves_but_records(events: EventLog) -> None:
    gate = _gate(events)
    decision = gate.authorize(
        "purchase_order", "ORD-1", Decimal("75"), "USD", "above limit"
    )
    assert decision.approved
    assert decision.approver == "policy:auto"
    assert events.find("APPROVAL_REQUIRED")
    assert events.find("APPROVAL_DECIDED")


def test_deny_policy_blocks_above_limit(events: EventLog) -> None:
    gate = _gate(events, policy="deny")
    decision = gate.authorize(
        "purchase_order", "ORD-2", Decimal("75"), "USD", "above limit"
    )
    assert not decision.approved
    assert decision.approver == "policy:deny"


def test_force_requires_approval_even_below_limit(events: EventLog) -> None:
    gate = _gate(events, policy="deny")
    decision = gate.authorize(
        "publish_listing", "OPP-2", Decimal("1"), "USD", "compliance review", force=True
    )
    assert not decision.approved
    assert len(events.find("APPROVAL_REQUIRED")) == 1


def test_queue_without_approver_fails_closed(events: EventLog) -> None:
    gate = _gate(events, policy="queue")
    decision = gate.authorize(
        "purchase_order", "ORD-3", Decimal("75"), "USD", "above limit"
    )
    assert not decision.approved
    assert "failing closed" in decision.reason


def test_queue_calls_approver(events: EventLog) -> None:
    seen = []

    def approver(request):
        seen.append(request)
        return True

    gate = _gate(events, policy="queue", approver=approver)
    decision = gate.authorize(
        "purchase_order", "ORD-4", Decimal("75"), "USD", "above limit"
    )
    assert decision.approved
    assert decision.approver == "human"
    assert seen and seen[0].subject == "ORD-4"


def test_approver_can_return_decision(events: EventLog) -> None:
    from datetime import datetime

    from merchant_agent.schemas import ApprovalDecision

    def approver(request):
        return ApprovalDecision(
            approval_id=request.approval_id,
            action=request.action,
            subject=request.subject,
            amount=request.amount,
            currency=request.currency,
            approved=False,
            approver="risk-desk",
            reason="manual rejection",
            decided_at=datetime.now(UTC),
        )

    gate = _gate(events, policy="queue", approver=approver)
    decision = gate.authorize(
        "publish_listing", "OPP-3", Decimal("500"), "USD", "value"
    )
    assert not decision.approved
    assert decision.approver == "risk-desk"


def test_decisions_are_persisted(events: EventLog, state) -> None:
    gate = _gate(events, state=state)
    gate.authorize("purchase_order", "ORD-5", Decimal("10"), "USD", "test")
    gate.authorize("purchase_order", "ORD-6", Decimal("99"), "USD", "test")
    assert len(gate.decisions) == 2
    assert len(state.approvals()) == 2
