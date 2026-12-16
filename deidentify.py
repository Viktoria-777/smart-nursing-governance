"""Pattern 3: De-identify before training.

Patient records are cleaned BEFORE they reach any training job:
  - drop direct identifiers (name, date of birth, address, phone, insurance no.)
  - replace the patient id with a keyed hash (pseudonym). The key is kept
    outside the code (environment variable), so the data team can't reverse it.
  - turn the exact age into a 10-year band
  - scrub patient names out of free-text nursing notes
  - check k-anonymity: every (age band, ward) group must have at least k people,
    otherwise the build fails

Laws: GDPR Art 4(5) (pseudonymisation), Art 9 (health data), Art 25 (privacy by
design), Art 32 (security) and AI Act Art 10 (data governance).
Note: pseudonymised data is still personal data under GDPR.
"""

import hashlib
import hmac
import os
import re
from collections import Counter
from datetime import date

DIRECT_IDENTIFIERS = {"name", "date_of_birth", "address", "phone", "email", "insurance_number"}
DEFAULT_K = 5


class ReidentificationRisk(Exception):
    """Raised when the cleaned data could still point to one person."""


def _secret_key():
    # in real life this comes from a secrets manager held by another team
    return os.environ.get("PSEUDONYM_KEY", "dev-only-key-change-me").encode()


def pseudonymise(patient_id):
    digest = hmac.new(_secret_key(), str(patient_id).encode(), hashlib.sha256).hexdigest()
    return "p_" + digest[:12]


def age_band(date_of_birth, today=None, width=10):
    today = today or date.today()
    dob = date.fromisoformat(date_of_birth)
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    low = (age // width) * width
    return f"{low}-{low + width - 1}"


def scrub_names(text, names):
    """Replace every known name in the note with [NAME]."""
    for full_name in names:
        for part in full_name.split():
            if len(part) > 1:
                text = re.sub(rf"\b{re.escape(part)}\b", "[NAME]", text, flags=re.IGNORECASE)
    return text


def deidentify_record(record, today=None):
    names = [record["name"]] if record.get("name") else []
    clean = {k: v for k, v in record.items() if k not in DIRECT_IDENTIFIERS and k != "patient_id"}
    clean["patient"] = pseudonymise(record["patient_id"])
    if record.get("date_of_birth"):
        clean["age_band"] = age_band(record["date_of_birth"], today)
    if "note" in clean:
        clean["note"] = scrub_names(clean["note"], names)
    return clean


def k_anonymity(records, quasi_identifiers=("age_band", "ward")):
    groups = Counter(tuple(r.get(q) for q in quasi_identifiers) for r in records)
    return min(groups.values()) if groups else 0


def deidentify_for_training(records, k=DEFAULT_K, today=None):
    """The pipeline step. Returns clean records or raises if the risk is too high."""
    clean = [deidentify_record(r, today) for r in records]
    leftover = DIRECT_IDENTIFIERS & set().union(*(r.keys() for r in clean)) if clean else set()
    if leftover:
        raise ReidentificationRisk(f"direct identifiers still present: {leftover}")
    smallest = k_anonymity(clean)
    if clean and smallest < k:
        raise ReidentificationRisk(f"k-anonymity is {smallest}, needs at least {k}")
    return clean
