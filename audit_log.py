"""Pattern 6: Decision audit log.

Every decision of the smart system (alert filter, staffing forecast,
auto-charting) is written to an append-only log. Each entry stores the hash of
the entry before it, so if someone edits or deletes a line later, verify()
finds it.

The subject is a pseudonym (from deidentify.py), never the patient's name.
Each entry has a keep_until date: GDPR says don't keep data forever, but the
AI Act and the Product Liability Directive want evidence of how the system
behaved, so we keep it for a fixed time.

Laws: AI Act Art 12 (record-keeping) and Art 14 (oversight), GDPR Art 22,
Product Liability Directive (evidence).
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone

RETENTION_DAYS = 365 * 10   # evidence for liability claims; set with the hospital's DPO
GENESIS = "0" * 64


class TamperedLogError(Exception):
    pass


def _hash(entry):
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


class AuditLog:
    def __init__(self, path):
        self.path = path

    def _entries(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return [json.loads(line) for line in f if line.strip()]
        except FileNotFoundError:
            return []

    def log(self, decision_id, subject, component, model_version, output,
            confidence, route, reviewer=None, reason=None, top_factors=None):
        if not str(subject).startswith("p_"):
            raise ValueError("subject must be a pseudonym (p_...), not a real patient id")
        entries = self._entries()
        now = datetime.now(timezone.utc)
        entry = {
            "id": decision_id,
            "time": now.isoformat(timespec="seconds"),
            "subject": subject,
            "component": component,
            "model": model_version,
            "output": output,
            "confidence": round(float(confidence), 3) if confidence is not None else None,
            "route": route,
            "reviewer": reviewer,
            "reason": reason,
            "top_factors": top_factors or [],
            "keep_until": (now + timedelta(days=RETENTION_DAYS)).date().isoformat(),
            "prev_hash": entries[-1]["hash"] if entries else GENESIS,
        }
        entry["hash"] = _hash(entry)
        # append only: we never open the file in write mode
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        return entry

    def verify(self):
        """Raises TamperedLogError if any line was changed, removed or reordered."""
        prev = GENESIS
        for i, e in enumerate(self._entries()):
            if e.get("prev_hash") != prev:
                raise TamperedLogError(f"chain broken at line {i + 1}")
            if _hash(e) != e.get("hash"):
                raise TamperedLogError(f"line {i + 1} was edited")
            prev = e["hash"]
        return True

    def for_subject(self, subject):
        return [e for e in self._entries() if e["subject"] == subject]
