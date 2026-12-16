"""Compliance check that runs in CI on every push.

Fails the build (exit code 1) if any file in data/training/:
  - has a column that is a direct identifier (name, date_of_birth, phone, ...)
  - has a patient value that is not a pseudonym (must start with p_)
  - contains something that looks like an email, phone number or Austrian MRN
  - breaks k-anonymity (k < 5 on age band + ward)
and if the demo audit log (when present) has been tampered with.

GDPR Art 25 (privacy by design) + Art 32, AI Act Art 10 and Art 12.
"""

import csv
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from governance.audit_log import AuditLog, TamperedLogError  # noqa: E402
from governance.deidentify import DIRECT_IDENTIFIERS, k_anonymity  # noqa: E402

PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "phone": re.compile(r"\+?\d[\d ]{8,}\d"),
    "MRN": re.compile(r"\bMRN\d+\b"),
}


def check_training_file(path, k=5):
    problems = []
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return problems
    cols = set(rows[0].keys())
    bad_cols = cols & (DIRECT_IDENTIFIERS | {"patient_id"})
    if bad_cols:
        problems.append(f"{path}: identifier columns {sorted(bad_cols)}")
    for i, r in enumerate(rows, start=2):
        if "patient" in r and not r["patient"].startswith("p_"):
            problems.append(f"{path}:{i}: patient is not pseudonymised")
        for col, value in r.items():
            if col == "patient":        # pseudonym hash, already checked above
                continue
            for what, rx in PATTERNS.items():
                if value and rx.search(value):
                    problems.append(f"{path}:{i}: looks like a {what}")
    if {"age_band", "ward"} <= cols and k_anonymity(rows) < k:
        problems.append(f"{path}: k-anonymity below {k}")
    return problems


def main(root="."):
    problems = []
    for path in sorted(glob.glob(os.path.join(root, "data", "training", "*.csv"))):
        problems += check_training_file(path)
    log = os.path.join(root, "data", "audit_demo.jsonl")
    if os.path.exists(log):
        try:
            AuditLog(log).verify()
        except TamperedLogError as e:
            problems.append(f"audit log: {e}")
    if problems:
        print("COMPLIANCE CHECK FAILED")
        for p in problems:
            print(" -", p)
        return 1
    print("compliance check passed: training data is de-identified, audit log intact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
