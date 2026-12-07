"""Human-in-the-loop approval gates.

Financial actions above a configured limit (publishing an expensive listing,
executing a purchase) can require an explicit decision. Policies:

``auto``   approve above-limit actions, but log every decision
``queue``  ask the configured ``approver`` callback
``deny``   refuse above-limit actions (safe default for unattended live runs)
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

from .config import Settings
from .events import EventLog
from .money import money
from .schemas import ApprovalAction, ApprovalDecision, ApprovalRequest
from .state import StateStore

Approver = Callable[[ApprovalRequest], ApprovalDecision | bool]


class ApprovalGate:
    def __init__(
        self,
        policy: str,
        publish_limit: Decimal,
        purchase_limit: Decimal,
        events: EventLog,
        *,
        state: StateStore | None = None,
        approver: Approver | None = None,
    ) -> None:
        if policy not in ("auto", "queue", "deny"):
            raise ValueError(f"unknown approval policy: {policy}")
        self.policy = policy
        self.publish_limit = money(publish_limit)
        self.purchase_limit = money(purchase_limit)
        self.events = events
        self.state = state
        self.approver = approver
        self._decisions: list[ApprovalDecision] = []
        self._sequence = 0

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        events: EventLog,
        *,
        state: StateStore | None = None,
        approver: Approver | None = None,
    ) -> ApprovalGate:
        return cls(
            settings.approval_policy,
            settings.auto_publish_limit,
            settings.auto_purchase_limit,
            events,
            state=state,
            approver=approver,
        )

    @property
    def decisions(self) -> list[ApprovalDecision]:
        return list(self._decisions)

    def _limit_for(self, action: ApprovalAction) -> Decimal:
        return self.publish_limit if action == "publish_listing" else self.purchase_limit

    def authorize(
        self,
        action: ApprovalAction,
        subject: str,
        amount: Decimal,
        currency: str,
        reason: str,
        *,
        force: bool = False,
    ) -> ApprovalDecision:
        self._sequence += 1
        approval_id = f"APR-{self._sequence:04d}"
        amount = money(amount)
        limit = self._limit_for(action)
        needs_approval = force or amount > limit

        if not needs_approval:
            decision = ApprovalDecision(
                approval_id=approval_id,
                action=action,
                subject=subject,
                amount=amount,
                currency=currency,
                approved=True,
                approver="policy:auto",
                reason=f"within auto-approval limit ({currency} {limit:.2f})",
                decided_at=datetime.now(UTC),
            )
        else:
            self.events.emit(
                "APPROVAL_REQUIRED",
                "hitl",
                approval_id=approval_id,
                action=action,
                subject=subject,
                amount=amount,
                currency=currency,
                reason=reason,
            )
            decision = self._decide(
                ApprovalRequest(
                    approval_id=approval_id,
                    action=action,
                    subject=subject,
                    amount=amount,
                    currency=currency,
                    reason=reason,
                    requested_at=datetime.now(UTC),
                ),
                limit=limit,
            )

        self._decisions.append(decision)
        if self.state is not None:
            self.state.record_approval(decision)
        self.events.emit(
            "APPROVAL_DECIDED",
            "hitl",
            approval_id=decision.approval_id,
            action=decision.action,
            subject=decision.subject,
            approved=decision.approved,
            approver=decision.approver,
            reason=decision.reason,
        )
        return decision

    def _decide(self, request: ApprovalRequest, *, limit: Decimal) -> ApprovalDecision:
        def build(approved: bool, approver: str, reason: str) -> ApprovalDecision:
            return ApprovalDecision(
                approval_id=request.approval_id,
                action=request.action,
                subject=request.subject,
                amount=request.amount,
                currency=request.currency,
                approved=approved,
                approver=approver,
                reason=reason,
                decided_at=datetime.now(UTC),
            )

        if self.policy == "auto":
            return build(
                True,
                "policy:auto",
                f"auto policy approved above-limit action ({request.currency} {limit:.2f}); "
                f"requested because {request.reason}",
            )
        if self.policy == "deny":
            return build(
                False,
                "policy:deny",
                f"above-limit action blocked by deny policy ({request.currency} {limit:.2f})",
            )
        if self.approver is None:
            return build(False, "policy:queue", "no approver configured; failing closed")
        result = self.approver(request)
        if isinstance(result, ApprovalDecision):
            return result
        return build(result, "human", "approver decision")
