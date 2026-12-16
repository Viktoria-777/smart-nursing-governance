"""Pattern 7: Human review queue.

A nurse or charge nurse decides the hard cases:
  - low confidence (below 0.70)            -> queue, reason "low confidence"
  - high-stakes actions (e.g. lowering a    -> queue, reason "needs approval"
    critical alarm, changing staffing)
  - a random 2 % of normal decisions        -> queue, reason "spot check"
    (so reviewers don't just rubber-stamp)
Everything else is applied automatically.

A queued decision can only be applied after a person approves or rejects it
WITH a written reason. Every step goes into the audit log.

Laws: AI Act Art 14 (human oversight), GDPR Art 22 (no purely automated
decisions with serious effects).
"""

import random
from dataclasses import dataclass, field

CONFIDENCE_LINE = 0.70
SPOT_CHECK_RATE = 0.02

# actions that may never happen without a person (stakes x reversibility grid)
HIGH_STAKES_ACTIONS = {"suppress_critical_alarm", "change_staffing", "cancel_shift"}


@dataclass
class Decision:
    decision_id: str
    subject: str                 # pseudonym
    component: str               # alert_filter, staffing, auto_charting
    action: str
    confidence: float
    model_version: str = "unknown"
    top_factors: list = field(default_factory=list)
    status: str = "new"          # new -> queued -> approved / rejected / applied
    queue_reason: str = None


class ApprovalRequired(Exception):
    pass


class ReviewQueue:
    def __init__(self, audit_log, seed=None):
        self.audit = audit_log
        self.waiting = {}
        self.rng = random.Random(seed)

    def route(self, d: Decision):
        if d.confidence < CONFIDENCE_LINE:
            return self._enqueue(d, "low confidence")
        if d.action in HIGH_STAKES_ACTIONS:
            return self._enqueue(d, "needs approval")
        if self.rng.random() < SPOT_CHECK_RATE:
            return self._enqueue(d, "spot check")
        return self._apply(d, reviewer="auto", reason=None)

    def _enqueue(self, d, reason):
        d.status, d.queue_reason = "queued", reason
        self.waiting[d.decision_id] = d
        self.audit.log(d.decision_id, d.subject, d.component, d.model_version,
                       d.action, d.confidence, route=f"queued: {reason}", top_factors=d.top_factors)
        return d

    def _apply(self, d, reviewer, reason):
        if d.action in HIGH_STAKES_ACTIONS and reviewer == "auto":
            raise ApprovalRequired(f"{d.action} needs a human")
        d.status = "applied"
        self.audit.log(d.decision_id, d.subject, d.component, d.model_version,
                       d.action, d.confidence, route="applied", reviewer=reviewer,
                       reason=reason, top_factors=d.top_factors)
        return d

    def resolve(self, decision_id, reviewer, approve, reason):
        if not reviewer:
            raise ValueError("a named reviewer is required")
        if not reason or not reason.strip():
            raise ValueError("a written reason is required")
        d = self.waiting.pop(decision_id)
        if approve:
            return self._apply(d, reviewer=reviewer, reason=reason)
        d.status = "rejected"
        self.audit.log(d.decision_id, d.subject, d.component, d.model_version,
                       d.action, d.confidence, route="rejected", reviewer=reviewer,
                       reason=reason, top_factors=d.top_factors)
        return d

    def pending(self):
        return list(self.waiting.values())
