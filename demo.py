"""Small demo of the 3 patterns working together (all data is made up).

1. raw patient records -> de-identified training file (data/training/)
2. the smart system makes 6 decisions -> review queue routes them
3. a charge nurse resolves the queued ones -> everything is in the audit log
4. the audit log is checked for tampering

Run:  python demo.py
"""

import csv
import os
import random

from governance.audit_log import AuditLog
from governance.deidentify import deidentify_for_training
from governance.review_queue import Decision, ReviewQueue

FIRST = ["Anna", "Lukas", "Sofia", "Jonas", "Lena", "Felix", "Mia", "Paul", "Emma", "David"]
LAST = ["Huber", "Gruber", "Bauer", "Wagner", "Pichler", "Steiner", "Moser", "Mayer"]


def make_raw_patients(n=80, seed=1):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        rows.append({
            "patient_id": f"MRN{100000 + i}",
            "name": f"{first} {last}",
            "date_of_birth": f"{rng.choice([1950, 1955, 1962, 1968])}-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}",
            "phone": f"+43 660 {rng.randint(1000000, 9999999)}",
            "ward": rng.choice(["W1", "W2"]),
            "heart_rate": rng.randint(55, 130),
            "spo2": rng.randint(85, 100),
            "resp_rate": rng.randint(10, 28),
            "news2": rng.randint(0, 9),
            "alarm_was_actionable": rng.randint(0, 1),
            "note": f"{first} said she slept badly, {first} {last} asked for water",
        })
    return rows


def write_training_file(clean, path="data/training/vitals_training.csv"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(clean[0].keys()))
        w.writeheader()
        w.writerows(clean)
    return path


if __name__ == "__main__":
    from datetime import date
    raw = make_raw_patients()
    clean = deidentify_for_training(raw, k=5, today=date(2026, 12, 1))
    print("raw   :", {k: raw[0][k] for k in ("patient_id", "name", "date_of_birth", "note")})
    print("clean :", {k: clean[0][k] for k in ("patient", "age_band", "note")})
    print("saved", write_training_file(clean))

    os.makedirs("data", exist_ok=True)
    log_path = "data/audit_demo.jsonl"
    if os.path.exists(log_path):
        os.remove(log_path)
    audit = AuditLog(log_path)
    queue = ReviewQueue(audit, seed=7)

    decisions = [
        Decision("d1", clean[0]["patient"], "alert_filter", "lower_priority_alarm", 0.93, "alert@1.0", ["spo2 stable", "artefact"]),
        Decision("d2", clean[1]["patient"], "alert_filter", "lower_priority_alarm", 0.58, "alert@1.0", ["hr rising"]),
        Decision("d3", clean[2]["patient"], "alert_filter", "suppress_critical_alarm", 0.97, "alert@1.0", ["news2 7"]),
        Decision("d4", "p_ward_W1", "staffing", "change_staffing", 0.88, "staffing@1.0", ["3 admissions"]),
        Decision("d5", clean[3]["patient"], "auto_charting", "chart_reading", 0.91, "chart@1.0", ["in range"]),
        Decision("d6", clean[4]["patient"], "auto_charting", "chart_reading", 0.64, "chart@1.0", ["jump +40 bpm"]),
    ]
    print("\n== routing ==")
    for d in decisions:
        queue.route(d)
        print(f"{d.decision_id} {d.component:13} {d.action:24} conf {d.confidence:.2f} -> {d.status}"
              + (f" ({d.queue_reason})" if d.queue_reason else ""))

    print("\n== charge nurse resolves the queue ==")
    queue.resolve("d2", "charge nurse M. Novak", True, "HR trend checked at bedside, not urgent")
    queue.resolve("d3", "charge nurse M. Novak", False, "NEWS2 7 is critical, alarm must stay on")
    queue.resolve("d4", "charge nurse M. Novak", True, "3 admissions confirmed, add 1 nurse")
    queue.resolve("d6", "nurse A. Huber", False, "sensor slipped, re-measured manually")
    print("still waiting:", [d.decision_id for d in queue.pending()])

    print("\n== audit log ==")
    for e in audit._entries():
        print(f"{e['id']} {e['route']:30} reviewer={e['reviewer']}  hash={e['hash'][:10]}…")
    print("log verified:", audit.verify())
