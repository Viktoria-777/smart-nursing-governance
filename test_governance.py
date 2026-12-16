"""One group of tests per pattern: each proves that its rule really holds."""

import csv
import json
from datetime import date

import pytest

from governance.audit_log import AuditLog, TamperedLogError
from governance.deidentify import (ReidentificationRisk, deidentify_for_training,
                                   deidentify_record, pseudonymise)
from governance.review_queue import ApprovalRequired, Decision, ReviewQueue
from scripts.compliance_check import check_training_file


def patients(n=10, ward="W1"):
    return [{"patient_id": f"MRN{i}", "name": f"Anna Huber{i}", "date_of_birth": "1962-05-14",
             "phone": "+43 660 1234567", "ward": ward, "spo2": 95,
             "note": f"Anna said she feels dizzy"} for i in range(n)]


# ---------------- Pattern 3: de-identify before training ----------------
def test_no_direct_identifiers_survive():
    clean = deidentify_for_training(patients(), k=5, today=date(2026, 12, 1))
    for r in clean:
        assert not {"name", "date_of_birth", "phone", "patient_id"} & r.keys()
        assert r["patient"].startswith("p_")
        assert r["age_band"] == "60-69"


def test_names_are_scrubbed_from_notes():
    r = deidentify_record(patients(1)[0], today=date(2026, 12, 1))
    assert "Anna" not in r["note"] and "[NAME]" in r["note"]


def test_same_patient_same_pseudonym_but_not_reversible_without_key(monkeypatch):
    assert pseudonymise("MRN1") == pseudonymise("MRN1")
    before = pseudonymise("MRN1")
    monkeypatch.setenv("PSEUDONYM_KEY", "another-key")
    assert pseudonymise("MRN1") != before


def test_build_fails_when_a_group_is_too_small():
    rows = patients(10, "W1") + patients(1, "W2")   # only 1 person on ward W2
    with pytest.raises(ReidentificationRisk):
        deidentify_for_training(rows, k=5, today=date(2026, 12, 1))


# ---------------- Pattern 6: decision audit log ----------------
def test_every_entry_is_chained_and_verifies(tmp_path):
    log = AuditLog(tmp_path / "log.jsonl")
    for i in range(3):
        log.log(f"d{i}", "p_abc", "alert_filter", "alert@1.0", "lower_priority_alarm", 0.9, "applied")
    assert log.verify()


def test_editing_a_line_is_detected(tmp_path):
    path = tmp_path / "log.jsonl"
    log = AuditLog(path)
    log.log("d1", "p_abc", "alert_filter", "alert@1.0", "lower_priority_alarm", 0.9, "applied")
    log.log("d2", "p_abc", "alert_filter", "alert@1.0", "lower_priority_alarm", 0.4, "queued")
    lines = path.read_text().splitlines()
    first = json.loads(lines[0])
    first["output"] = "suppress_critical_alarm"          # someone rewrites history
    lines[0] = json.dumps(first)
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(TamperedLogError):
        log.verify()


def test_deleting_a_line_is_detected(tmp_path):
    path = tmp_path / "log.jsonl"
    log = AuditLog(path)
    for i in range(3):
        log.log(f"d{i}", "p_abc", "staffing", "staffing@1.0", "keep", 0.9, "applied")
    lines = path.read_text().splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n")
    with pytest.raises(TamperedLogError):
        log.verify()


def test_log_refuses_real_patient_ids(tmp_path):
    with pytest.raises(ValueError):
        AuditLog(tmp_path / "log.jsonl").log("d1", "MRN100001", "alert_filter", "v1", "x", 0.9, "applied")


def test_entries_have_retention_date(tmp_path):
    e = AuditLog(tmp_path / "log.jsonl").log("d1", "p_abc", "alert_filter", "v1", "x", 0.9, "applied")
    assert e["keep_until"] > date.today().isoformat()


# ---------------- Pattern 7: human review queue ----------------
@pytest.fixture
def queue(tmp_path):
    return ReviewQueue(AuditLog(tmp_path / "log.jsonl"), seed=123)


def test_low_confidence_goes_to_a_human(queue):
    d = queue.route(Decision("d1", "p_a", "alert_filter", "lower_priority_alarm", 0.55))
    assert d.status == "queued" and d.queue_reason == "low confidence"


def test_high_stakes_action_needs_approval_even_when_confident(queue):
    d = queue.route(Decision("d1", "p_a", "staffing", "change_staffing", 0.99))
    assert d.status == "queued" and d.queue_reason == "needs approval"
    with pytest.raises(ApprovalRequired):
        queue._apply(Decision("d2", "p_a", "alert_filter", "suppress_critical_alarm", 0.99),
                     reviewer="auto", reason=None)


def test_confident_low_stakes_is_applied_automatically(tmp_path):
    q = ReviewQueue(AuditLog(tmp_path / "log.jsonl"), seed=1)
    d = q.route(Decision("d1", "p_a", "auto_charting", "chart_reading", 0.95))
    assert d.status in ("applied", "queued")       # queued only if picked for a spot check
    if d.status == "queued":
        assert d.queue_reason == "spot check"


def test_reviewer_must_give_a_reason(queue):
    queue.route(Decision("d1", "p_a", "alert_filter", "lower_priority_alarm", 0.5))
    with pytest.raises(ValueError):
        queue.resolve("d1", "nurse A", True, "  ")


def test_review_is_written_to_the_audit_log(queue):
    queue.route(Decision("d1", "p_a", "alert_filter", "lower_priority_alarm", 0.5))
    queue.resolve("d1", "nurse A", False, "patient looked unwell, keep alarm")
    entries = queue.audit.for_subject("p_a")
    assert [e["route"] for e in entries] == ["queued: low confidence", "rejected"]
    assert entries[-1]["reviewer"] == "nurse A"


def test_spot_checks_happen_about_2_percent(tmp_path):
    q = ReviewQueue(AuditLog(tmp_path / "log.jsonl"), seed=42)
    results = [q.route(Decision(f"d{i}", "p_a", "auto_charting", "chart_reading", 0.95)) for i in range(500)]
    spot = sum(d.queue_reason == "spot check" for d in results)
    assert 2 <= spot <= 25


# ---------------- the CI compliance check itself ----------------
def test_compliance_check_catches_identifiers(tmp_path):
    bad = tmp_path / "bad.csv"
    with open(bad, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["patient", "name", "ward"])
        w.writerow(["MRN123", "Anna Huber", "W1"])
    problems = check_training_file(bad)
    assert any("identifier columns" in p for p in problems)
    assert any("not pseudonymised" in p for p in problems)
