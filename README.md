# Smart Nursing EHR – Governance in Code

SISE Unit 10 homework. This is the governance part of our group project: a nursing information system (EHR) that we make smart with **alert filtering**, **predictive staffing** and **auto-charting from bedside sensors**.

All patient data in this repo is **made up**.

## 1. Scope: which laws apply

| Law | Applies? | Why |
|---|---|---|
| **GDPR** (EU) 2016/679 | Yes | Vital signs and nursing notes are health data, a special category (Art 9). |
| **AI Act** (EU) 2024/1689 | Yes, probably high-risk | Clinical decision support on a ward is safety-relevant. It is likely high-risk, especially if it counts as medical device software. So: record-keeping (Art 12) and human oversight (Art 14). |
| **Product Liability Directive** (EU) 2024/2853 | Yes | Software is a product (from 9 Dec 2026). If a filtered alarm hurts a patient, we need evidence of how the system behaved. |
| **Data Act** (EU) 2023/2854 | Partly | Bedside monitors are connected products, so the hospital must be able to get their data. |
| **Cyber Resilience Act** (EU) 2024/2847 | To check | Connected monitors would normally be in scope, but products already covered by the Medical Device Regulation are excluded. We note it and don't claim it applies. |

## 2. The 3 patterns we built (from Unit 10, Part 4)

| # | Pattern | What it does here | File |
|---|---|---|---|
| 3 | **De-identify before training** | Drops names, birth dates, phone numbers, replaces the patient ID with a keyed hash, turns age into a 10-year band, removes names from nursing notes. If any (age band, ward) group has fewer than 5 people, the build fails. | `governance/deidentify.py` |
| 6 | **Decision audit log** | Every decision (alert, staffing, auto-chart) is appended to a hash-chained log with model version, confidence, route, reviewer and reason. Editing or deleting a line is detected. Only pseudonyms, never real IDs. | `governance/audit_log.py` |
| 7 | **Human review queue** | Confidence below 0.70 goes to a nurse. High-stakes actions (suppressing a critical alarm, changing staffing) always need a person, even when the model is sure. 2% random spot checks. A written reason is required. | `governance/review_queue.py` |

## 3. Tests: each rule actually holds

`tests/test_governance.py` (16 tests), for example:

- **De-identify:** no name / date of birth / phone survives, names are scrubbed from notes, a too-small group makes the build fail.
- **Audit log:** an edited line and a deleted line are both detected, real patient IDs are refused, every entry has a retention date.
- **Review queue:** low confidence → queue, `change_staffing` needs approval even at 99% confidence, no approval without a reason, every review lands in the audit log.

## 4. Compliance check in CI

`.github/workflows/ci.yml` runs on every push:

1. `pytest -v`
2. `python scripts/compliance_check.py`: fails the build if any file in `data/training/` has identifier columns, a non-pseudonymised patient, something that looks like an email / phone / MRN, k-anonymity below 5, or if the audit log was tampered with.

## 5. Law map: component → law → article → file

| Component | Law | Article | File | Main risk | Accountable role |
|---|---|---|---|---|---|
| De-identification step | GDPR / AI Act | GDPR Art 4(5), 9, 25, 32 · AI Act Art 10 | `governance/deidentify.py` | Patient re-identified from training data | Data protection officer (DPO) |
| Training-data CI check | GDPR / AI Act | GDPR Art 25 · AI Act Art 10 | `scripts/compliance_check.py`, `.github/workflows/ci.yml` | Raw patient data slips into a training file | Data engineer (us, the dev team) |
| Decision audit log | AI Act / PLD / GDPR | AI Act Art 12 · PLD evidence (Art 9) · GDPR Art 5(1)(e) retention | `governance/audit_log.py` | Can't show what the system did after harm | Hospital IT / system owner |
| Human review queue | AI Act / GDPR | AI Act Art 14 · GDPR Art 22 | `governance/review_queue.py` | A critical alarm silenced or staff cut without a person | Charge nurse (ward), clinical lead |
| Alert filter, staffing, auto-charting models (group project) | AI Act / PLD | AI Act Art 9, 15 · PLD | group project repo | Wrong suggestion harms a patient | Provider of the AI system (our team) |

## How to run

```bash
pip install -r requirements.txt
python demo.py                      # makes de-identified training data + a demo audit log
pytest -v                           # 16 tests
python scripts/compliance_check.py  # the CI check
```

Example from `demo.py`:

```
d3 alert_filter  suppress_critical_alarm  conf 0.97 -> queued (needs approval)
...
d3 rejected   reviewer=charge nurse M. Novak   (NEWS2 7 is critical, alarm must stay on)
log verified: True
```
